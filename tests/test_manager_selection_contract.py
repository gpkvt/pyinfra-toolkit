"""Verify the explicit task-selection contract and static diagnostics."""
import ast
from pathlib import Path
import subprocess

import pytest

import manager
from manager_support import project_advice_context, secret_references

from helpers.task_selection import selectable_tasks


def test_toolkit_manifest_matches_orchestration(monkeypatch):
    """A new or removed toolkit task must be reflected in the declaration."""
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(manager, "ROOT", root)
    tree = ast.parse((root / "deploy.py").read_text(encoding="utf-8"))
    assert manager.selection_paths("deploy.py", tree) == selectable_tasks(root)


def test_generic_selection_and_diagnostics(monkeypatch, tmp_path):
    """Discover declared files without imports, and run only the original entrypoint."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    for name in ("PYINFRA_MANAGER_INVENTORY", "PYINFRA_MANAGER_DEPLOYMENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "stale")
    monkeypatch.setenv("PYINFRA_MANAGER_SELECTED_TASKS", "stale")
    (tmp_path / "inventory.py").write_text("web = ['node']\n", encoding="utf-8")
    (tmp_path / "deploy.py").write_text(
        "PYINFRA_MANAGER_TASKS = ['configure.py']\n"
        "PYINFRA_MANAGER_TASK_ENV = 'PYINFRA_MANAGER_SELECTED_TASKS'\n"
        "raise RuntimeError('discovery must never execute project code')\n", encoding="utf-8")
    (tmp_path / "configure.py").write_text(
        "host.data.get('feature')\nsecrets.get('api_token')\n"
        "local.include('nested.py')\n", encoding="utf-8")
    (tmp_path / "nested.py").write_text("host.data.get('nested_feature')\n", encoding="utf-8")
    catalog = {row["path"]: row for row in manager.discover_tasks()}
    assert catalog["configure.py"]["selectable"]
    analysis = manager.project_analysis()
    assert analysis["declared_tasks"] == {"deploy.py": ["configure.py"]}
    assert analysis["includes"]["deploy.py"] == []
    assert analysis["includes"]["configure.py"] == ["nested.py"]
    assert analysis["references"]["feature"] == ["configure.py"]
    assert analysis["references"]["nested_feature"] == ["nested.py"]
    assert secret_references(tmp_path, analysis["includes"])["tasks"]["api_token"] == ["configure.py"]
    context = project_advice_context(tmp_path, analysis)
    assert context["declared_task_count"] == 1
    assert "configure.py" not in repr(context)
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(manager.subprocess, "run", run)
    assert manager.run_deployment("node", tasks=["configure.py"])["dry_run"]
    command, options = calls[-1]
    assert "deploy.py" in command
    assert "configure.py" not in command
    assert "--dry" in command
    assert options["env"]["PYINFRA_MANAGER_SELECTED_TASKS"] == "configure.py"
    assert "PYINFRA_TOOLKIT_TASKS" not in options["env"]
    assert "shell" not in options
    for tasks in ([], ["nested.py"], ["../outside.py"]):
        with pytest.raises(manager.ManagerError, match="Unsupported partial"):
            manager.run_deployment("node", apply=True, tasks=tasks)
    assert len(calls) == 1
    manager.run_deployment("node")
    assert "PYINFRA_MANAGER_SELECTED_TASKS" not in calls[-1][1]["env"]
    assert "PYINFRA_TOOLKIT_TASKS" not in calls[-1][1]["env"]


@pytest.mark.parametrize("path", ["./deploy.py", "../outside.py", "/tmp/outside.py", "linked.py"])
def test_declared_task_paths_cannot_redirect(monkeypatch, tmp_path, path):
    """Reject the deployment itself and external or symlinked task paths."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "deploy.py").touch()
    (tmp_path / "linked.py").symlink_to(tmp_path / "deploy.py")
    tree = ast.parse(f"PYINFRA_MANAGER_TASKS = [{path!r}]")
    with pytest.raises(manager.ManagerError):
        manager.selection_paths("deploy.py", tree)


def test_selection_environment_cannot_replace_unrelated_variables():
    """The project contract cannot make task paths override PATH or LD_PRELOAD."""
    tree = ast.parse("PYINFRA_MANAGER_TASK_ENV = 'PATH'")
    with pytest.raises(manager.ManagerError, match="Unsupported"):
        manager.selection_environment(tree)


def test_invalid_manifest_is_diagnostic_not_a_reason_to_hide_other_references(monkeypatch, tmp_path):
    """Invalid selection disables partial runs while ordinary static analysis remains useful."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_DEPLOYMENT", raising=False)
    deploy = tmp_path / "deploy.py"
    deploy.write_text("PYINFRA_MANAGER_TASKS = ['../outside.py']\nhost.data.get('feature')\n", encoding="utf-8")
    analysis = manager.project_analysis()
    assert analysis["declared_tasks"] == {}
    assert analysis["references"]["feature"] == ["deploy.py"]
    assert analysis["warnings"]["deploy.py"]
    with pytest.raises(manager.ManagerError):
        manager.discover_tasks()
    deploy.write_text("broken = (\n", encoding="utf-8")
    assert manager.project_analysis()["warnings"]["deploy.py"] == ["Source could not be parsed"]


def test_generic_partial_deployment_preserves_initialization_and_dry_run(monkeypatch, tmp_path):
    """Run real pyinfra only against disposable local marker files."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_MANAGER_INVENTORY", "inventory.py")
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", "deploy.py")
    monkeypatch.setenv("PYINFRA_MANAGER_SELECTED_TASKS", "stale")
    for name in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        directory = tmp_path / name.lower()
        directory.mkdir()
        monkeypatch.setenv(name, str(directory))
    (tmp_path / "inventory.py").write_text("web = ['@local']\n", encoding="utf-8")
    initial = tmp_path / "initial"
    first = tmp_path / "first"
    second = tmp_path / "second"
    (tmp_path / "deploy.py").write_text(
        "import os\nfrom pyinfra import local\nfrom pyinfra.operations import files\n"
        "PYINFRA_MANAGER_TASKS = ['one.py', 'two.py']\n"
        "PYINFRA_MANAGER_TASK_ENV = 'PYINFRA_MANAGER_SELECTED_TASKS'\n"
        "raw = os.environ.get(PYINFRA_MANAGER_TASK_ENV)\n"
        "selected = set(raw.split(',')) if raw is not None else set(PYINFRA_MANAGER_TASKS)\n"
        "if not selected or not selected <= set(PYINFRA_MANAGER_TASKS):\n"
        "    raise ValueError('unsupported selection')\n"
        f"files.file(path={str(initial)!r})\n"
        "for path in PYINFRA_MANAGER_TASKS:\n"
        "    if path in selected:\n"
        "        local.include(path)\n", encoding="utf-8")
    for name, marker in (("one.py", first), ("two.py", second)):
        (tmp_path / name).write_text(
            f"from pyinfra.operations import files\nfiles.file(path={str(marker)!r})\n", encoding="utf-8")
    assert manager.run_deployment("@local", tasks=["one.py"])["returncode"] == 0
    assert not any(path.exists() for path in (initial, first, second))
    assert manager.run_deployment("@local", apply=True, tasks=["one.py"])["returncode"] == 0
    assert initial.is_file() and first.is_file()
    assert not second.exists()
    before = first.stat().st_mtime_ns
    assert manager.run_deployment("@local", apply=True, tasks=["one.py"])["returncode"] == 0
    assert first.stat().st_mtime_ns == before
    assert not second.exists()
    assert manager.run_deployment("@local", apply=True)["returncode"] == 0
    assert second.is_file()
