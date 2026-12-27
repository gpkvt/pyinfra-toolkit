"""NetworkManager profile planning and private keyfile tests."""

import os
from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.network_profiles import PROFILES_QUERY, FIELDS, normalize, profile_query, parse_properties, create_keyfile
from helpers.network_profile_seed import inspect, seed
from helpers.network_profile_deployment import PROFILE_MARKER

UUID = "12345678-1234-4234-8234-123456789abc"
ENTRY = {"name": "Example wired", "kind": "ethernet", "settings": {"ipv4.dns": ["192.0.2.53"], "ipv4.ignore-auto-dns": True}}
DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": [], "systemd_settings": {}, "systemd_units": {}, "mounts": {}})


@pytest.mark.parametrize("bad", [{"ipv4.dns": ["::1"]}, {"connection.autoconnect": "yes"}, {"ipv4.method": "shared"}, {"wifi-security.psk": "SYNTHETIC_ABC123"}])
def test_invalid_profile_properties(bad):
    with pytest.raises(ValueError):
        normalize({UUID: {**ENTRY, "settings": bad}})


def test_incomplete_nmcli_response_rejected():
    with pytest.raises(ValueError, match="Incomplete"):
        parse_properties("ipv4.dns:192.0.2.53", ENTRY["settings"])


@pytest.mark.parametrize("current,changed", [("ipv4.dns:192.0.2.53\nipv4.ignore-auto-dns:yes", False),
                                              ("ipv4.dns:192.0.2.1\nipv4.ignore-auto-dns:no", True)])
def test_existing_profile_changes_only_persistent_drift(pyinfra_task_harness, current, changed):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    suffix = PROFILE_MARKER
    harness.explicit_facts.update({
        ("Command", PROFILES_QUERY + suffix): UUID + ":ethernet:Example wired\nPYINFRA_NM_OK",
        ("Command", profile_query(UUID, tuple(sorted(ENTRY["settings"]))) + suffix): current + "\nPYINFRA_NM_OK",
    })
    harness.load("system.py", {**DEFAULTS, "network_profiles": {UUID: ENTRY}})
    assert bool(harness.calls) is changed
    if changed:
        _, _, kwargs = harness.calls[0]
        assert kwargs["commands"] == [f"nmcli connection modify uuid {UUID} ipv4.dns 192.0.2.53 ipv4.ignore-auto-dns yes"]


def test_private_wifi_keyfile_never_overwrites(tmp_path):
    entry = normalize({UUID: {"name": "Example wifi", "kind": "wifi", "create": True,
                             "ssid": "Example", "security": "wpa-psk", "settings": {}}})[UUID]
    payload = create_keyfile(UUID, entry, "SYNTHETIC_ABC123").encode()
    assert b"autoconnect=false" in payload and b"psk=SYNTHETIC_ABC123" in payload
    path = tmp_path / "profile.nmconnection"
    assert inspect(path, payload) == "needed"
    assert not path.exists()
    seed(path, payload)
    assert os.stat(path).st_mode & 0o777 == 0o600
    before = path.stat().st_mtime_ns
    seed(path, payload)
    assert path.stat().st_mtime_ns == before
    with pytest.raises(ValueError, match="Conflicting"):
        seed(path, b"different")
    assert path.read_bytes() == payload


def test_import_excludes_live_state_and_retains_settings(tmp_path, monkeypatch):
    module = load_module("scripts/sync-network.py", "network_collector")
    values = dict.fromkeys(FIELDS, "--")
    values.update({"ipv4.dns": "192.0.2.53", "ipv4.ignore-auto-dns": "yes", "connection.autoconnect": "no"})
    responses = {PROFILES_QUERY: UUID + ":ethernet:Example wired", profile_query(UUID): "\n".join(f"{key}:{value}" for key, value in values.items())}
    monkeypatch.setattr(module, "query", lambda cmd: responses[cmd])
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(profile=[UUID], verbose=False, diff=True)
    source = f"network_profiles = {{{UUID!r}: {ENTRY!r}}}\n"
    updated = module.collect(tmp_path, inventory, source, args)
    result = assignment(updated, "network_profiles")[0][UUID]
    assert result["settings"]["ipv4.dns"] == ["192.0.2.53"]
    assert result["settings"]["connection.autoconnect"] is False
    assert "create" not in result
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()

def test_duplicate_new_profile_names_rejected():
    other = "12345678-1234-4234-8234-123456789abd"
    with pytest.raises(ValueError, match="names must be unique"):
        normalize({UUID: {**ENTRY, "create": True}, other: {**ENTRY, "create": True}})


def test_wifi_creation_uses_private_stdin(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr("builtins.secrets", {"network_secrets": {UUID: {"psk": "SYNTHETIC_ABC123"}}})
    suffix = PROFILE_MARKER
    harness.explicit_facts[("Command", PROFILES_QUERY + suffix)] = "PYINFRA_NM_OK"
    def private_status(command, **kwargs):
        assert "SYNTHETIC_ABC123" not in command
        assert "psk=SYNTHETIC_ABC123" in kwargs["_stdin"]
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout="needed")
    harness.host.run_shell_command = private_status
    profile = {"name": "Example wifi", "kind": "wifi", "create": True, "ssid": "Example", "security": "wpa-psk"}
    harness.load("system.py", {**DEFAULTS, "network_profiles": {UUID: profile}})
    create = next(kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell") and kw["name"].startswith("Create private"))
    assert "psk=SYNTHETIC_ABC123" in create["_stdin"]
    assert all("SYNTHETIC_ABC123" not in str(kw.get("commands")) for _, _, kw in harness.calls)
    assert not any("connection up" in str(kw.get("commands")) for _, _, kw in harness.calls)
