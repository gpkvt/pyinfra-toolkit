"""Retired sysctl parameters and udev rules are removed only when this toolkit deployed them."""

import json
import sys

import pytest

from helpers import system_settings_state as settings_state

DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}})
RULE = 'KERNEL=="example0", MODE="0600"'
RULE_PATH = "/etc/udev/rules.d/90-example.rules"


def record(sysctl=None, udev=None):
    """Return recorded state as a file fact."""
    return settings_state.render({
        "sysctl": sysctl or {},
        "udev": {name: settings_state.digest(content) for name, content in (udev or {}).items()},
    }).splitlines()


def deploy(harness, monkeypatch, target, **configuration):
    """Run the task against target files and return its operations, warnings and reload inputs."""
    warnings, reload_inputs = [], []
    harness.enable_strict_facts()
    harness.explicit_facts.update({("FileContents", path): lines for path, lines in target.items()})
    monkeypatch.setattr(settings_state.pyinfra.logger, "warning",
                        lambda message, *args: warnings.append(message % args))
    monkeypatch.setattr(sys.modules["pyinfra.operations.util"], "any_changed",
                        lambda *operations: reload_inputs.extend(operations) or (lambda: True))
    harness.load("system.py", {**DEFAULTS, **configuration})
    return harness.calls, warnings, reload_inputs


def written(calls, path):
    """Return content written to path, or None."""
    return next((kwargs["src"].getvalue() for namespace, name, kwargs in calls
                 if (namespace, name) == ("files", "put") and kwargs["dest"] == path), None)


def removed(calls):
    """Return removed paths, all of which need sudo."""
    removals = [kwargs for namespace, name, kwargs in calls if (namespace, name) == ("files", "file")]
    assert all(kwargs["present"] is False and kwargs["_sudo"] is True for kwargs in removals)
    return [kwargs["path"] for kwargs in removals]


def test_deployed_settings_are_recorded_without_rule_contents(pyinfra_task_harness, monkeypatch):
    calls, warnings, _ = deploy(
        pyinfra_task_harness, monkeypatch, {settings_state.SYSCTL_FILE: None},
        sysctl={"vm.swappiness": 10, "kernel.printk": [4, 4, "1", 7]}, udev={"90-example.rules": RULE},
    )
    assert written(calls, settings_state.SYSCTL_FILE) == "vm.swappiness = 10\nkernel.printk = 4 4 1 7\n"
    state = written(calls, settings_state.STATE_FILE)
    assert json.loads(state) == {
        "sysctl": {"vm.swappiness": "10", "kernel.printk": "4 4 1 7"},
        "udev": {"90-example.rules": settings_state.digest(RULE + "\n")},
    }
    assert "example0" not in state
    # An interrupted deployment must not record what it did not apply.
    assert calls[-1][2]["dest"] == settings_state.STATE_FILE
    assert not warnings and not removed(calls)


def test_unchanged_settings_write_nothing(pyinfra_task_harness, monkeypatch):
    calls, warnings, _ = deploy(pyinfra_task_harness, monkeypatch, {
        settings_state.STATE_FILE: record({"vm.swappiness": "10"}, {"90-example.rules": RULE + "\n"}),
        settings_state.SYSCTL_FILE: ["# local", "vm.swappiness=10"],
    }, sysctl={"vm.swappiness": 10}, udev={"90-example.rules": RULE})
    assert written(calls, settings_state.SYSCTL_FILE) is None
    assert written(calls, settings_state.STATE_FILE) is None
    assert not warnings and not removed(calls)


def test_emptied_settings_remove_deployed_entries_and_reload(pyinfra_task_harness, monkeypatch):
    calls, warnings, reload_inputs = deploy(pyinfra_task_harness, monkeypatch, {
        settings_state.STATE_FILE: record({"vm.swappiness": "10"}, {"90-example.rules": RULE + "\n"}),
        settings_state.SYSCTL_FILE: ["vm.swappiness = 10"],
        RULE_PATH: [RULE],
    })
    assert removed(calls) == [settings_state.SYSCTL_FILE, RULE_PATH, settings_state.STATE_FILE]
    assert len(reload_inputs) == 1
    reload = next(kwargs for namespace, name, kwargs in calls if (namespace, name) == ("server", "shell"))
    assert reload["commands"] == ["udevadm control --reload-rules"] and reload["_if"]()
    assert not warnings


def test_retired_entries_are_removed_beside_remaining_and_administrator_entries(pyinfra_task_harness, monkeypatch):
    calls, _, _ = deploy(pyinfra_task_harness, monkeypatch, {
        settings_state.STATE_FILE: record({"vm.swappiness": "10", "kernel.sysrq": "1"}),
        settings_state.SYSCTL_FILE: ["# vm.swappiness = 10", "fs.file-max = 99", "vm.swappiness = 10", "kernel.sysrq = 1"],
    }, sysctl={"kernel.sysrq": 1})
    assert written(calls, settings_state.SYSCTL_FILE) == (
        "# vm.swappiness = 10\nfs.file-max = 99\nkernel.sysrq = 1\n"
    )
    assert json.loads(written(calls, settings_state.STATE_FILE))["sysctl"] == {"kernel.sysrq": "1"}


def test_entries_edited_on_the_target_are_kept_with_a_warning(pyinfra_task_harness, monkeypatch):
    calls, warnings, _ = deploy(pyinfra_task_harness, monkeypatch, {
        settings_state.STATE_FILE: record({"vm.swappiness": "10"}, {"90-example.rules": RULE + "\n"}),
        settings_state.SYSCTL_FILE: ["vm.swappiness = 30"],
        RULE_PATH: [RULE, "# local change"],
    })
    assert removed(calls) == [settings_state.STATE_FILE]
    assert written(calls, settings_state.SYSCTL_FILE) is None
    assert len(warnings) == 2 and "vm.swappiness" in warnings[0] and RULE_PATH in warnings[1]


def test_entries_already_gone_only_clear_the_record(pyinfra_task_harness, monkeypatch):
    calls, warnings, _ = deploy(pyinfra_task_harness, monkeypatch, {
        settings_state.STATE_FILE: record({"vm.swappiness": "10"}, {"90-example.rules": RULE + "\n"}),
        settings_state.SYSCTL_FILE: None,
        RULE_PATH: None,
    })
    assert removed(calls) == [settings_state.STATE_FILE] and len(calls) == 1
    assert not warnings


@pytest.mark.parametrize("content", [
    "not json", "[]", "{}", '{"sysctl": [], "udev": {}}',
    '{"sysctl": {"vm.swappiness": 10}, "udev": {}}',
    '{"sysctl": {}, "udev": {"../90-example.rules": "x"}}',
    '{"sysctl": {}, "udev": {"90-example.rules": null}}',
])
def test_invalid_record_stops_before_removing_anything(pyinfra_task_harness, monkeypatch, content):
    with pytest.raises(ValueError, match="Invalid /var/lib/pyinfra-toolkit/system-settings.json"):
        deploy(pyinfra_task_harness, monkeypatch, {settings_state.STATE_FILE: [content]})
    assert not pyinfra_task_harness.calls


@pytest.mark.parametrize(("lines", "expected"), [
    # Left behind by changing a value from 10 to 20 and back: 20 would win after a reboot.
    (["vm.swappiness = 10", "fs.file-max = 99", "vm.swappiness = 20"], "fs.file-max = 99\nvm.swappiness = 10\n"),
    (["vm.swappiness = 20"], "vm.swappiness = 10\n"),
    (["vm.swappiness = 10", "vm.swappiness = 10"], "vm.swappiness = 10\n"),
    (["; vm.swappiness = 20", "vm.swappiness=10"], "; vm.swappiness = 20\nvm.swappiness=10\n"),
])
def test_configured_parameter_has_one_effective_assignment(lines, expected):
    content = settings_state.text(lines)
    result, edited = settings_state.reconcile_sysctl(content, {"vm.swappiness": "10"}, {"vm.swappiness": "20"})
    assert (result, edited) == (expected, [])
    assert settings_state.reconcile_sysctl(result, {"vm.swappiness": "10"}, {}) == (result, [])
