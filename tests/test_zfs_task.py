"""Regression tests for the opt-in native ZFS package task."""

from conftest import ROOT
from helpers.task_selection import selectable_tasks


def test_zfs_task_installs_tools_only_when_enabled(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()

    harness.load("zfs.py", {"zfs": {"enabled": False}})
    assert harness.calls == []

    harness.load("zfs.py", {"zfs": {"enabled": True}})
    assert len(harness.calls) == 1
    namespace, operation, kwargs = harness.calls[0]
    assert (namespace, operation) == ("apt", "packages")
    assert kwargs["packages"] == ["zfsutils-linux", "zfs-zed"]
    assert kwargs["present"] is True
    assert kwargs["_sudo"] is True
    assert not any(namespace in {"server", "systemd", "files"} for namespace, _, _ in harness.calls)


def test_zfs_task_is_documented_and_registered_for_partial_deployments():
    deploy = (ROOT / "deploy.py").read_text(encoding="utf-8")
    assert '"tasks/zfs.py"' in deploy
    assert "tasks/zfs.py" in selectable_tasks(ROOT)
    assert "tasks/zfs.py" in (ROOT / "docs/tasks.md").read_text(encoding="utf-8")
    assert "zfs.enabled" in (ROOT / "docs/feature-reference.md").read_text(encoding="utf-8")
