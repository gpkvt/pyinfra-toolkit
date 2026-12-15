"""Supplementary group deployment and inventory discovery regressions."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment


SYSTEM_DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
SYSTEM_DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "username": "tester"})


@pytest.mark.parametrize("groups,facts,expected", [
    ([], {}, []),
    (["audio"], {("Command", "id -Gn -- tester"): "tester audio"}, []),
    (["audio", "video", "audio"], {
        ("Command", "id -Gn -- tester"): "tester audio",
        ("Command", "getent group video"): "video:x:44:",
    }, ["video"]),
])
def test_additive_group_membership(pyinfra_task_harness, groups, facts, expected):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts.update(facts)
    harness.load("system.py", {**SYSTEM_DEFAULTS, "supplementary_groups": groups})
    operations = [kwargs for namespace, operation, kwargs in harness.calls
                  if (namespace, operation) == ("server", "user")]
    assert [group for kwargs in operations for group in kwargs["groups"]] == expected
    assert all(kwargs["append"] and not kwargs["ensure_home"] and kwargs["user"] == "tester"
               for kwargs in operations)
    assert len(operations) == len(harness.calls)


@pytest.mark.parametrize("groups,facts", [
    (["-bad"], {}),
    (["audio"], {("Command", "id -Gn -- tester"): ""}),
    (["audio"], {("Command", "id -Gn -- tester"): "tester", ("Command", "getent group audio"): ""}),
])
def test_invalid_or_unavailable_groups_never_schedule_changes(pyinfra_task_harness, groups, facts):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts.update(facts)
    with pytest.raises(ValueError):
        harness.load("system.py", {**SYSTEM_DEFAULTS, "supplementary_groups": groups})
    assert not harness.calls


@pytest.fixture(name="collector")
def group_collector(monkeypatch):
    module = load_module("scripts/sync-users.py", "tested_sync_users")
    monkeypatch.setattr(module.os, "getuid", lambda: 1000)
    monkeypatch.setattr(module.pwd, "getpwuid", lambda _uid: SimpleNamespace(pw_name="tester"))
    answers = {
        ("id", "-Gn", "--", "tester"): "tester audio video audio\n",
        ("id", "-gn", "--", "tester"): "tester\n",
    }
    monkeypatch.setattr(module, "read_command", lambda *args: answers[args])
    return module


def test_import_excludes_primary_and_preserves_existing(collector, tmp_path):
    inventory = tmp_path / "inventory.py"
    source = "username = 'tester'\nsupplementary_groups = ['old', 'audio']\nother = 'unchanged'\n"
    args = SimpleNamespace(verbose=False, diff=True)
    updated = collector.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "supplementary_groups")[0] == ["old", "audio", "video"]
    assert assignment(updated, "other")[0] == "unchanged"
    assert collector.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


def test_import_refuses_wrong_account(collector, tmp_path):
    with pytest.raises(ValueError, match="username"):
        collector.collect(tmp_path, tmp_path / "inventory.py", "username = 'other'\n", SimpleNamespace())


@pytest.mark.parametrize("groups,primary", [("", "tester"), ("tester bad/group", "tester"), ("audio", "tester")])
def test_unsupported_discovery_fails(collector, monkeypatch, groups, primary):
    answers = {("id", "-Gn", "--", "tester"): groups, ("id", "-gn", "--", "tester"): primary}
    monkeypatch.setattr(collector, "read_command", lambda *args: answers[args])
    with pytest.raises(ValueError):
        collector.discover_groups("tester")
