"""Tests for selected Git configuration and safe discovery."""

from pathlib import Path
from types import SimpleNamespace
import os

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.git_preferences import discover, render, validate


def test_discovery_ignores_credentials_shell_aliases_and_duplicates():
    output = ("user.name\nExample\0user.email\nexample@example.invalid\0"
              "credential.helper\nstore\0http.extraheader\nAuthorization: Bearer SYNTHETIC_ABC123\0"
              "alias.st\nstatus --short\0alias.shell\n!echo nope\0alias.other\nlog --exec=bad\0"
              "pull.ff\nonly\0pull.ff\nfalse\0include.path\n/some/file\0")
    assert discover(output) == {"user.name": "Example", "user.email": "example@example.invalid",
                                "alias.st": "status --short"}


@pytest.mark.parametrize("settings", [{"credential.helper": "store"}, {"alias.x": "!echo bad"},
                                      {"user.name": "x\n[credential]"}, {"alias.x": "log --exec=bad"}])
def test_validation_rejects_unsafe_preferences(settings):
    with pytest.raises(ValueError):
        validate(settings)


def test_render_preserves_baseline_and_quotes_values():
    baseline = "[credential]\n    helper = store\n"
    assert render(baseline, {}) == baseline
    result = render(baseline, {"user.name": 'Example "Name"', "alias.st": "status --short"})
    assert result.startswith(baseline)
    assert 'name = "Example \\"Name\\""' in result
    assert 'st = "status --short"' in result


def test_task_uses_selected_preferences_without_credential_changes(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("git.py", {"git_settings": {"user.name": "Example", "alias.st": "status --short"}})
    puts = [kw for namespace, name, kw in harness.calls if (namespace, name) == ("files", "put")]
    assert len(puts) == 1
    assert puts[0]["dest"] == "/home/tester/.gitconfig"
    text = puts[0]["src"].getvalue()
    assert "helper = store" in text
    assert 'name = "Example"' in text
    assert not harness.fact_requests


def test_collector_preserves_declared_settings(tmp_path, monkeypatch):
    module = load_module("scripts/sync-git.py", "git_collector")
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / ".gitconfig").touch()
    def read(*command):
        assert command == ("git", "config", "--file", str(tmp_path / ".gitconfig"), "--null", "--list", "--no-includes")
        return "user.name\nDifferent\0alias.st\nstatus --short\0credential.helper\nstore\0"
    monkeypatch.setattr(module, "read_command", read)
    source = "git_settings = {'user.name': 'Configured'}\n"
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "git_settings")[0] == {"user.name": "Configured", "alias.st": "status --short"}
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
