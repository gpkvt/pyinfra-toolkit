"""Verify Docker selection and lifecycle scheduling using explicit mock state."""

import shlex
import sys
import types

import pytest


SERVICES = (
    "miniflux", "minio", "huginn", "timetagger", "grav", "forgejo", "adguard_home", "portainer", "tasmoadmin",
    "wallabag", "vaultwarden", "nocodb", "linkwarden", "homeassistant", "homepage", "appflowy",
    "paperless", "firefly-iii", "snipe-it", "wg-easy", "mdmesh", "grafana", "prometheus", "redis", "rabbitmq", "icinga", "munin", "postfix", "mosquitto", "dnscrypt_proxy", "dropbear", "fail2ban",
)


@pytest.mark.parametrize("selection", [None, "tasks/docker_container.py", "tasks/docker/grav.py", ""])
def test_dispatcher_only_includes_configured_and_selected_services(pyinfra_task_harness, monkeypatch, selection):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    if selection is None:
        monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    else:
        monkeypatch.setenv("PYINFRA_TOOLKIT_TASKS", selection)
    configured = {name: {} for name in SERVICES}
    configured["mdmesh"] = {"domain": "mdm.example.test"}
    configured["ci-smoke"] = {}
    harness.load("docker_container.py", {"docker": configured})
    expected = {f"tasks/docker/{name}.py" for name in SERVICES}
    if selection is None:
        expected.add("tests/fixtures/ci-smoke.py")
    elif selection != "tasks/docker_container.py":
        expected = {selection} if selection else set()
    assert set(harness.included) == expected
    assert not harness.calls
    assert not harness.fact_requests


def test_mdmesh_dispatcher_requires_domain(pyinfra_task_harness, monkeypatch):
    monkeypatch.delenv("PYINFRA_TOOLKIT_TASKS", raising=False)
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("docker_container.py", {"docker": {"mdmesh": {}}})
    assert not harness.included
    assert not harness.fact_requests


@pytest.mark.parametrize("data", [{"homedir": ""}, {"username": ""}])
def test_cleanup_requires_explicit_deployment_identity(pyinfra_task_harness, data):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("docker_cleanup.py", {"homedir": "/home/tester", "username": "tester", **data})
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize(("data", "message"), [
    ({"docker": []}, "must be a mapping"),
    ({"docker": {"bad/name": {}}}, "Invalid Docker service key"),
    ({"docker": {1: {}}}, "Invalid Docker service key"),
], ids=["mapping", "unsafe-name", "name-type"])
def test_cleanup_rejects_invalid_service_configuration(pyinfra_task_harness, data, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("docker_cleanup.py", {"homedir": "/home/tester", "username": "tester", **data})
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize(("user_uid", "current_uid", "message"), [
    ("invalid", "0", "Cannot determine UID"),
    ("1000", "1001", "Cannot manage systemd user"),
], ids=["unknown-user", "foreign-user"])
def test_cleanup_refuses_unsafe_execution_identity(pyinfra_task_harness, user_uid, current_uid, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts.update({("Command", "id -u tester"): user_uid, ("Command", "id -u"): current_uid})
    with pytest.raises(RuntimeError, match=message):
        harness.load("docker_cleanup.py", {"homedir": "/home/tester", "username": "tester"})
    assert not harness.calls


def test_cleanup_root_uses_configured_user_and_reports_only_stale_services(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts.update({("Command", "id -u tester"): "1000", ("Command", "id -u"): "0"})
    harness.load("docker_cleanup.py", {"homedir": "/home/tester", "username": "tester", "docker": {"grav": {}}})
    apply = next(entry[2] for entry in harness.calls if entry[:2] == ("server", "shell"))
    assert shlex.split(apply["commands"][0])[:4] == ["runuser", "-u", "tester", "--"]
    checker = shlex.join([*shlex.split(apply["commands"][0])[:-1], "check"])
    harness.explicit_facts[("Command", checker)] = []
    assert not apply["_if"]()
    harness.explicit_facts[("Command", checker)] = ["stale"]
    assert apply["_if"]()
    assert "--volumes" not in apply["commands"][0]


@pytest.mark.parametrize("saved", ["present", "absent"])
def test_battery_saver_restores_only_previously_stopped_containers(pyinfra_task_harness, saved):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("docker_power.py", {"docker_sablier": {"enabled": True}, "docker_power_save": ["example"]})
    restore = next(entry[2] for entry in harness.calls if entry[2]["name"].startswith("Restore containers"))
    command = "test -f /var/lib/docker-power-manager/running-containers && echo present || echo absent"
    harness.explicit_facts[("Command", command)] = saved
    assert restore["_if"]() == (saved == "present")
    monitor = next(entry[2] for entry in harness.calls if entry[:2] == ("systemd", "service"))
    assert monitor["enabled"] is False
    assert monitor["running"] is False


def test_homepage_renders_explicit_sections_and_restarts_glances_only_on_change(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    deployed = []
    docker = types.ModuleType("tasks.docker")
    docker.deploy_docker_service = lambda **kwargs: deployed.append(kwargs)
    monkeypatch.setitem(sys.modules, "tasks.docker", docker)
    # The mock captures the real operation result used by the task.
    monkeypatch.setattr(sys.modules["pyinfra.operations.systemd"], "daemon_reload",
                        lambda **kwargs: harness.calls.append(("systemd", "daemon_reload", kwargs)), raising=False)
    harness.load("docker/homepage.py", {
        "docker": {"homepage": {"services": [], "settings": {"title": "test"}, "glances": {"port": 61209}}},
        "username": "tester",
    })
    configs = {entry[2]["dest"].rsplit("/", 1)[-1]: entry[2]["config"] for entry in harness.calls
               if entry[:2] == ("files", "template") and "config" in entry[2]}
    assert configs == {"services.yaml": [], "settings.yaml": {"title": "test"}}
    unit = next(entry for entry in harness.operation_results if entry[2]["name"] == "Configure Glances web service")
    reload = next(entry[2] for entry in harness.calls if entry[:2] == ("systemd", "daemon_reload"))
    restart = next(entry[2] for entry in harness.calls if entry[2].get("restarted"))
    assert unit[2]["port"] == 61209
    assert not reload["_if"]() and not restart["_if"]()
    unit[3].changed = True
    assert reload["_if"]() and restart["_if"]()
    assert deployed[0]["service"] == "homepage"
    assert not harness.fact_requests
