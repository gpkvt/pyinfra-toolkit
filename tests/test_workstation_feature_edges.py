"""Verify workstation feature gates, COSMIC validation and selected deployment."""

import sys

import pytest


@pytest.mark.parametrize("feature", ["desktop", "hardware", "maintenance", "peripherals", "power"])
def test_disabled_workstation_features_schedule_nothing(task_environment, feature):
    calls, load = task_environment
    load(feature, {"enabled": False})
    assert not any(calls.values())


@pytest.mark.parametrize("vendor", [None, ""])
def test_hardware_without_cpu_vendor_only_installs_firmware_tools(task_environment, vendor):
    calls, load = task_environment
    load("hardware", {"enabled": True, "cpu_vendor": vendor})
    assert [operation["packages"] for operation in calls["apt"]] == [["fwupd"]]
    assert not calls["files"]
    assert not calls["server"]


def test_desktop_explicit_empty_package_list_is_noop(task_environment):
    calls, load = task_environment
    load("desktop", {"enabled": True, "packages": []})
    assert not any(calls.values())


@pytest.mark.parametrize("missing", ["username", "homedir"])
def test_limusic_requires_identity_before_discovery(pyinfra_task_harness, missing):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    config = {"username": "tester", "homedir": "/home/tester", "limusic": {"enabled": True}}
    config[missing] = ""
    with pytest.raises(ValueError, match="username and homedir"):
        harness.load("workstation/limusic.py", config)
    assert not harness.calls
    assert not harness.fact_requests


@pytest.fixture(name="cosmic_harness")
def fixture_cosmic_harness(pyinfra_task_harness, monkeypatch):
    """Use a fresh COSMIC helper bound to the current mocked deployment host."""
    monkeypatch.delitem(sys.modules, "helpers.cosmic_config", raising=False)
    pyinfra_task_harness.enable_strict_facts()
    return pyinfra_task_harness


def deploy_component(harness, component, config, enabled=True):
    """Evaluate just the selected component with a disposable operation recorder."""
    harness.load(f"workstation/cosmic/{component}.py", {
        "homedir": "/home/tester", "username": "tester", "usergroup": "tester",
        "cosmic": {"enabled": enabled, component: config},
    })


@pytest.mark.parametrize("component", [
    "appearance", "dock", "input", "panel", "shortcuts", "window_management", "workspaces",
])
def test_disabled_cosmic_component_is_noop(cosmic_harness, component):
    deploy_component(cosmic_harness, component, {"enabled": False})
    assert not cosmic_harness.calls
    assert not cosmic_harness.fact_requests


@pytest.mark.parametrize("component", ["input", "shortcuts", "window_management", "workspaces"])
def test_enabled_cosmic_component_without_values_is_noop(cosmic_harness, component):
    deploy_component(cosmic_harness, component, {"enabled": True})
    assert not cosmic_harness.calls
    assert not cosmic_harness.fact_requests


@pytest.mark.parametrize("component, config, message", [
    ("appearance", {"mode": "invalid"}, "Invalid COSMIC appearance mode"),
    ("dock", {"position": "invalid"}, "Invalid dock position"),
    ("dock", {"size": "invalid"}, "Invalid dock size"),
    ("panel", {"position": "invalid"}, "Invalid panel position"),
    ("panel", {"size": "invalid"}, "Invalid panel size"),
    ("window_management", {"autotile": "true"}, "autotile must be a boolean"),
    ("window_management", {"autotile_behavior": "unknown"}, "Invalid COSMIC autotile behavior"),
    ("window_management", {"edge_snap_threshold": -1}, "non-negative integer"),
    ("window_management", {"edge_snap_threshold": "0"}, "non-negative integer"),
])
def test_invalid_cosmic_settings_fail_before_operations(cosmic_harness, component, config, message):
    with pytest.raises(ValueError, match=message):
        deploy_component(cosmic_harness, component, {"enabled": True, **config})
    assert not cosmic_harness.calls
    assert not cosmic_harness.fact_requests


def test_window_management_preserves_explicit_false_and_zero(cosmic_harness):
    deploy_component(cosmic_harness, "window_management", {
        "enabled": True, "autotile": False, "focus_follows_cursor": True,
        "cursor_follows_focus": False, "autotile_behavior": "PerWorkspace", "edge_snap_threshold": 0,
    })
    uploads = {
        operation["dest"].rsplit("/", 1)[-1]: operation["src"].getvalue()
        for namespace, name, operation in cosmic_harness.calls
        if (namespace, name) == ("files", "put")
    }
    assert uploads == {
        "autotile": "false\n", "focus_follows_cursor": "true\n", "cursor_follows_focus": "false\n",
        "autotile_behavior": "PerWorkspace\n", "edge_snap_threshold": "0\n",
    }
    assert not cosmic_harness.fact_requests


def test_input_only_deploys_supplied_device_configuration(cosmic_harness):
    deploy_component(cosmic_harness, "input", {"enabled": True, "default": "Some((speed: 1.0,))"})
    uploads = [operation for namespace, name, operation in cosmic_harness.calls
               if (namespace, name) == ("files", "put")]
    assert len(uploads) == 1
    assert uploads[0]["dest"].endswith("/com.system76.CosmicComp/v1/input_default")
    assert uploads[0]["src"].getvalue() == "Some((speed: 1.0,))\n"


@pytest.mark.parametrize("config, message", [
    ([], "config_files must be a mapping"),
    ({"custom": "files"}, "must be a mapping"),
    ({"custom": {"src": "files"}}, "requires src and dest"),
    ({"custom": {"dest": ".config/cosmic"}}, "requires src and dest"),
    ({"custom": {"src": "/etc", "dest": ".config/cosmic"}}, "source must be repository-relative"),
    ({"custom": {"src": "../files", "dest": ".config/cosmic"}}, "source must be repository-relative"),
    ({"custom": {"src": "files", "dest": "/etc"}}, "destination must be home-relative"),
    ({"custom": {"src": "files", "dest": "../outside"}}, "destination must be home-relative"),
])
def test_custom_cosmic_config_rejects_unsafe_paths(cosmic_harness, config, message):
    with pytest.raises(ValueError, match=message):
        deploy_component(cosmic_harness, "config_files", config)
    assert not cosmic_harness.calls
    assert not cosmic_harness.fact_requests


def test_custom_cosmic_files_are_not_synchronized_when_disabled(cosmic_harness):
    deploy_component(cosmic_harness, "config_files", {"custom": {"src": "files", "dest": ".config/cosmic"}}, enabled=False)
    assert not cosmic_harness.calls


COSMIC_PREFIX = "tasks/workstation/cosmic/"
COSMIC_COMPONENTS = {COSMIC_PREFIX + name + ".py" for name in (
    "appearance", "window_management", "input", "shortcuts", "panel", "dock", "workspaces", "config_files",
)}


@pytest.mark.parametrize("enabled, selection, expected", [
    (False, None, set()),
    (True, None, COSMIC_COMPONENTS),
    (True, "", set()),
    (True, COSMIC_PREFIX + "deploy.py", COSMIC_COMPONENTS),
    (True, COSMIC_PREFIX + "appearance.py", {COSMIC_PREFIX + "appearance.py"}),
    (False, COSMIC_PREFIX + "deploy.py", set()),
], ids=["disabled", "all", "empty", "dispatcher", "single", "disabled-dispatcher"])
def test_cosmic_dispatch_respects_feature_gate_and_selection(cosmic_harness, monkeypatch, enabled, selection, expected):
    if selection is None:
        monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    else:
        monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    cosmic_harness.load("workstation/cosmic/deploy.py", {"cosmic": {"enabled": enabled}})
    assert set(cosmic_harness.included) == expected
    assert not cosmic_harness.calls
    assert not cosmic_harness.fact_requests
