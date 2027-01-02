"""Exercise core configuration validation before any operations are scheduled."""

import json
import shlex
from types import SimpleNamespace

import pytest


SYSTEM_DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
SYSTEM_DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}})


@pytest.mark.parametrize(("setting", "value", "message"), [
    ("hostname", "a" * 254, "Invalid hostname"),
    ("hostname", "bad host", "Invalid hostname"),
    ("timezone", "../UTC", "Invalid timezone"),
    ("locale", 123, "Invalid locale"),
    ("locale", "en_US ISO", "Invalid locale"),
    ("locale", "en_US", "UTF-8"),
    ("editor", 123, "Invalid EDITOR"),
    ("editor", "editor --unsafe", "Invalid EDITOR"),
    ("keyboard", ["us"], "Keyboard configuration must be a dictionary"),
    ("keyboard", {"layout": 123}, "Keyboard layout must be a string"),
    ("keyboard", {"layout": "us\n"}, "Invalid keyboard layout"),
    ("keyboard", {"layout": ""}, "Keyboard layout cannot be empty"),
    ("sysctl", ["kernel.test"], "Sysctl configuration must be a dictionary"),
    ("sysctl", {1: 1}, "Invalid sysctl parameter"),
    ("sysctl", {"bad key": 1}, "Invalid sysctl parameter"),
    ("sysctl", {"kernel.test": True}, "Invalid sysctl value"),
    ("sysctl", {"kernel.test": {}}, "Invalid sysctl value type"),
    ("sysctl", {"kernel.test": []}, "Sysctl value cannot be empty"),
    ("sysctl", {"kernel.test": [False]}, "Invalid sysctl value"),
    ("sysctl", {"kernel.test": [1.5]}, "Invalid sysctl value"),
    ("sysctl", {"kernel.test": [""]}, "Invalid sysctl value"),
    ("sysctl", {"kernel.test": ["1\n2"]}, "Invalid sysctl value"),
    ("sysctl", {"kernel.test": ["1\r2"]}, "Invalid sysctl value"),
    ("udev", ["rule"], "udev configuration must be a dictionary"),
    ("udev", {1: "rule"}, "Invalid udev rule filename"),
    ("udev", {"../bad.rules": "rule"}, "Invalid udev rule filename"),
    ("udev", {"99-test.rules": 1}, "udev rule content must be a string"),
    ("usbguard", ["allow"], "USBGuard configuration must be a dictionary"),
    ("usbguard", {"enabled": 1}, "USBGuard enabled must be a boolean"),
    ("usbguard", {"enabled": True, "rules": "allow"}, "non-empty rules list"),
    ("usbguard", {"enabled": True, "rules": []}, "non-empty rules list"),
    ("usbguard", {"enabled": True, "rules": ["allow"], "implicit_policy": "bad"}, "Invalid USBGuard implicit policy"),
    ("usbguard", {"enabled": True, "rules": ["allow"], "present_device_policy": "bad"}, "Invalid USBGuard present"),
    ("usbguard", {"enabled": True, "rules": [123]}, "Invalid USBGuard rule"),
    ("usbguard", {"enabled": True, "rules": ["invalid"]}, "Invalid USBGuard rule"),
    ("usbguard", {"enabled": True, "rules": ["allow\rdevice"]}, "Invalid USBGuard rule"),
    ("usbguard", {"enabled": True, "rules": ["allow device\x00"]}, "Invalid USBGuard rule"),
], ids=[
    "hostname-length", "hostname-syntax", "timezone", "locale-type", "locale-syntax", "locale-encoding",
    "editor-type", "editor-syntax", "keyboard-type", "keyboard-field-type", "keyboard-syntax", "keyboard-empty",
    "sysctl-type", "sysctl-key-type", "sysctl-key-syntax", "sysctl-boolean", "sysctl-value-type",
    "sysctl-empty-list", "sysctl-list-boolean", "sysctl-list-type", "sysctl-empty-item", "sysctl-newline",
    "sysctl-carriage-return", "udev-type", "udev-filename-type", "udev-filename-traversal", "udev-content",
    "usbguard-type", "usbguard-enabled-type", "usbguard-rules-type", "usbguard-empty-rules", "usbguard-implicit",
    "usbguard-present", "usbguard-rule-type", "usbguard-rule-syntax", "usbguard-cr", "usbguard-nul",
])
def test_invalid_system_setting_schedules_no_operations(pyinfra_task_harness, setting, value, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("system.py", {**SYSTEM_DEFAULTS, setting: value})
    assert not harness.calls
    assert not harness.fact_requests


def test_system_settings_preserve_typed_values_and_disable_usbguard(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts["FileContents", "/etc/sysctl.d/99-local.conf"] = None

    def status(command, **kwargs):
        assert shlex.split(command)[3:] == ["status", "/etc/environment"]
        assert json.loads(kwargs["_stdin"]) == {"EDITOR": "vim", "VISUAL": "nano"}
        assert kwargs["_sudo"] and not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout="needed")

    harness.host.run_shell_command = status
    harness.load("system.py", {
        **SYSTEM_DEFAULTS,
        "hostname": "test-host",
        "editor": "vim",
        "visual_editor": "nano",
        "keyboard": {"layout": "de", "variant": "nodeadkeys"},
        "sysctl": {"kernel.test": [0, "1"], "kernel.other": 0},
        "usbguard": {"enabled": False},
    })
    calls = harness.calls
    assert [entry[2]["hostname"] for entry in calls if entry[:2] == ("server", "hostname")] == ["test-host"]
    editors = next(kw for ns, op, kw in calls if (ns, op) == ("server", "shell"))
    assert shlex.split(editors["commands"][0])[3:] == ["apply", "/etc/environment"]
    assert json.loads(editors["_stdin"]) == {"EDITOR": "vim", "VISUAL": "nano"}
    assert editors["_sudo"] and editors["_if"]()
    keyboard = next(entry[2] for entry in calls if entry[:2] == ("files", "put"))
    assert keyboard["dest"] == "/etc/default/keyboard"
    assert 'XKBLAYOUT="de"\n' in keyboard["src"].getvalue()
    assert 'XKBVARIANT="nodeadkeys"\n' in keyboard["src"].getvalue()
    assert {entry[2]["key"]: entry[2]["value"] for entry in calls if entry[:2] == ("server", "sysctl")} == {
        "kernel.test": [0, "1"], "kernel.other": 0,
    }
    assert not any(entry[:2] == ("apt", "packages") for entry in calls)
    # Only the persisted sysctl parameters and their record are read.
    assert {name for name, _command in harness.fact_requests} == {"FileContents"}


@pytest.mark.parametrize(("task", "data", "message"), [
    ("cron.py", {"cron_jobs": ["bad"]}, "must be a dictionary"),
    ("cron.py", {"cron_jobs": [{"unknown": True}]}, "Unsupported cron job fields"),
    ("cron.py", {"cron_jobs": [{"name": "a\nb"}]}, "single-line name"),
    ("cron.py", {"cron_jobs": [{"name": "", "command": "/bin/true"}]}, "single-line name"),
    ("cron.py", {"cron_jobs": [{"name": 1, "command": "/bin/true"}]}, "single-line name"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "present": "yes"}]}, "present must be a boolean"),
    ("cron.py", {"username": None, "cron_jobs": [{"name": "test", "command": "/bin/true"}]}, "username is not configured"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "special_time": "@daily", "minute": 0}]}, "cannot combine"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "special_time": 1}]}, "special_time must be a string"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "minute": []}]}, "Invalid cron schedule"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "minute": True}]}, "Invalid cron schedule"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "minute": 1.5}]}, "Invalid cron schedule"),
    ("cron.py", {"cron_jobs": [{"name": "test", "command": "/bin/true", "minute": "0\n1"}]}, "Invalid cron schedule"),
    ("sudo.py", {"sudoers_rules": "bad"}, "sudoers_rules must be a list"),
    ("sudo.py", {"sudoers_rules": [1]}, "Invalid sudoers rule"),
    ("sudo.py", {"sudoers_rules": [" "]}, "Invalid sudoers rule"),
    ("sudo.py", {"sudoers_rules": ["a\nb"]}, "Multiline sudoers rules"),
    ("sudo.py", {"sudoers_rules": ["a\rb"]}, "Multiline sudoers rules"),
    ("wireguard.py", {"wireguard_config": []}, "wireguard_config must be a mapping"),
    ("wireguard.py", {"wireguard_config": {".": {}}}, "Invalid WireGuard interface"),
    ("wireguard.py", {"wireguard_config": {1: {}}}, "Invalid WireGuard interface"),
    ("wireguard.py", {"wireguard_config": {"wg0": []}}, "requires an 'interface' mapping"),
    ("wireguard.py", {"wireguard_config": {"wg0": {"interface": []}}}, "requires an 'interface' mapping"),
], ids=[
    "cron-type", "cron-fields", "cron-name-newline", "cron-name-empty", "cron-name-type", "cron-present",
    "cron-user", "cron-combined", "cron-special-type", "cron-empty-schedule", "cron-schedule-boolean",
    "cron-schedule-type", "cron-schedule-newline", "sudo-type", "sudo-rule-type", "sudo-rule-empty",
    "sudo-newline", "sudo-carriage-return", "wg-type", "wg-dot", "wg-name-type", "wg-config-type", "wg-interface-type",
])
def test_invalid_core_task_configuration_is_rejected(pyinfra_task_harness, task, data, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load(task, {"username": "tester", **data})
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize(("wireguard_secrets", "message"), [
    ([], "secrets.wireguard must be a mapping"),
    ({"wg0": {"privatekey": "", "peers": []}}, "requires a privatekey secret"),
    ({"wg0": {"privatekey": "synthetic", "peers": {}}}, "peers to be a list"),
    ({"wg0": {"privatekey": "synthetic", "peers": ["invalid"]}}, "peers to be a list"),
], ids=["mapping", "empty-key", "peer-list", "peer-mapping"])
def test_wireguard_rejects_malformed_secret_structure(pyinfra_task_harness, monkeypatch, wireguard_secrets, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"wireguard": wireguard_secrets})
    with pytest.raises(ValueError, match=message):
        harness.load("wireguard.py", {"wireguard_config": {"wg0": {"interface": {}}}})
    assert not harness.calls
    assert not harness.fact_requests


def test_apparmor_reload_depends_on_actual_profile_changes(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("apparmor.py", {
        "apparmor_profiles": [{"path": "/etc/apparmor.d/example", "names": ["example"]}],
    })
    profile = next(entry for entry in harness.operation_results if entry[:2] == ("operation", "enforce_apparmor_profile"))
    reload_operation = next(entry[2] for entry in harness.calls if entry[2]["name"] == "Reload AppArmor profiles")
    assert profile[2]["profile_path"] == "/etc/apparmor.d/example"
    assert profile[2]["profile_names"] == ["example"]
    assert not reload_operation["_if"]()
    profile[3].changed = True
    assert reload_operation["_if"]()
    assert not harness.fact_requests
