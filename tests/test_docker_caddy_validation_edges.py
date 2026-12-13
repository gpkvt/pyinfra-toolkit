"""Verify deployment validation, fallback state and safe user-systemd execution."""

import builtins
import json
import shlex
import sys

import pytest

from conftest import load_module


@pytest.mark.parametrize("task", ["caddy.py", "docker.py"])
def test_standalone_initialization_uses_configured_user(pyinfra_task_harness, monkeypatch, task):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    common = load_module("common.py", "standalone_service_common")
    initialized = []

    def initialize(host):
        initialized.append(host)
        monkeypatch.setattr(builtins, "homedir", host.data["homedir"], raising=False)

    monkeypatch.setattr(common, "initialize", initialize)
    monkeypatch.setitem(sys.modules, "common", common)
    monkeypatch.delattr(builtins, "homedir")
    harness.load(task, {"caddy_enabled": False, "docker_install": False,
                        "homedir": "/home/tester", "username": "tester"})
    assert initialized == [harness.host]
    assert not harness.fact_requests
    if task == "docker.py":
        assert any(kwargs.get("path") == "/home/tester/.docker/" for _, _, kwargs in harness.calls)
        assert not any(namespace == "apt" for namespace, _, _ in harness.calls)
    else:
        assert not harness.calls


def test_importing_docker_helpers_never_installs_or_queries_target(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = load_module("tasks/docker.py", "tasks.docker")
    assert callable(module.deploy_docker_service)
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize("options, config, message", [
    ({"private_env": []}, {}, "must be a dictionary"),
    ({"compose_services": ["app"]}, {"sablier": {"group": ""}}, "Invalid Sablier group"),
    ({}, {}, "Compose service names must be declared"),
    ({"compose_services": []}, {}, "Invalid Compose services configuration"),
    ({"compose_services": [""]}, {}, "Invalid Compose services configuration"),
    ({"compose_services": "app"}, {}, "Invalid Compose services configuration"),
], ids=["env-type", "group", "undeclared", "empty-list", "empty-name", "list-type"])
def test_docker_invalid_service_configuration_does_not_schedule_service_actions(pyinfra_task_harness, options, config, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("docker.py", {"docker_sablier": {"enabled": True}, "docker": {"custom": config}})
    with pytest.raises(ValueError, match=message):
        module.deploy_docker_service("custom", "Custom", "/home/tester", **options)
    assert not harness.fact_requests
    assert not any(namespace == "server" for namespace, _, _ in harness.calls)
    assert not any(kwargs.get("dest", "").endswith("/.env") for _, _, kwargs in harness.calls)


@pytest.mark.parametrize("task", ["docker.py", "caddy.py"])
@pytest.mark.parametrize("uid, current, message", [
    ("invalid", "0", "Unable to determine UID"),
    ("1000", "1001", "Cannot manage systemd user"),
], ids=["missing-user", "foreign-user"])
def test_service_deployment_refuses_unsafe_systemd_identity(pyinfra_task_harness, task, uid, current, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts.update({("Command", "id -u tester"): uid, ("Command", "id -u"): current,
                                   ("Command", "id -g tester"): "1000"})
    settings = {"username": "tester", "usergroup": "tester", "homedir": "/home/tester",
                "docker_sablier": {"enabled": False}, "caddy_enabled": False,
                "caddy_config": {}, "hostnames": {}, "dehydrated_zones": [],
                "caddy_versions": {"version": "2.11.2", "sablier_plugin": "v1.0.2", "dehydrated": "0.7.2"}}
    module = harness.load(task, settings)
    with pytest.raises(RuntimeError, match=message):
        if task == "docker.py":
            module.deploy_docker_service("custom", "Custom", "/home/tester", username="tester")
        else:
            module.configure_caddy()
    assert not any("systemctl --user" in str(kwargs.get("commands", [])) for _, _, kwargs in harness.calls)


@pytest.mark.parametrize("output", ["not JSON", "[]"])
def test_caddy_malformed_release_result_uses_deployed_stable_version(pyinfra_task_harness, monkeypatch, output):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("caddy.py", {"caddy_enabled": False, "homedir": "/home/tester"})
    requests = []

    def get_fact(fact, command, **kwargs):
        assert fact.__name__ == "Command" and kwargs == {"_sudo": False}
        requests.append(command)
        if command.startswith("python3 -c"):
            assert set(json.loads(shlex.split(command)[3])) == {"version"}
            return output
        assert command == "cat /home/tester/.docker/caddy/build/Dockerfile 2>/dev/null || true"
        return "FROM caddy:2.11.2-builder\n"

    monkeypatch.setattr(harness.host, "get_fact", get_fact)
    assert module.resolve_caddy_versions({"sablier_plugin": "v1.0.2", "dehydrated": "0.7.2"}) == {
        "version": "2.11.2", "sablier_plugin": "v1.0.2", "dehydrated": "0.7.2",
    }
    assert len(requests) == 2
    assert not harness.calls


@pytest.mark.parametrize("hostnames, zones, options, message", [
    ({}, "example.test", {}, "zones must be a list"),
    ({}, [123], {}, "entries must be strings"),
    ({}, ["*.example.test"], {}, "Wildcard domains are not allowed"),
    ({}, ["example.test"], {"blacklist": "example.test"}, "blacklist must be a list"),
    ({}, ["example.test"], {"blacklist": [None]}, "non-empty strings"),
    ([], ["example.test"], {}, "hostnames must be a mapping"),
    ({"invalid": ["example.test"]}, ["example.test"], {}, "Invalid IP address"),
    ({"192.0.2.1": "example.test"}, ["example.test"], {"blacklist": ["192.0.2.1"]}, "must be a list"),
    ({"192.0.2.1": "example.test"}, ["example.test"], {}, "must be a list"),
    ({"192.0.2.1": [""]}, ["example.test"], {}, "invalid hostname"),
    ({}, ["example.test"], {"wildcards": [["example.test"]]}, "must contain a wildcard"),
], ids=["zones-type", "zone-type", "zone-wildcard", "blacklist-type", "blacklist-entry", "hosts-type",
        "invalid-ip", "blocked-hosts-type", "hosts-entry-type", "empty-host", "no-wildcard"])
def test_caddy_invalid_certificate_configuration_fails_before_deployment(
    pyinfra_task_harness, hostnames, zones, options, message,
):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("caddy.py", {"caddy_enabled": False})
    with pytest.raises(ValueError, match=message):
        module.build_dehydrated_certificates(hostnames, zones, **options)
    assert not harness.calls
    assert not harness.fact_requests


def test_caddy_blacklisted_ip_blocks_valid_names_without_requiring_dns_aliases(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("caddy.py", {"caddy_enabled": False})
    certificates = module.build_dehydrated_certificates(
        {"192.0.2.1": [None, "localhost", "blocked.example.test"],
         "192.0.2.2": ["blocked.example.test", "allowed.example.test"]},
        ["example.test"], blacklist=["192.0.2.1"],
    )
    assert certificates == [["allowed.example.test"]]
    assert not harness.calls


def test_caddy_sablier_exempts_mdmesh_and_unconfigured_ports(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("caddy.py", {"caddy_enabled": False})
    original = {"mdm.example.test": {"reverse_proxy": "127.0.0.1:8030"},
                "external.example.test": {"reverse_proxy": "127.0.0.1:9000"}}
    assert module.build_sablier_caddy_config(
        original, {"mdmesh": {"port": 8030}, "no-port": {"port": None}}, {"enabled": True},
    ) == original


def test_caddy_requires_dns_credentials_before_release_or_uid_lookup(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="hetzner_api_token is required"):
        harness.load("caddy.py", {"caddy_enabled": True, "hostnames": {"192.0.2.1": ["example.test"]},
                                  "caddy_config": {"example.test": {"respond": "test"}},
                                  "dehydrated_zones": ["example.test"], "dehydrated_wildcards": []})
    assert not harness.calls
    assert not harness.fact_requests


def test_caddy_root_renewal_uses_owner_systemd_and_noop_guard(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts.update({("Command", "id -u tester"): "1000", ("Command", "id -u"): "0",
                                   ("Command", "id -g tester"): "1000"})
    harness.load("caddy.py", {"caddy_enabled": True, "username": "tester", "usergroup": "tester",
                             "homedir": "/home/tester", "hostnames": {}, "dehydrated_zones": [],
                             "dehydrated_wildcards": [], "caddy_config": {"example.test": {"respond": "test"}},
                             "caddy_versions": {"version": "2.11.2", "sablier_plugin": "v1.0.2", "dehydrated": "0.7.2"}})
    timer = next(kwargs for namespace, name, kwargs in harness.calls
                 if (namespace, name) == ("server", "shell") and kwargs["name"] == "Enable daily Caddy certificate renewal")
    assert shlex.split(timer["commands"][0])[:4] == ["runuser", "-u", "tester", "--"]
    check = timer["commands"][0].removesuffix(" daemon-reload") + " is-active caddy-renew.timer || true"
    harness.explicit_facts[("Command", check)] = "active"
    assert not timer["_if"]()
    harness.explicit_facts[("Command", check)] = "inactive"
    assert timer["_if"]()


def test_caddy_only_wraps_routes_owned_by_configured_service(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("caddy.py", {"caddy_enabled": False})
    original = {"owned.example.test": {"reverse_proxy": "127.0.0.1:8080"},
                "external.example.test": {"reverse_proxy": "127.0.0.1:8081"}}
    result = module.build_sablier_caddy_config(
        original, {"owned": {"port": 8080}, "unowned": {"port": 8081}},
        {"enabled": True}, owners={"owned.example.test": "owned"},
    )
    assert result["external.example.test"] == original["external.example.test"]
    assert result["owned.example.test"]["route"]["reverse_proxy"] == "127.0.0.1:8080"
    assert "route" not in original["owned.example.test"]
    assert not harness.calls and not harness.fact_requests
