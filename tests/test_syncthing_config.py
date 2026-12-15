"""Exercise Syncthing planning with an isolated fake API."""

from copy import deepcopy
import json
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
