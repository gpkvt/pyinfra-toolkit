# pylint: disable=W0613
"""Tests for conditional workstation task orchestration in deploy.py."""

from pathlib import Path
import sys
import types

import pytest
from pyinfra.api.exceptions import PyinfraError
from pyinfra.facts.server import Which

from conftest import Data, HostData, load_module


def run_deploy(monkeypatch, features, **options):
    cron_jobs = options.get("cron_jobs")
    docker = options.get("docker")
    inventory = options.get("inventory")
    events = options.get("events")
    included = []
    data = HostData(
        ssh_config=False,
        cron_jobs=cron_jobs or [],
        docker=docker or {},
        docker_sablier={"enabled": True},
        **features,
    )
    def get_fact(fact, **kwargs):
        assert fact is Which and kwargs == {"command": "flatpak", "_sudo": False}
        if events is not None:
            events.append("detect flatpak")
        return options.get("target_flatpak")

    host = types.SimpleNamespace(data=data, name="@local", groups=["@local", "workstation"], get_fact=get_fact)
    if inventory is None:
        inventory = types.SimpleNamespace(
            get_active_hosts=lambda: [host],
            get_data=lambda: {},
            get_group_data=lambda _group: {},
            get_host_data=lambda _name: dict(data),
        )
    host.inventory = inventory

    def include(path):
        included.append(path)
        if events is not None:
            events.append(path)

    local = types.SimpleNamespace(include=include)

    pyinfra = types.ModuleType("pyinfra")
    pyinfra.host = host
    pyinfra.local = local
    pyinfra.logger = types.SimpleNamespace(warning=options.get("warn", lambda *_args: None))

    common = types.ModuleType("common")

    def initialize(_host):
        if events is not None:
            events.append("initialize")

    common.initialize = initialize
    common.VaultError = type("VaultError", (RuntimeError,), {})
    common.host_secrets = lambda _host: {}
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "common", common)
    # The machine running pyinfra must not decide what its targets support.
    controller_flatpak = options.get("controller_flatpak")
    monkeypatch.setattr("shutil.which", lambda _command: controller_flatpak)

    load_module("deploy.py", "tested_deploy")
    return included


@pytest.mark.parametrize("selection", [None, "tasks/system.py"])
def test_deploy_prints_preflight_guide_before_initialization(monkeypatch, capsys, selection):
    """Show the guide on full, partial and rejected deployments."""
    if selection is None:
        monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    else:
        monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    run_deploy(monkeypatch, {})
    output = capsys.readouterr().out
    assert output.count("pyinfra-toolkit | Usage and configuration preflight") == 1
    assert "python3 scripts/sync-all.py" in output
    assert "--dry --diff" in output
    with pytest.raises(PyinfraError):
        run_deploy(monkeypatch, {"dehydrated_domains": []})
    assert capsys.readouterr().out.count("pyinfra-toolkit | Usage and configuration preflight") == 1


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


@pytest.mark.parametrize("controller", [None, "/usr/bin/flatpak"])
@pytest.mark.parametrize("target", [None, "/usr/bin/flatpak"])
def test_flatpak_task_depends_on_the_target_only(monkeypatch, controller, target):
    monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    warnings = []
    included = run_deploy(
        monkeypatch, {"flatpak_packages": ["org.example.App"]}, controller_flatpak=controller,
        target_flatpak=target, warn=lambda *args: warnings.append(args),
    )
    assert ("tasks/flatpak.py" in included) is bool(target)
    assert bool(warnings) is not bool(target)


def test_missing_flatpak_is_silent_without_configured_packages(monkeypatch):
    monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    warnings = []
    assert "tasks/flatpak.py" not in run_deploy(monkeypatch, {}, warn=lambda *args: warnings.append(args))
    assert not warnings


@pytest.mark.parametrize(("selection", "detected"), [("tasks/git.py", False), ("tasks/flatpak.py", True)])
def test_partial_deployment_detects_flatpak_only_when_selected(monkeypatch, selection, detected):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    events = []
    included = run_deploy(monkeypatch, {}, target_flatpak="/usr/bin/flatpak", events=events)
    assert ("detect flatpak" in events) is detected
    assert included == [selection]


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



def test_deploy_includes_zfs_only_when_enabled_or_explicitly_selected(monkeypatch):
    disabled = run_deploy(monkeypatch, {"zfs": {"enabled": False}})
    assert "tasks/zfs.py" not in disabled

    enabled = run_deploy(monkeypatch, {"zfs": {"enabled": True}})
    assert "tasks/zfs.py" in enabled

    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/zfs.py")
    selected = run_deploy(monkeypatch, {"zfs": {"enabled": False}})
    assert selected == ["tasks/zfs.py"]


def test_deploy_always_includes_cron_task_to_remove_retired_jobs(monkeypatch):
    without_jobs = run_deploy(monkeypatch, {}, cron_jobs=[])
    assert "tasks/cron.py" in without_jobs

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
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/system.py,tasks/cron.py,tasks/github_repositories.py")
    assert run_deploy(monkeypatch, {}) == ["tasks/system.py", "tasks/cron.py"]
    assert run_deploy(monkeypatch, {"github_repositories": {"example/project": {}}}) == [
        "tasks/system.py", "tasks/cron.py", "tasks/github_repositories.py",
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
    with pytest.raises(PyinfraError, match="Migrate the workstation dictionary"):
        run_deploy(monkeypatch, {"workstation": {"backup": {"enabled": True}}})


@pytest.mark.parametrize("selection", [None, "tasks/system.py"])
def test_conflicting_active_host_aborts_before_initialization(monkeypatch, selection):
    """Even a conflict on another active target aborts before preparing operations."""
    if selection is None:
        monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    else:
        monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    events = []
    clean = types.SimpleNamespace(name="@local", groups=["@local"])
    conflicting = types.SimpleNamespace(name="other", groups=["workstation", "servers"])
    groups = {"@local": {}, "workstation": {"backup": {}}, "servers": {"backup": {}}}
    inventory = types.SimpleNamespace(
        get_active_hosts=lambda: [clean, conflicting],
        get_data=lambda: {},
        get_group_data=groups.__getitem__,
        get_host_data=lambda _name: {},
    )
    with pytest.raises(PyinfraError, match="Duplicate configuration keys detected") as error:
        run_deploy(monkeypatch, {}, inventory=inventory, events=events)
    assert "other" in str(error.value)
    assert "backup" in str(error.value)
    assert not events


@pytest.mark.parametrize("selection", [None, "tasks/system.py"])
def test_invalid_feature_aborts_before_initialization(monkeypatch, selection):
    if selection is None:
        monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    else:
        monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    events = []
    with pytest.raises(PyinfraError, match="cosmic: expected dictionary, got tuple"):
        run_deploy(monkeypatch, {"cosmic": ({"enabled": True},)}, events=events)
    assert not events


@pytest.mark.parametrize("selection", [None, "tasks/system.py"])
def test_obsolete_configuration_aborts_before_initialization(monkeypatch, selection):
    if selection is None:
        monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    else:
        monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    events = []
    with pytest.raises(PyinfraError, match="obsolete key dehydrated_domains"):
        run_deploy(monkeypatch, {"dehydrated_domains": []}, events=events)
    assert not events


@pytest.mark.parametrize("config, included", [
    ({}, False),
    ({"server": {"enabled": False}, "client": {"enabled": False}}, False),
    ({"server": {"enabled": True}}, True),
    ({"client": {"enabled": True}}, True),
    ({"server": {"enabled": True}, "client": {"enabled": True}}, True),
])
def test_mpd_roles_are_independently_selectable(monkeypatch, config, included):
    monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    assert ("tasks/mpd.py" in run_deploy(monkeypatch, {"mpd": config})) is included
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/mpd.py")
    assert run_deploy(monkeypatch, {"mpd": config}) == (["tasks/mpd.py"] if included else [])
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/system.py")
    assert run_deploy(monkeypatch, {"mpd": config}) == ["tasks/system.py"]


def test_invalid_mpd_role_aborts_before_initialization(monkeypatch):
    events = []
    with pytest.raises(PyinfraError, match=r"mpd\.client\.enabled: expected bool"):
        run_deploy(monkeypatch, {"mpd": {"client": {"enabled": "true"}}}, events=events)
    assert not events


def test_github_checkout_task_is_optional_and_selectable(monkeypatch):
    task = "tasks/github_repositories.py"
    assert task not in run_deploy(monkeypatch, {})
    config = {"github_repositories": {"example/project": {}}}
    assert task in run_deploy(monkeypatch, config)
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", task)
    assert run_deploy(monkeypatch, config) == [task]
    assert not run_deploy(monkeypatch, {})


def test_invalid_github_checkout_fails_before_initialization(monkeypatch):
    events = []
    with pytest.raises(PyinfraError, match="GitHub"):
        run_deploy(monkeypatch, {"github_repositories": {"example/project": {"path": "../outside"}}}, events=events)
    assert not events


def test_remote_only_checkout_refuses_direct_local_deployment(monkeypatch):
    original = Path.exists

    def exists(path):
        return path.name == ".pyinfra-remote-inventory" or original(path)

    monkeypatch.setattr(Path, "exists", exists)
    events = []
    with pytest.raises(PyinfraError, match="Remote-only inventory"):
        run_deploy(monkeypatch, {}, events=events)
    assert not events


def test_deploy_includes_only_enabled_server_role_features(monkeypatch):
    included = run_deploy(monkeypatch, {
        "server": {
            "enabled": True,
            "firewall": {"enabled": True},
            "vpn": {"enabled": False},
            "ssh": {"enabled": True},
            "nginx": {"enabled": True},
        },
    })
    assert "tasks/server/deploy.py" in included
    assert "tasks/server/firewall.py" in included
    assert "tasks/server/ssh.py" in included
    assert "tasks/server/nginx.py" in included
    assert "tasks/server/vpn.py" not in included
    assert included.index("tasks/server/deploy.py") < included.index("tasks/system.py")
    assert included.index("tasks/system.py") < included.index("tasks/server/ssh.py")


def test_server_role_is_not_selected_for_disabled_or_missing_configuration(monkeypatch):
    assert "tasks/server/deploy.py" not in run_deploy(monkeypatch, {})
    assert "tasks/server/deploy.py" not in run_deploy(monkeypatch, {"server": {"enabled": False}})
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/server/ssh.py")
    assert run_deploy(monkeypatch, {"server": {"enabled": True, "ssh": {"enabled": True}}}) == [
        "tasks/server/deploy.py", "tasks/system.py", "tasks/server/ssh.py",
    ]


def test_partial_server_task_selection_preserves_role_gates(monkeypatch):
    task = "tasks/server/nginx.py"
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", task)
    assert run_deploy(monkeypatch, {"server": {"enabled": True, "nginx": {"enabled": True}}}) == [task]
    assert not run_deploy(monkeypatch, {"server": {"enabled": False, "nginx": {"enabled": True}}})


def test_server_role_enables_wg_easy_through_normal_docker_dispatch(monkeypatch):
    included = run_deploy(monkeypatch, {
        "server": {"enabled": True, "wg_easy": {"enabled": True}},
    })
    assert "tasks/docker.py" in included
    assert "tasks/docker_sablier.py" in included
    assert "tasks/docker_container.py" in included


def test_server_wg_easy_is_opt_in_and_respects_server_master_gate(monkeypatch):
    disabled_feature = run_deploy(monkeypatch, {
        "server": {"enabled": True, "wg_easy": {"enabled": False}},
    })
    assert "tasks/docker_container.py" not in disabled_feature
    disabled_role = run_deploy(monkeypatch, {
        "server": {"enabled": False, "wg_easy": {"enabled": True}},
    })
    assert "tasks/docker_container.py" not in disabled_role


def test_partial_wg_easy_task_selection_remains_available(monkeypatch):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/docker/wg-easy.py")
    assert run_deploy(monkeypatch, {}, docker={"wg-easy": {}}) == [
        "tasks/docker.py", "tasks/docker_sablier.py", "tasks/docker_container.py",
    ]


def test_partial_ufw_selection_uses_server_firewall_policy(monkeypatch):
    monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", "tasks/ufw.py")
    assert run_deploy(monkeypatch, {
        "server": {"enabled": True, "firewall": {"enabled": True, "rules": {}}},
    }) == ["tasks/server/firewall.py"]


def test_server_role_samba_enables_existing_task(monkeypatch):
    """Server-role Samba reuses the standalone task and its normal gate."""
    disabled = run_deploy(monkeypatch, {"server": {"enabled": True, "samba": {"enabled": False}}})
    assert "tasks/samba.py" not in disabled

    enabled = run_deploy(monkeypatch, {
        "server": {"enabled": True, "samba": {"enabled": True}},
        "samba": {"allowed_networks": ["192.168.10.0/24"], "upload": {"path": "/srv/share-in"}},
    })
    assert "tasks/samba.py" in enabled
