"""Exercise Syncthing planning with an isolated fake API."""

from copy import deepcopy
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers import syncthing_config as sc


def identity(char):
    """Produce a deterministic synthetic ID with correct check digits."""
    digit = sc.ALPHABET.index(char)
    checksum = sc.ALPHABET[-(7 * digit + 6 * (2 * digit // 32 + 2 * digit % 32)) % 32]
    raw = (char * 13 + checksum) * 4
    return "-".join(raw[i:i + 7] for i in range(0, 56, 7))


OWN, PEER, OTHER = (identity(char) for char in "ABC")


class FakeAPI:
    """Model granular REST writes without touching a running service."""

    def __init__(self):
        self.devices = [{"deviceID": OWN}, {"deviceID": OTHER, "paused": True, "name": "unrelated"}]
        self.folders = []
        self.writes = []

    def request(self, method, endpoint, data=None):
        if method == "GET":
            return deepcopy({"system/status": {"myID": OWN}, "config/devices": self.devices,
                             "config/folders": self.folders}[endpoint])
        self.writes.append((method, endpoint, deepcopy(data)))
        records, key = (self.devices, "deviceID") if endpoint.startswith("config/devices") else (self.folders, "id")
        if method == "POST":
            records.append(deepcopy(data))
        else:
            assert method == "PATCH"
            next(record for record in records if record[key] == endpoint.rsplit("/", 1)[1]).update(deepcopy(data))
        return None


def test_preview_create_and_noop(tmp_path):
    api = FakeAPI()
    desired = {"devices": {PEER: {"name": "peer"}}, "folders": {"docs": {"path": str(tmp_path), "devices": [PEER]}}}
    assert sc.reconcile(api, desired)
    assert not api.writes
    assert sc.reconcile(api, desired, apply=True)
    assert api.folders[0]["paused"] is True
    assert {item["deviceID"] for item in api.folders[0]["devices"]} == {OWN, PEER}
    assert api.devices[1] == {"deviceID": OTHER, "paused": True, "name": "unrelated"}
    assert api.devices[2]["autoAcceptFolders"] is False
    api.writes.clear()
    assert not sc.reconcile(api, desired, apply=True)
    assert not api.writes


def test_additive_existing_share(tmp_path):
    api = FakeAPI()
    api.folders = [{"id": "docs", "path": str(tmp_path), "type": "sendreceive", "paused": True,
                    "devices": [{"deviceID": OWN}, {"deviceID": OTHER, "custom": "keep"}], "versioning": {"type": "simple"}}]
    desired = {"devices": {PEER: {}}, "folders": {"docs": {"path": str(tmp_path), "devices": [PEER], "label": "Docs"}}}
    assert sc.reconcile(api, desired, apply=True)
    folder = api.folders[0]
    assert folder["paused"] and folder["versioning"] == {"type": "simple"}
    assert folder["devices"][1] == {"deviceID": OTHER, "custom": "keep"}
    assert not sc.reconcile(api, desired, apply=True)


@pytest.mark.parametrize("entry", [{"path": "/other"}, {"type": "sendonly"}, {"devices": [OWN]}])
def test_conflicting_folder_never_mutates(tmp_path, entry):
    api = FakeAPI()
    api.folders = [{"id": "docs", "path": str(tmp_path), "type": "sendreceive", "devices": [{"deviceID": OWN}]}]
    with pytest.raises(ValueError):
        sc.reconcile(api, {"devices": {PEER: {}}, "folders": {"docs": {"path": str(tmp_path), **entry}}}, apply=True)
    assert not api.writes


def test_encrypted_share_never_rewritten(tmp_path):
    api = FakeAPI()
    api.folders = [{"id": "docs", "path": str(tmp_path), "type": "sendreceive", "devices": [
        {"deviceID": OWN}, {"deviceID": OTHER, "encryptionPassword": "SYNTHETIC_ABC123"}]}]
    with pytest.raises(ValueError, match="Encrypted"):
        sc.reconcile(api, {"devices": {PEER: {}}, "folders": {"docs": {"path": str(tmp_path), "devices": [PEER]}}}, apply=True)
    assert not api.writes


def test_local_api_refuses_remote_gui(tmp_path):
    path = tmp_path / "config.xml"
    path.write_text('<configuration><gui enabled="true"><address>192.0.2.1:8384</address><apikey>SYNTHETIC_ABC123</apikey></gui></configuration>', encoding="utf-8")
    with pytest.raises(ValueError, match="local TCP") as exc:
        sc.LocalAPI(path)
    assert "SYNTHETIC_ABC123" not in str(exc.value)


@pytest.mark.parametrize("status,expected", [("current", False), ("needed", True)])
def test_deployment_private_condition(pyinfra_task_harness, status, expected):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    desired = {"devices": {PEER: {"name": "reviewed"}}}
    def read(command, **kwargs):
        assert command.endswith(" status")
        assert kwargs["_sudo_user"] == "tester" and kwargs["_sudo"]
        assert not kwargs["print_input"] and not kwargs["print_output"]
        assert json.loads(kwargs["_stdin"]) == desired
        return True, SimpleNamespace(stdout=status)
    harness.host.run_shell_command = read
    harness.load("syncthing.py", {"username": "tester", "syncthing": desired})
    operation = next(kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell") and "selected Syncthing" in kw["name"])
    assert operation["_if"]() is expected
    assert operation["_sudo_user"] == "tester"
    assert not harness.fact_requests


def test_gui_only_keeps_existing_operations(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("syncthing.py", {"username": "tester", "syncthing": {"gui_address": "127.0.0.1:8384"}})
    assert any(kw.get("service") == "syncthing@tester" for _, _, kw in harness.calls)
    assert not any("selected Syncthing" in kw.get("name", "") for _, _, kw in harness.calls)
    assert not harness.fact_requests


def test_collector_preserves_declared_settings(tmp_path, monkeypatch):
    module = load_module("scripts/sync-syncthing.py", "syncthing_collector")
    monkeypatch.setattr(module.os, "getuid", lambda: 1000)
    records = [{"deviceID": OWN}, {"deviceID": PEER, "name": "discovered", "addresses": ["dynamic"], "paused": False,
                                  "ignoredFolders": ["transient"], "private": "SYNTHETIC_ABC123"}]
    folders = [{"id": "docs", "path": str(tmp_path), "type": "sendreceive", "paused": False,
                "devices": [{"deviceID": OWN}, {"deviceID": PEER}], "label": "Docs"}]
    monkeypatch.setattr(module, "read_snapshot", lambda: (OWN, records, folders))
    inventory = tmp_path / "inventory.py"
    source = f"syncthing = {{'enabled': False, 'devices': {{{PEER!r}: {{'name': 'configured'}}}}}}\n"
    args = SimpleNamespace(device=[], folder=["docs"], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    result = assignment(updated, "syncthing")[0]
    assert not result["enabled"]
    assert result["devices"][PEER] == {"name": "configured"}
    assert result["folders"]["docs"]["devices"] == [PEER]
    assert "paused" not in result["folders"]["docs"]
    assert "SYNTHETIC_ABC123" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()

@pytest.mark.parametrize("value", [None, "", "A" * 56, OWN[:-1] + ("A" if OWN[-1] != "A" else "B")])
def test_device_id_rejects_malformed_and_bad_checksums(value):
    with pytest.raises(ValueError):
        sc.device_id(value)


@pytest.mark.parametrize("value", [
    "tcp://peer.example:22000", "quic://[2001:db8::1]:22000", "dynamic",
])
def test_address_accepts_supported_endpoints(value):
    assert sc.address(value)


@pytest.mark.parametrize("value", [
    None, "tcp://peer.example:0", "tcp://peer.example:65536",
    "tcp://user:password@peer.example:22000", "https://peer.example:22000",
    "tcp://peer.example:22000/path", "tcp://peer.example:abc",
])
def test_address_rejects_unsafe_or_invalid_endpoints(value):
    assert not sc.address(value)


@pytest.mark.parametrize("value", [
    "", "relative/path", "/../etc", "/", str(Path.home()),
    "/tmp/../etc",
])
def test_folder_path_rejects_ambiguous_or_dangerous_paths(value):
    with pytest.raises(ValueError):
        sc.folder_path(value)


@pytest.mark.parametrize("settings", [
    None, [], {"unexpected": True}, {"devices": []}, {"folders": []},
    {"devices": {PEER: {"private": "unsupported"}}},
    {"devices": {PEER: {"name": "bad\nname"}}},
    {"devices": {PEER: {"paused": 1}}},
    {"devices": {PEER: {"addresses": []}}},
    {"devices": {PEER: {"addresses": ["tcp://peer.example:22000"] * 2}}},
    {"folders": {"bad/id": {"path": "/tmp/share"}}},
    {"folders": {"docs": {"path": "/tmp/share", "type": "unknown"}}},
    {"folders": {"docs": {"path": "/tmp/share", "rescan_interval": True}}},
    {"folders": {"docs": {"path": "/tmp/share", "rescan_interval": 86401}}},
    {"folders": {"docs": {"path": "/tmp/share", "devices": "not-a-list"}}},
    {"folders": {"docs": {"path": "/tmp/share", "devices": [PEER, PEER]}}},
])
def test_normalize_rejects_invalid_settings_without_side_effects(settings):
    with pytest.raises(ValueError):
        sc.normalize(settings)


@pytest.mark.parametrize("records,key", [
    (None, "deviceID"), ([None], "deviceID"),
    ([{}], "deviceID"), ([{"deviceID": PEER}, {"deviceID": PEER}], "deviceID"),
])
def test_index_rejects_incomplete_or_duplicate_api_records(records, key):
    with pytest.raises(ValueError):
        sc.index(records, key)


def test_plan_rejects_missing_local_identity_and_local_remote_device():
    with pytest.raises(ValueError, match="Local Syncthing identity"):
        sc.plan({}, OWN, [], [])
    with pytest.raises(ValueError, match="Local Syncthing identity"):
        sc.plan({"devices": {OWN: {}}}, OWN, [{"deviceID": OWN}], [])


def test_plan_rejects_overlapping_new_folder_before_any_write(tmp_path):
    nested = tmp_path / "nested"
    nested.mkdir()
    actual = [{"id": "existing", "path": str(tmp_path), "devices": []}]
    with pytest.raises(ValueError, match="nonoverlapping"):
        sc.plan({"folders": {"nested": {"path": str(nested)}}},
                OWN, [{"deviceID": OWN}], actual)


def test_plan_rejects_untrusted_peer_addition(tmp_path):
    api = FakeAPI()
    api.devices.append({"deviceID": PEER, "untrusted": True})
    with pytest.raises(ValueError, match="untrusted"):
        sc.plan({"folders": {"docs": {"path": str(tmp_path), "devices": [PEER]}}},
                OWN, api.devices, api.folders)


def test_local_api_accepts_loopback_and_rejects_credentials_and_paths(tmp_path):
    config = tmp_path / "config.xml"
    config.write_text(
        '<configuration><gui enabled="true"><address>127.0.0.1:8384</address>'
        '<apikey>SYNTHETIC_KEY</apikey></gui></configuration>', encoding="utf-8")
    api = sc.LocalAPI(config)
    assert (api.host, api.port, api.key, api.cert) == ("127.0.0.1", 8384, "SYNTHETIC_KEY", None)
    for endpoint in ("user@127.0.0.1:8384", "127.0.0.1:8384/path"):
        config.write_text(
            '<configuration><gui enabled="true"><address>' + endpoint + '</address>'
            '<apikey>SYNTHETIC_KEY</apikey></gui></configuration>', encoding="utf-8")
        with pytest.raises(ValueError):
            sc.LocalAPI(config)
    config.write_text(
        '<configuration><gui enabled="true"><address>0.0.0.0:8384</address>'
        '<apikey>SYNTHETIC_KEY</apikey></gui></configuration>', encoding="utf-8")
    assert sc.LocalAPI(config).host == "127.0.0.1"


def test_local_api_requires_enabled_gui_and_api_key(tmp_path):
    config = tmp_path / "config.xml"
    for xml in (
        "<configuration/>",
        '<configuration><gui enabled="false"><apikey>key</apikey></gui></configuration>',
        '<configuration><gui enabled="true"><apikey/></gui></configuration>',
    ):
        config.write_text(xml, encoding="utf-8")
        with pytest.raises(ValueError, match="unavailable"):
            sc.LocalAPI(config)


@pytest.mark.parametrize("status,body,error", [
    (403, b"forbidden", "request failed"),
    (200, b"x" * (16 * 1024 * 1024 + 1), "too large"),
])
def test_local_api_closes_connection_on_http_failures(monkeypatch, status, body, error):
    events = []

    class Response:
        def __init__(self):
            self.status = status

        def read(self, size):
            assert size == 16 * 1024 * 1024 + 1
            return body

    class Connection:
        def __init__(self, *args, **kwargs):
            events.append(("init", args, kwargs))

        def connect(self):
            events.append(("connect",))

        def request(self, method, endpoint, payload, headers):
            events.append(("request", method, endpoint, payload, headers))

        def getresponse(self):
            return Response()

        def close(self):
            events.append(("close",))

    monkeypatch.setattr(sc.http.client, "HTTPConnection", Connection)
    api = sc.LocalAPI.__new__(sc.LocalAPI)
    api.host, api.port, api.key, api.cert = "127.0.0.1", 8384, "SYNTHETIC_KEY", None
    with pytest.raises(ValueError, match=error) as exc:
        api.request("GET", "system/status")
    assert events[-1] == ("close",)
    assert "SYNTHETIC_KEY" not in str(exc.value)
    assert events[2][4]["X-API-Key"] == "SYNTHETIC_KEY"


def test_config_path_supports_legacy_command_and_checks_file_owner(tmp_path, monkeypatch):
    config = tmp_path / "config.xml"
    config.write_text("<configuration/>", encoding="utf-8")
    calls = []

    def run(args, **_kwargs):
        calls.append(args)
        if args == ("syncthing", "paths"):
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout=f"Configuration file:\n  {config}\n")

    monkeypatch.setattr(sc.subprocess, "run", run)
    assert sc.config_path() == config
    assert calls == [("syncthing", "paths"), ("syncthing", "--paths")]


def test_config_path_rejects_symlink_config(tmp_path, monkeypatch):
    target = tmp_path / "real.xml"
    target.write_text("<configuration/>", encoding="utf-8")
    link = tmp_path / "config.xml"
    link.symlink_to(target)
    monkeypatch.setattr(
        sc.subprocess, "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stdout=f"Configuration file:\n  {link}\n"))
    with pytest.raises(ValueError, match="Unsafe"):
        sc.config_path()


def test_reconcile_fails_if_api_does_not_converge():
    class NonConverging(FakeAPI):
        def request(self, method, endpoint, data=None):
            if method == "GET":
                return super().request(method, endpoint, data)
            self.writes.append((method, endpoint, deepcopy(data)))
            return None

    api = NonConverging()
    desired = {"devices": {PEER: {"name": "peer"}}}
    with pytest.raises(ValueError, match="did not converge"):
        sc.reconcile(api, desired, apply=True)
    assert len(api.writes) == 1


def test_main_status_is_read_only_and_emits_only_state(monkeypatch, capsys):
    monkeypatch.setattr(sc.sys, "argv", ["syncthing-config", "status"])
    monkeypatch.setattr(sc.sys, "stdin", io.StringIO('{"devices": {}}'))
    monkeypatch.setattr(sc, "config_path", lambda: Path("/synthetic/config.xml"))
    monkeypatch.setattr(sc, "LocalAPI", lambda _path: object())
    calls = []
    monkeypatch.setattr(sc, "reconcile", lambda _api, _settings, apply=False: calls.append(apply) or True)
    assert sc.main() == 0
    assert capsys.readouterr().out == "needed\n"
    assert calls == [False]


def test_main_rejects_invalid_mode_without_leaking_settings(monkeypatch, capsys):
    monkeypatch.setattr(sc.sys, "argv", ["syncthing-config", "invalid"])
    monkeypatch.setattr(sc.sys, "stdin", io.StringIO('{"devices": {}}'))
    assert sc.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "failed" in captured.err
