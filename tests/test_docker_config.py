"""Regression tests for consolidated Docker endpoint configuration."""

import pytest

from helpers.docker_config import _HTTP_PORTS, endpoint_hostname, resolve_docker_config
from helpers.docker_service_config import minio_options


def test_endpoint_hostname_normalizes_urls():
    assert endpoint_hostname("https://Vault.example.com") == "vault.example.com"
    with pytest.raises(ValueError):
        endpoint_hostname("https://user@vault.example.com")


def test_resolve_docker_config_preserves_manual_entries_and_defaults():
    data = {
        "hostnames": {"192.0.2.1": ["router.example.com"]},
        "caddy_config": {"router.example.com": {"reverse_proxy": "192.0.2.1:80"}},
        "docker": {
            "firefly-iii": {"domain": "finance.example.com", "fints_domain": "bank.example.com"},
            "vaultwarden": {"domain": "https://vault.example.com", "hostname": False},
            "forgejo": {"domain": "git.example.com", "ssh_port": 2222, "caddy": False},
        },
    }
    manual, generated, sites, certs, owners = resolve_docker_config(data)
    assert manual == data["hostnames"]
    assert generated == {"127.0.0.1": ["finance.example.com", "bank.example.com", "git.example.com"]}
    assert sites["bank.example.com"]["reverse_proxy"] == "127.0.0.1:8024"
    assert sites["vault.example.com"]["reverse_proxy"] == "127.0.0.1:8018"
    assert "git.example.com" not in sites
    assert "vault.example.com" in certs["127.0.0.1"]
    assert "router.example.com" not in owners
    assert owners["bank.example.com"] == "firefly-iii"
    assert resolve_docker_config(data) == (manual, generated, sites, certs, owners)
    assert "bank.example.com" not in data["caddy_config"]


def test_resolve_docker_config_overrides_and_removal():
    data = {
        "docker_caddy_defaults": {"encode": "gzip"},
        "docker": {"miniflux": {
            "domain": "rss.example.com", "dehydrated": False,
            "caddy": {"encode": "zstd"},
        }},
    }
    _, generated, sites, certs, _ = resolve_docker_config(data)
    assert sites["rss.example.com"] == {"reverse_proxy": "127.0.0.1:8081", "encode": "zstd"}
    assert "rss.example.com" not in certs["127.0.0.1"]
    assert generated["127.0.0.1"] == ["rss.example.com"]
    data["docker"] = {}
    assert resolve_docker_config(data)[1:3] == ({}, {})


def test_resolve_docker_config_rejects_duplicate_domains():
    with pytest.raises(ValueError, match="Duplicate Docker domain"):
        resolve_docker_config({"docker": {
            "miniflux": {"domain": "rss.example.com"},
            "grav": {"domain": "rss.example.com"},
        }})


def test_generated_routes_use_service_identity(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    docker = {"miniflux": {"domain": "rss.example.com", "port": 8080}}
    _, _, sites, _, owners = resolve_docker_config({
        "docker": docker,
        "caddy_config": {"manual.example.com": {"reverse_proxy": "127.0.0.1:8080"}},
    })
    result = module.build_sablier_caddy_config(sites, docker, {"enabled": True}, owners=owners)
    assert "route" in result["rss.example.com"]
    assert "route" not in result["manual.example.com"]


def test_docker_hosts_share_manual_loopback_mapping(pyinfra_task_harness):
    pyinfra_task_harness.load("hosts.py", {
        "hostnames": {"127.0.0.1": ["localhost", "manual.example.com"]},
        "docker": {"miniflux": {"domain": "rss.example.com"}},
    })
    calls = [kwargs for _, name, kwargs in pyinfra_task_harness.calls if name == "etc_hosts"]
    assert len(calls) == 1
    assert calls[0]["hostnames"] == ["localhost", "manual.example.com", "rss.example.com"]


def test_all_default_docker_caddy_ports_are_unique():
    """Every managed HTTP endpoint has a distinct default host port."""
    docker = {
        service: {"domain": f"{service.replace('_', '-')}.example.org"}
        for service in _HTTP_PORTS
    }
    docker["firefly-iii"]["fints_domain"] = "bank.example.org"
    _, _, sites, _, _ = resolve_docker_config({"docker": docker})
    ports = [int(site["reverse_proxy"].rsplit(":", 1)[1]) for site in sites.values()]
    assert len(ports) == len(set(ports))


def test_minio_ports_do_not_conflict_with_default_caddy_endpoints():
    """MinIO's API and console remain distinct from all Caddy-managed host ports."""
    minio = minio_options({})
    caddy_ports = {default for _, default in _HTTP_PORTS.values()}
    caddy_ports.add(8024)  # Firefly III FinTS importer.
    assert minio["api_port"] not in caddy_ports
    assert minio["console_port"] not in caddy_ports
    assert minio["api_port"] != minio["console_port"]


def test_resolve_docker_config_rejects_shared_host_ports():
    """Two Caddy-managed services cannot target the same host listener."""
    with pytest.raises(
        ValueError, match="Docker HTTP port 8027 is shared by forgejo and miniflux"
    ):
        resolve_docker_config({"docker": {
            "forgejo": {"domain": "git.example.org"},
            "miniflux": {"domain": "rss.example.org", "port": 8027},
        }})


def test_manual_caddy_route_does_not_override_certificate_opt_out():
    _, _, _, certs, _ = resolve_docker_config({
        "docker": {"miniflux": {"domain": "rss.example.com", "caddy": False, "dehydrated": False}},
        "caddy_config": {"rss.example.com": {"reverse_proxy": "127.0.0.1:8080"}},
    })
    assert "rss.example.com" not in certs["127.0.0.1"]
