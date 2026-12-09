"""Standalone inventory discovery regression tests."""
import ast

import pytest

from manager import comprehension_hosts, inventory_targets


@pytest.mark.parametrize("expression,expected", [
    ("[(host, opts) for host, opts in machines.items()]", ["one", "two"]),
    ("[(host, opts) for host, opts in machines.items() if host not in disabled_hosts]", ["one", "two"]),
    ("[(host, opts) for host, opts in machines.items() if check(host)]", None),
    ("[(host, opts) for host, opts in dynamic.items()]", None),
    ("[(opts, host) for host, opts in machines.items()]", None),
])
def test_comprehension_hosts(expression, expected):
    declarations = {"machines": ast.parse("{'one': lookup(), 'two': {}}", mode="eval").body,
                    "disabled_hosts": ast.parse("{'two'}", mode="eval").body}
    assert comprehension_hosts(ast.parse(expression, mode="eval").body, declarations) == expected


def test_inventory_comprehension_respects_disabled_hosts(monkeypatch, tmp_path):
    monkeypatch.setattr("manager.ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    inventory = tmp_path / "inventory.py"
    source = ("machines = {'one': lookup(), 'two': {}}\n"
              "disabled_hosts = {'two'}\n"
              "production = [(host, opts) for host, opts in machines.items() if host not in disabled_hosts]\n"
              "raise RuntimeError('must never execute')\n")
    inventory.write_text(source, encoding="utf-8")
    assert inventory_targets()["groups"] == {"production": ["one"]}
    inventory.write_text(source + "disabled_hosts = lookup()\n", encoding="utf-8")
    assert not inventory_targets()["hosts"]
