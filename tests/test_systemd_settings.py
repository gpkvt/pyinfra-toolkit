"""Regression coverage for opt-in systemd daemon settings."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.systemd_settings import normalize, render, parse_selected


SYSTEM_DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
SYSTEM_DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": []})


def test_render_and_parse():
    assert render("journald", {"Storage": "persistent", "Compress": True, "SystemMaxUse": "2G"}) == (
        "[Journal]\nCompress=yes\nStorage=persistent\nSystemMaxUse=2G\n"
    )
    content = render("timesyncd", {"NTP": "time.example.org 192.0.2.1", "FallbackNTP": ""})
    assert content == "[Time]\nFallbackNTP=\nNTP=\nNTP=time.example.org 192.0.2.1\n"
    assert parse_selected("timesyncd", "[Time]\nNTP=old.example\n" + content) == {
        "NTP": "time.example.org 192.0.2.1", "FallbackNTP": "",
    }
    assert parse_selected("journald", "[Journal]\nStorage=persistent\nUnknown=synthetic-secret\n") == {
        "Storage": "persistent",
    }


@pytest.mark.parametrize("bad", [
    {"unknown": {}},
    {"journald": {"Storage": "persistent\nOther=yes"}},
    {"timesyncd": {"NTP": "https://user:pass@example.org"}},
    {"sleep": {"AllowSuspend": "maybe"}},
    {"coredump": {"ProcessSizeMax": -1}},
    {"logind": {"HandleLidSwitch": "nothing"}},
    {"logind": {"IdleAction": "lock\nOther=yes"}},
    {"logind": {"IdleActionSec": False}},
    {"logind": {"KillUserProcesses": True}},
    {"logind": {"LidSwitchIgnoreInhibited": True}},
])
def test_invalid_settings_schedule_nothing(pyinfra_task_harness, bad):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError):
        normalize(bad)
    with pytest.raises(ValueError):
        harness.load("system.py", {**SYSTEM_DEFAULTS, "systemd_settings": bad})
    assert not harness.calls and not harness.fact_requests


def test_dropins_and_conditional_restart(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    settings = {"journald": {"Storage": "persistent"}, "sleep": {"AllowSuspend": True},
                "logind": {"HandleLidSwitch": "suspend"}}
    harness.load("system.py", {**SYSTEM_DEFAULTS, "systemd_settings": settings})
    puts = [(kw, result) for namespace, operation, kw, result in harness.operation_results
            if (namespace, operation) == ("files", "put")]
    assert {kw["dest"] for kw, _ in puts} == {
        "/etc/systemd/journald.conf.d/90-pyinfra-toolkit.conf",
        "/etc/systemd/sleep.conf.d/90-pyinfra-toolkit.conf",
        "/etc/systemd/logind.conf.d/90-pyinfra-toolkit.conf",
    }
    assert {kw["service"] for namespace, operation, kw in harness.calls
            if (namespace, operation) == ("systemd", "service")} == {"systemd-journald.service"}
    restart = next(kw for namespace, operation, kw in harness.calls
                   if (namespace, operation) == ("systemd", "service"))
    assert restart["service"] == "systemd-journald.service"
    assert restart["running"] is None and restart["restarted"]
    assert not restart["_if"]()
    next(result for kw, result in puts if "journald" in kw["dest"]).changed = True
    assert restart["_if"]()


def test_empty_settings_no_operations(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("system.py", {**SYSTEM_DEFAULTS, "systemd_settings": {}})
    # The record of deployed sysctl parameters and udev rules is the only read.
    assert not harness.calls and harness.fact_requests == [("FileContents", None)]


def test_import_preserves_existing_and_excludes_unknown(tmp_path):
    module = load_module("scripts/sync-systemd.py", "tested_sync_systemd")
    config = tmp_path / "journald.conf"
    config.write_text("[Journal]\nStorage=persistent\nCompress=no\nUnknown=synthetic-private-value\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    source = "systemd_settings = {'journald': {'Storage': 'volatile'}}\nother = 'unchanged'\n"
    args = SimpleNamespace(systemd_config_file=[config], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "systemd_settings")[0] == {
        "journald": {"Storage": "volatile", "Compress": "no"},
    }
    assert "synthetic-private-value" not in updated
    assert assignment(updated, "other")[0] == "unchanged"
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


def test_conflicting_files_refused(tmp_path):
    module = load_module("scripts/sync-systemd.py", "tested_sync_systemd_conflict")
    folder = tmp_path / "journald.conf.d"
    folder.mkdir()
    first, second = folder / "10-first.conf", folder / "20-second.conf"
    first.write_text("[Journal]\nStorage=persistent\n", encoding="utf-8")
    second.write_text("[Journal]\nStorage=volatile\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Conflicting"):
        module.selected_settings([first, second])


@pytest.mark.parametrize("action", ["ignore", "poweroff", "reboot", "halt", "kexec", "suspend", "hibernate",
                                    "hybrid-sleep", "suspend-then-hibernate", "lock"])
def test_logind_actions_roundtrip(action):
    options = {"HandleLidSwitch": action, "IdleAction": action, "IdleActionSec": 300}
    assert parse_selected("logind", render("logind", options)) == {**options, "IdleActionSec": "300"}


def test_logind_import_is_additive(tmp_path):
    module = load_module("scripts/sync-systemd.py", "tested_sync_logind")
    folder = tmp_path / "logind.conf.d"
    folder.mkdir()
    path = folder / "20-custom.conf"
    path.write_text("[Login]\nHandleLidSwitch=ignore\nIdleAction=lock\nIdleActionSec=30min\nUnknown=synthetic-private-value\n",
                    encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    source = "systemd_settings = {'logind': {'HandleLidSwitch': 'suspend'}}\n"
    args = SimpleNamespace(systemd_config_file=[path], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "systemd_settings")[0] == {
        "logind": {"HandleLidSwitch": "suspend", "IdleAction": "lock", "IdleActionSec": "30min"},
    }
    assert "synthetic-private-value" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
