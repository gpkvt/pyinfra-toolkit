"""Verify the native plan protocol and real isolated dry-runs."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


def load_plugin():
    path = Path(__file__).resolve().parents[1] / "scripts/check-config.py"
    spec = importlib.util.spec_from_file_location("check_config", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def operation(identity, definite=None, conditional=None):
    return {"op_hash": identity, "name": "synthetic-private-operation-527",
            "args": ["synthetic-private-argument-527"],
            "hosts_with_change": definite if definite is not None else [],
            "hosts_with_conditional_change": conditional if conditional is not None else []}


def document(operations, results=None):
    return json.dumps({"plan": operations, "results": results}, indent=2)


@pytest.mark.parametrize("operations,expected,counts", [
    ([operation("one")], 0, (0, 0, 1)),
    ([operation("one", ["@local"]), operation("two")], 1, (1, 0, 1)),
    ([operation("one", conditional=["@local"])], 1, (0, 1, 0)),
    ([operation("one", ["@local"]), operation("two", conditional=["@local"])], 1, (1, 1, 0)),
])
def test_native_plan_status_and_privacy(operations, expected, counts):
    plugin = load_plugin()
    rows = plugin.plan_rows("synthetic-private-preamble-527\n" + document(operations) + "\n")
    code, output = plugin.summarize(rows, verbose=True)
    assert code == expected
    assert output.startswith("WARNING" if expected else "OK")
    for metric, count in zip(("changes", "conditional_changes", "unchanged"), counts):
        assert f"{metric}={count};;;;" in output
    assert "synthetic-private-" not in output
    assert ("Operation " in output) == bool(expected)


@pytest.mark.parametrize("payload", [
    "",
    "not-json",
    document([]),
    document([operation("one")], results={}),
    document([operation("one"), operation("one")]),
    document([operation("one", ["other-host"])]),
    document([operation("one", ["@local", "@local"])]),
    document([operation("one", ["@local"], ["@local"])]),
    document([{"op_hash": "one"}]),
    document([None]),
    json.dumps({"plan": [operation("one")]}),
    document([operation("one")]) + "\ntrailing output",
])
def test_invalid_or_incomplete_plan_is_not_ok(payload):
    with pytest.raises(ValueError):
        load_plugin().plan_rows(payload)


@pytest.mark.parametrize("result,expected", [
    ((0, document([operation("one")])), 0),
    ((0, document([operation("one", ["@local"])])), 1),
    ((1, "synthetic-private-failure-527"), 2),
    ((0, "synthetic-private-invalid-527"), 3),
    (subprocess.TimeoutExpired("synthetic-private-command-527", 5), 3),
    (OSError("synthetic-private-exception-527"), 3),
])
def test_cli_runs_only_dry_plan(tmp_path, monkeypatch, capsys, result, expected):
    plugin = load_plugin()
    inventory = tmp_path / "inventory.py"
    deploy = tmp_path / "deploy.py"
    inventory.touch()
    deploy.touch()

    def run(command, timeout):
        assert command == ["/usr/bin/pyinfra", str(inventory), str(deploy),
                           "--dry", "--json", "--limit", "@local", "--fail-percent", "0"]
        assert timeout == 5
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(plugin, "run_plan", run)
    assert plugin.main(["--inventory", str(inventory), "--deploy", str(deploy),
                        "--pyinfra", "/usr/bin/pyinfra", "--timeout", "5"]) == expected
    captured = capsys.readouterr()
    assert captured.out.startswith(("OK", "WARNING", "CRITICAL", "UNKNOWN")[expected])
    assert "synthetic-private-" not in captured.out + captured.err


def test_process_input_and_environment_are_isolated(tmp_path, monkeypatch):
    plugin = load_plugin()
    monkeypatch.setattr(plugin, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/apt.py")
    monkeypatch.setenv("PYINFRA_YES", "1")
    code, output = plugin.run_plan([
        sys.executable, "-c",
        "import os, sys; assert not sys.stdin.read(); "
        "assert 'PYINFRA_TOOLKIT_TASKS' not in os.environ; "
        "assert 'PYINFRA_YES' not in os.environ; "
        "assert os.environ['PYINFRA_PROGRESS'] == 'off'; print('fixture')",
    ], 5)
    assert code == 0 and output == "fixture\n"
    with pytest.raises(subprocess.TimeoutExpired):
        plugin.run_plan([sys.executable, "-c", "import time; time.sleep(60)"], 0.1)


def test_real_pyinfra_plan_does_not_modify_target(tmp_path, monkeypatch, capsys):
    """Run installed pyinfra only against disposable paths and without sudo."""
    plugin = load_plugin()
    monkeypatch.setattr(plugin, "ROOT", tmp_path)
    program = shutil.which("pyinfra")
    assert program, "pyinfra must be installed as declared in pyproject.toml"
    inventory = tmp_path / "inventory.py"
    inventory.write_text("local_hosts = [('@local', {'_sudo': False})]\n", encoding="utf-8")
    source = tmp_path / "source"
    source.write_text("fixture\n", encoding="utf-8")
    target = tmp_path / "target"
    deploy = tmp_path / "deploy.py"
    deploy.write_text(
        "from pyinfra.operations import files\n"
        "print('synthetic-private-preamble-527')\n"
        f"files.put(name='synthetic-private-operation-527', src={str(source)!r}, "
        f"dest={str(target)!r}, mode='0644', _sudo=False)\n",
        encoding="utf-8",
    )
    args = ["--pyinfra", program, "--verbose", "--timeout", "60"]
    assert plugin.main(args) == 1
    assert not target.exists()
    assert "synthetic-private-" not in capsys.readouterr().out
    target.write_bytes(source.read_bytes())
    target.chmod(0o644)
    before = target.stat().st_mtime_ns
    assert plugin.main(args) == 0
    assert target.read_bytes() == source.read_bytes()
    assert target.stat().st_mtime_ns == before
    assert "synthetic-private-" not in capsys.readouterr().out
    target.write_text("changed\n", encoding="utf-8")
    assert plugin.main(args) == 1
    assert target.read_text(encoding="utf-8") == "changed\n"
    assert "synthetic-private-" not in capsys.readouterr().out
