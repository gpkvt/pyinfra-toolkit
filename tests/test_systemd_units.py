"""Test reviewed custom systemd units without running system services."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.systemd_units import MARKER, desired_files, normalize, reconcile

BODY = "[Service]\nType=oneshot\nExecStart=/usr/bin/true\n"
SETTINGS = {"system": {"example.service": {"content": BODY}}}
DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": [], "systemd_settings": {}, "mounts": {}})


def test_unit_adoption_preserves_unmanaged_files():
    content = desired_files("example.service", normalize(SETTINGS)["system"]["example.service"])["example.service"]
    assert content == MARKER + "\n" + BODY
    assert reconcile(None, content) == content
    assert reconcile(content, content) is None
    assert reconcile(BODY, content) == content
    with pytest.raises(ValueError, match="unmanaged"):
        reconcile("[Service]\nExecStart=/usr/bin/false\n", content)


@pytest.mark.parametrize("entry", [
    {"content": "[Service]\nEnvironment=PASSWORD=SYNTHETIC\n"},
    {"content": "[Timer]\nOnCalendar=daily\n"},
    {"content": BODY, "running": False, "restart_on_change": True},
    {"content": BODY, "dropins": {"../unsafe.conf": "[Service]\nNice=5\n"}},
])
def test_invalid_unit(entry):
    with pytest.raises(ValueError):
        normalize({"system": {"example.service": entry}})


def test_new_unit_reload_only_if_file_changed(pyinfra_task_harness):
    harness = pyinfra_task_harness
    answers = {("File", "/etc/systemd/system/example.service"): None}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("system.py", {**DEFAULTS, "systemd_units": SETTINGS})
    assert [(namespace, name) for namespace, name, _ in harness.calls] == [
        ("files", "put"), ("systemd", "daemon_reload"),
    ]
    assert not harness.calls[1][2]["_if"]()
    harness.operation_results[0][3].changed = True
    assert harness.calls[1][2]["_if"]()


def test_unchanged_unit_no_operations(pyinfra_task_harness):
    harness = pyinfra_task_harness
    path = "/etc/systemd/system/example.service"
    answers = {("File", path): {"user": "root", "group": "root", "mode": 644},
               ("FileContents", path): (MARKER + "\n" + BODY).splitlines()}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("system.py", {**DEFAULTS, "systemd_units": SETTINGS})
    assert not harness.calls


def test_import_selected_unit_without_lifecycle(tmp_path):
    module = load_module("scripts/sync-systemd.py", "unit_collector")
    unit = tmp_path / "example.service"
    unit.write_text(BODY, encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(systemd_config_file=[], system_unit_file=[unit], user_unit_file=[], verbose=False, diff=True)
    source = "# preserved\n"
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "systemd_units")[0] == SETTINGS
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
