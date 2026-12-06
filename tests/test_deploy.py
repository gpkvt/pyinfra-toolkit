# pylint: disable=W0613
"""Tests for conditional workstation task orchestration in deploy.py."""

import builtins
import sys
import types

import pytest

from conftest import Data, load_module


def run_deploy(monkeypatch, features, cron_jobs=None, docker=None):
    included = []
    data = Data(
        ssh_config=False,
        cron_jobs=cron_jobs or [],
        docker=docker or {},
        docker_sablier={"enabled": True},
        **features,
    )
    host = types.SimpleNamespace(data=data)
    local = types.SimpleNamespace(include=included.append)

    pyinfra = types.ModuleType("pyinfra")
    pyinfra.host = host
    pyinfra.local = local

    common = types.ModuleType("common")

    def initialize(_host, check_flatpak=False):
        builtins.flatpak = False
        builtins.secrets = {}

    common.initialize = initialize
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "common", common)
    monkeypatch.setattr(builtins, "secrets", {}, raising=False)
    monkeypatch.setattr(builtins, "flatpak", False, raising=False)

    load_module("deploy.py", "tested_deploy")
    return included


def test_deploy_includes_only_enabled_workstation_features(monkeypatch):
    included = run_deploy(
        monkeypatch,
        {
            "backup": {"enabled": True},
            "power": {"enabled": False},
            "hardware": {"enabled": True},
            "desktop": {},
        },
    )

    assert "tasks/workstation/backup.py" in included
    assert "tasks/workstation/hardware.py" in included
    assert not any("tasks/workstation/power.py" in path for path in included)
    assert not any("tasks/workstation/desktop.py" in path for path in included)


def test_deploy_does_not_include_workstation_tasks_when_group_data_missing(monkeypatch):
    included = run_deploy(monkeypatch, {})

    assert not any(path.startswith("tasks/workstation/") for path in included)


def test_deploy_includes_cosmic_only_when_workstation_feature_enabled(monkeypatch):
    disabled = run_deploy(monkeypatch, {"cosmic": {"enabled": False}})
    assert "tasks/workstation/cosmic/deploy.py" not in disabled

    enabled = run_deploy(monkeypatch, {"cosmic": {"enabled": True}})
    assert "tasks/workstation/cosmic/deploy.py" in enabled
    assert not any(path == "tasks/cosmic/deploy.py" for path in enabled)


def test_deploy_keeps_core_tasks_enabled(monkeypatch):
    included = run_deploy(monkeypatch, {})

    for path in (
        "tasks/apt.py",
        "tasks/hosts.py",
        "tasks/system.py",
        "tasks/git.py",
    ):
        assert path in included



def test_deploy_includes_cron_task_only_when_jobs_are_configured(monkeypatch):
    without_jobs = run_deploy(monkeypatch, {}, cron_jobs=[])
    assert "tasks/cron.py" not in without_jobs

    with_jobs = run_deploy(
        monkeypatch,
        {},
        cron_jobs=[{
            "name": "daily",
            "command": "/usr/local/bin/daily",
            "special_time": "@daily",
        }],
    )
    assert "tasks/cron.py" in with_jobs


def test_partial_deployment_preserves_gates_and_excludes_cleanup(monkeypatch):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/system.py,tasks/cron.py")
    assert run_deploy(monkeypatch, {}) == ["tasks/system.py"]
    assert run_deploy(monkeypatch, {}, cron_jobs=[{"name": "daily"}]) == [
        "tasks/system.py", "tasks/cron.py",
    ]


def test_selected_docker_service_schedules_prerequisites_without_cleanup(monkeypatch):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/docker/miniflux.py")
    assert run_deploy(monkeypatch, {}, docker={"miniflux": {}, "forgejo": {}}) == [
        "tasks/docker.py", "tasks/docker_sablier.py", "tasks/docker_container.py",
    ]


def test_docker_dispatcher_restricts_partial_selection(monkeypatch):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/docker/miniflux.py")
    included = []
    pyinfra = types.ModuleType("pyinfra")
    pyinfra.host = types.SimpleNamespace(data=Data(docker={"miniflux": {}, "forgejo": {}}))
    pyinfra.local = types.SimpleNamespace(include=included.append)
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    load_module("tasks/docker_container.py", "selected_docker_dispatcher")
    assert included == ["tasks/docker/miniflux.py"]


def test_explicit_cleanup_and_cosmic_selection(monkeypatch):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/docker_cleanup.py")
    assert run_deploy(monkeypatch, {}) == ["tasks/docker_cleanup.py"]
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/workstation/cosmic/panel.py")
    assert run_deploy(monkeypatch, {"cosmic": {"enabled": True}}) == [
        "tasks/workstation/cosmic/deploy.py",
    ]
    assert not run_deploy(monkeypatch, {"cosmic": {"enabled": False}})


def test_legacy_workstation_wrapper_is_rejected(monkeypatch):
    with pytest.raises(ValueError, match="Migrate the workstation dictionary"):
        run_deploy(monkeypatch, {"workstation": {"backup": {"enabled": True}}})
