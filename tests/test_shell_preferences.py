"""Exercise reviewed shell definitions without executing startup scripts."""

import os
from types import SimpleNamespace

import pytest

from conftest import load_module
from helpers.shell_preferences import discover, render
from sync_inventory import assignment


def test_literal_alias_and_function():
    settings = discover("alias ll='ls -lah'\nexport PAGER=less\nmkcd() {\n mkdir -p -- \"$1\"\n cd -- \"$1\"\n}\n")
    assert settings == {"aliases": {"ll": "ls -lah"}, "environment": {"PAGER": "less"},
                        "functions": {"mkcd": 'mkdir -p -- "$1"\n cd -- "$1"'}}
    rendered = render(settings)
    assert "alias ll='ls -lah'" in rendered
    assert "export PAGER=less" in rendered
    assert "function mkcd()" in rendered


@pytest.mark.parametrize("source", ["export TOKEN=unique-synthetic", "export PWD=/tmp",
                                    "export PAGER=$(touch /tmp/no)", "echo unwanted",
                                    "alias ll=ls\nalias ll=other", "broken() {\n echo x"])
def test_unsafe_discovery(source):
    with pytest.raises(ValueError):
        discover(source)


def test_function_body_is_quoted():
    result = render({"functions": {"demo": "echo 'hello'; }"}})
    assert "eval " in result
    assert result.endswith("\n}\n")


def test_additive_import(tmp_path):
    module = load_module("scripts/sync-shell.py", "shell_collector")
    selected = tmp_path / "reviewed.zsh"
    selected.write_text("alias ll='ls -lah'\nexport PAGER=less\n", encoding="utf-8")
    assert selected.stat().st_uid == os.getuid()
    inventory = tmp_path / "inventory.py"
    source = "shell_preferences = {'aliases': {'ll': 'ls -l'}}\nother = True\n"
    args = SimpleNamespace(shell_file=[selected], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "shell_preferences")[0] == {"aliases": {"ll": "ls -l"}, "environment": {"PAGER": "less"}}
    assert "other = True" in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
