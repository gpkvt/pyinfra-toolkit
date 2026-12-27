"""NetworkManager profile planning and private keyfile tests."""

import os
from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.network_profiles import PROFILE_MARKER, PROFILES_QUERY, FIELDS, normalize, profile_query, parse_properties, create_keyfile
from helpers.network_profile_seed import inspect, seed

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

@pytest.mark.parametrize("value", [None, "", "12345678123442348234123456789ABC",
                                  "{12345678-1234-4234-8234-123456789abc}", "not-a-uuid"])
def test_profile_uuid_requires_canonical_lowercase_identity(value):
    from helpers.network_profiles import profile_uuid

    with pytest.raises((ValueError, AttributeError)):
        profile_uuid(value)


@pytest.mark.parametrize("value", ["", " padded", "padded ", "semi;colon", "back\\slash",
                                  "line\\nbreak", "non-ascii-é", "control\\x01"])
def test_text_values_reject_keyfile_injection_and_nonportable_values(value):
    from helpers.network_profiles import text_value

    assert not text_value(value)


def test_profile_rows_preserve_colons_in_names_and_normalize_known_types():
    from helpers.network_profiles import profile_rows

    assert profile_rows(f"{UUID}:802-3-ethernet:Office: VLAN 42") == {
        UUID: ("ethernet", "Office: VLAN 42")}
    with pytest.raises(ValueError, match="Duplicate"):
        profile_rows(f"{UUID}:ethernet:One\\n{UUID}:wifi:Two")
    with pytest.raises(ValueError, match="Unexpected"):
        profile_rows("not-a-row")


@pytest.mark.parametrize("key,value", [
    ("connection.autoconnect", "yes"),
    ("ipv4.method", "shared"),
    ("ipv6.method", "dhcp"),
    ("connection.autoconnect-priority", True),
    ("connection.autoconnect-priority", 1000),
    ("ipv4.dns", ["192.0.2.1", "192.0.2.1"]),
    ("ipv4.addresses", ["2001:db8::1/64"]),
    ("ipv6.dns", ["192.0.2.1"]),
    ("ipv4.dns-search", ["bad domain"]),
    ("ipv4.gateway", "2001:db8::1"),
    ("ipv6.gateway", 12),
    ("unsupported.property", "value"),
])
def test_network_property_normalization_rejects_invalid_values(key, value):
    from helpers.network_profiles import normalize_value

    with pytest.raises((ValueError, TypeError)):
        normalize_value(key, value)


def test_network_property_normalization_accepts_ipv4_ipv6_and_empty_gateway():
    from helpers.network_profiles import normalize_value

    assert normalize_value("ipv4.dns", ["192.0.2.53", "198.51.100.53"]) == "192.0.2.53,198.51.100.53"
    assert normalize_value("ipv6.addresses", ["2001:db8::1/64"]) == "2001:db8::1/64"
    assert normalize_value("ipv6.gateway", "") == ""
    assert normalize_value("connection.autoconnect-priority", -999) == "-999"


@pytest.mark.parametrize("entry", [
    {"name": "wifi", "kind": "wifi", "create": True, "ssid": "x" * 33, "security": "wpa-psk"},
    {"name": "wifi", "kind": "wifi", "create": True, "ssid": "ok", "security": "wep"},
    {"name": "wired", "kind": "ethernet", "create": True, "ssid": "not-allowed"},
    {"name": "wired", "kind": "ethernet", "create": True, "security": "wpa-psk"},
    {"name": "wired", "kind": "ethernet", "create": "yes"},
    {"name": "wired", "kind": "ethernet", "settings": {"ipv4.method": "manual"}},
    {"name": "wired", "kind": "ethernet", "ssid": "creation-only"},
    {"name": "bad\\nname", "kind": "ethernet"},
])
def test_profile_creation_schema_rejects_invalid_entries(entry):
    with pytest.raises(ValueError):
        normalize({UUID: entry})


def test_profile_query_and_property_parser_enforce_exact_allowlist():
    from helpers.network_profiles import profile_query

    with pytest.raises(ValueError, match="Unsupported"):
        profile_query(UUID, ("wifi-security.psk",))
    with pytest.raises(ValueError, match="Unexpected"):
        parse_properties("ipv4.dns:192.0.2.53\\nunknown:value", ("ipv4.dns",))
    with pytest.raises(ValueError, match="Unexpected"):
        parse_properties("ipv4.dns:one\\nipv4.dns:two", ("ipv4.dns",))
    assert parse_properties("ipv4.dns:192.0.2.53, 198.51.100.53\\nipv4.gateway:--",
                            ("ipv4.dns", "ipv4.gateway")) == {
                                "ipv4.dns": "192.0.2.53,198.51.100.53", "ipv4.gateway": ""}


def test_export_properties_omits_invalid_live_values():
    from helpers.network_profiles import export_properties

    assert export_properties({
        "connection.autoconnect": "maybe",
        "ipv4.dns": "192.0.2.53,not-an-ip",
        "connection.autoconnect-priority": "9999",
        "ipv4.method": "manual",
    }) == {"ipv4.method": "manual"}


@pytest.mark.parametrize("password", [None, "", "short", " whitespace ", "line\\nbreak"])
def test_wifi_keyfile_requires_supported_vault_password(password):
    entry = normalize({UUID: {"name": "wifi", "kind": "wifi", "create": True,
                              "ssid": "Example", "security": "sae", "settings": {}}})[UUID]
    with pytest.raises(ValueError, match="vault passphrase"):
        create_keyfile(UUID, entry, password)


def test_ethernet_keyfile_and_wifi_psk_hex_are_rendered_as_expected():
    ethernet = normalize({UUID: {**ENTRY, "create": True}})[UUID]
    rendered = create_keyfile(UUID, ethernet)
    assert "[ethernet]" in rendered and "method=auto" in rendered
    wifi = normalize({UUID: {"name": "wifi", "kind": "wifi", "create": True,
                             "ssid": "Example", "security": "wpa-psk", "settings": {}}})[UUID]
    assert "psk=" + "a" * 64 in create_keyfile(UUID, wifi, "a" * 64)
