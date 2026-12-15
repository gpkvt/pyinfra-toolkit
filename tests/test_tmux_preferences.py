"""Test selected tmux preferences without starting a tmux server."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.tmux_preferences import discover, render


SETTINGS = {"mouse": False, "base-index": 0, "pane-base-index": 2, "pane-border-status": "bottom",
            "history-limit": 50000, "escape-time": 0, "status-position": "top", "renumber-windows": True,
            "focus-events": True}


@pytest.mark.parametrize("settings", [{}, SETTINGS])
def test_roundtrip(settings):
    assert discover(render(settings)) == settings


@pytest.mark.parametrize("settings", [{"mouse": 1}, {"base-index": True}, {"escape-time": -1},
                                    {"history-limit": 1000001}, {"pane-border-status": "top; run-shell x"},
                                    {"unknown": 1}, {1: 2}, []])
def test_invalid(settings):
    with pytest.raises(ValueError):
        render(settings)


@pytest.mark.parametrize("source", ["set -g mouse on; run-shell evil", "set -s mouse on",
                                  "set -g mouse on\nset -g mouse off", "set -g mouse yes",
                                  "set -g history-limit 1000001", "source-file other",
                                  "set -gw pane-base-index 1\nrun-shell foo"])
def test_invalid_source(source):
    with pytest.raises(ValueError):
        discover(source)


def test_window_alias():
    assert discover("setw -g pane-base-index 2\n") == {"pane-base-index": 2}


def test_deploy_fragment_only_changes_do_not_update_plugins(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("tmux.py", {"tmux_settings": SETTINGS})
    puts = {kw["dest"]: (kw, result) for namespace, operation, kw, result in harness.operation_results
            if (namespace, operation) == ("files", "put")}
    fragment, result = puts["/home/tester/.config/tmux/90-pyinfra-toolkit.conf"]
    assert discover(fragment["src"].getvalue()) == SETTINGS
    assert fragment["mode"] == "640"
    main, main_result = puts["/home/tester/.tmux.conf"]
    assert main["src"].getvalue().endswith("source-file ~/.config/tmux/90-pyinfra-toolkit.conf\n")
    result.changed = True
    plugin = next(kw for namespace, operation, kw in harness.calls if (namespace, operation) == ("server", "shell"))
    assert not plugin["_if"]()
    main_result.changed = True
    assert plugin["_if"]()
    assert not harness.fact_requests


def test_empty_settings_keep_base_configuration(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("tmux.py", {"tmux_settings": {}})
    puts = {kw["dest"]: kw for namespace, operation, kw in harness.calls if (namespace, operation) == ("files", "put")}
    assert puts["/home/tester/.tmux.conf"]["src"] == "files/tmux/tmux.conf"
    assert "/home/tester/.config/tmux/90-pyinfra-toolkit.conf" not in puts
    assert not harness.fact_requests


def test_invalid_settings_schedule_nothing(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError):
        harness.load("tmux.py", {"tmux_settings": {"escape-time": -1}})
    assert not harness.calls and not harness.fact_requests


def test_sync_additive_and_noop(tmp_path):
    module = load_module("scripts/sync-shell.py", "tmux_collector")
    selected = tmp_path / "options.conf"
    selected.write_text(render(SETTINGS), encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    source = "tmux = False\ntmux_settings = {'mouse': True}\n"
    args = SimpleNamespace(shell_file=[], tmux_file=[selected], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "tmux")[0] is False
    assert assignment(updated, "tmux_settings")[0] == {**SETTINGS, "mouse": True}
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
    assert module.collect(tmp_path, inventory, source, SimpleNamespace(shell_file=[], tmux_file=[],
                                                                       verbose=False, diff=True)) == source


def test_sync_refuses_conflicts_and_links(tmp_path):
    module = load_module("scripts/sync-shell.py", "tmux_collector_conflicts")
    first = tmp_path / "first.conf"
    second = tmp_path / "second.conf"
    first.write_text("set -g mouse on\n", encoding="utf-8")
    second.write_text("set -g mouse off\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(shell_file=[], tmux_file=[first, second], verbose=False, diff=True)
    with pytest.raises(ValueError, match="Conflicting"):
        module.collect(tmp_path, inventory, "", args)
    link = tmp_path / "link.conf"
    link.symlink_to(first)
    args.tmux_file = [link]
    with pytest.raises(ValueError, match="regular"):
        module.collect(tmp_path, inventory, "", args)
    assert not inventory.exists()


def test_sync_refuses_other_inventory(tmp_path):
    module = load_module("scripts/sync-shell.py", "tmux_other_inventory")
    group = tmp_path / "group_data"
    group.mkdir()
    (group / "workstation.py").write_text("tmux_settings = {}\n", encoding="utf-8")
    args = SimpleNamespace(shell_file=[], tmux_file=[Path("/must-not-read")], verbose=False, diff=True)
    with pytest.raises(ValueError, match="Select the inventory"):
        module.collect(tmp_path, group / "@local.py", "", args)
