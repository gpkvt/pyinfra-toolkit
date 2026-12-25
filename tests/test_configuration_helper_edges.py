"""Behavioral coverage for endpoint validation and static task discovery."""

import ast
from copy import deepcopy

import pytest

from helpers.docker_config import endpoint_hostname, resolve_docker_config
from helpers.homepage_config import homepage_api_exclusions
from helpers.task_selection import selectable_tasks, _unconditional_includes


@pytest.mark.parametrize("value", [None, " ", "ftp://example.test", "https://example.test?x=1",
                                   "https://example.test#fragment", "https://", "bad_name.test", "a..b", "a.-b"])
def test_endpoint_rejects_invalid_hostnames(value):
    with pytest.raises(ValueError):
        endpoint_hostname(value)


@pytest.mark.parametrize("config, message", [
    ({"hostnames": []}, "hostnames must be a mapping"),
    ({"hostnames": {"127.0.0.1": "localhost"}}, "Invalid hostnames"),
    ({"hostnames": {"127.0.0.1": [""]}}, "Invalid hostnames"),
    ({"caddy_config": []}, "caddy_config must be a mapping"),
    ({"docker_caddy_defaults": []}, "docker_caddy_defaults must be a mapping"),
    ({"hostnames": {"127.0.0.1": ["APP.EXAMPLE.TEST."]}}, "also configured in hostnames"),
    ({"caddy_config": {"app.example.test:443": {}}}, "also configured in caddy_config"),
])
def test_invalid_or_conflicting_routes_do_not_mutate_input(config, message):
    data = {**config, "docker": {"miniflux": {"domain": "app.example.test"}}}
    original = deepcopy(data)
    with pytest.raises(ValueError, match=message):
        resolve_docker_config(data)
    assert data == original


@pytest.mark.parametrize("setting, value, message", [
    ("hostname", "yes", "Invalid hostname/dehydrated switch"),
    ("dehydrated", 1, "Invalid hostname/dehydrated switch"),
    ("caddy", "yes", "Invalid Caddy override"),
    ("port", True, "Invalid HTTP port"),
    ("port", "8080", "Invalid HTTP port"),
    ("port", 0, "Invalid HTTP port"),
    ("port", 65536, "Invalid HTTP port"),
])
def test_invalid_endpoint_switches_and_ports(setting, value, message):
    data = {"docker": {"miniflux": {"domain": "app.example.test", setting: value}}}
    with pytest.raises(ValueError, match=message):
        resolve_docker_config(data)


def test_manual_hostname_and_replaced_proxy_remain_independent():
    data = {
        "hostnames": {"127.0.0.1": ["app.example.test"]},
        "docker_caddy_defaults": {"encode": "gzip"},
        "caddy_config": {":443": {"respond": "test"}, "manual.example.test": {"respond": "manual"}},
        "docker": {"miniflux": {"domain": "app.example.test", "hostname": False, "dehydrated": False,
                               "caddy_replace": True, "caddy": {"respond": "app"}},
                   "unknown-service": {"domain": "ignored.example.test"}, "grav": {}},
    }
    original = deepcopy(data)
    manual, generated, sites, certs, owners = resolve_docker_config(data)
    assert manual == original["hostnames"]
    assert not generated
    assert sites == {**original["caddy_config"], "app.example.test": {"respond": "app"}}
    assert owners == {"app.example.test": "miniflux"}
    assert certs == {"127.0.0.1": ["app.example.test", "manual.example.test"]}
    sites["app.example.test"]["respond"] = "changed"
    assert data == original


def test_homepage_widgets_ignore_non_urls_and_deduplicate_api_paths():
    services = [{"group": [
        {"widget": {"url": None}}, {"widget": {"url": "/relative"}}, {"widget": "bad"},
        {"widget": {"type": "customapi", "url": "https://APP.example.test"}},
        {"widget": {"type": "customapi", "url": "https://app.example.test/status"}},
        {"widget": {"type": "customapi", "url": "https://app.example.test/status"}},
        {"widget": {"type": "other", "url": "https://other.example.test/not-an-api"}},
    ]}]
    assert homepage_api_exclusions(services) == {
        "app.example.test": ["/api/*", "/status", "/v1/*"],
        "other.example.test": ["/api/*", "/v1/*"],
    }


def test_static_selection_ignores_dynamic_and_non_task_includes(tmp_path):
    source = '''\nraise RuntimeError("never execute")\nlocal.include("tasks/core.py")\ninclude_selected("tasks/other.py")\nlocal.include("outside.py")\nlocal.include("tasks/not-python.txt")\nlocal.include()\nlocal.include(12)\nlocal.include(dynamic_path)\nprint("tasks/ignored.py")\n"not a call"\nif enabled:\n    local.include("tasks/conditional.py")\nfor value in dynamic_iterable:\n    pass\nfor pair in (("feature", "valid.py"), ("one",), "invalid", (dynamic, "bad.py"), (1, "bad.py"), ("x", 1)):\n    pass\n'''
    (tmp_path / "deploy.py").write_text(source, encoding="utf-8")
    for path in ("tasks/docker_container.py", "tasks/workstation/cosmic/deploy.py",
                 "tasks/server/firewall.py", "tasks/server/vpn.py"):
        dispatcher = tmp_path / path
        dispatcher.parent.mkdir(parents=True, exist_ok=True)
        dispatcher.write_text('local.include("tasks/child.py")\n', encoding="utf-8")
    assert selectable_tasks(tmp_path) == {"tasks/core.py", "tasks/other.py", "tasks/conditional.py",
                                         "tasks/workstation/valid.py", "tasks/child.py"}
    assert _unconditional_includes(ast.parse(source)) == {
        "tasks/core.py", "tasks/other.py", "outside.py", "tasks/not-python.txt",
    }


def test_fints_override_and_certificate_opt_out_are_independent():
    data = {
        "docker_caddy_defaults": {"encode": "gzip"},
        "docker": {"firefly-iii": {"domain": "finance.example.test", "fints_domain": "bank.example.test",
                                  "fints_caddy": {"encode": "zstd"}, "fints_port": 9000},
                   "grav": {"domain": "manual.example.test", "caddy": False, "dehydrated": False}},
        "caddy_config": {"manual.example.test": {"respond": "manual"}},
    }
    _, generated, sites, certs, owners = resolve_docker_config(data)
    assert generated == {"127.0.0.1": ["finance.example.test", "bank.example.test", "manual.example.test"]}
    assert sites["finance.example.test"] == {"encode": "gzip", "reverse_proxy": "127.0.0.1:8023"}
    assert sites["bank.example.test"] == {"encode": "zstd", "reverse_proxy": "127.0.0.1:9000"}
    assert sites["manual.example.test"] == {"respond": "manual"}
    assert certs == {"127.0.0.1": ["localhost", "finance.example.test", "bank.example.test"]}
    assert owners == {"finance.example.test": "firefly-iii", "bank.example.test": "firefly-iii"}


def test_duplicate_fints_endpoint_is_rejected():
    with pytest.raises(ValueError, match="Duplicate Docker domain"):
        resolve_docker_config({"docker": {"firefly-iii": {
            "domain": "finance.example.test", "fints_domain": "finance.example.test",
        }}})
