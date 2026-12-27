"""Exercise Docker endpoint, Caddy ownership and Sablier policy edge cases."""

import pytest

from helpers.docker_config import endpoint_hostname, managed_service_names, resolve_docker_config, sablier_policy


@pytest.mark.parametrize("value,expected", [
    ("app.example.org", "app.example.org"),
    ("https://app.example.org:8443/path", "app.example.org"),
    ("http://LOCALHOST", "localhost"),
    ("localhost", "localhost"),
])
def test_endpoint_hostname_accepts_supported_host_and_http_url(value, expected):
    assert endpoint_hostname(value) == expected


@pytest.mark.parametrize("value", [
    "", " ", None, 12, "ftp://example.org", "https://user:pass@example.org",
    "example.org?x=1", "example.org#fragment", "-bad.example", "bad-.example",
    "example..org", "https://", "example.org:8080/path",
])
def test_endpoint_hostname_rejects_ambiguous_or_invalid_values(value):
    with pytest.raises(ValueError):
        endpoint_hostname(value)


def test_docker_config_returns_independent_copy_and_keeps_non_http_services():
    data = {"hostnames": {"127.0.0.1": ["localhost"]}, "caddy_config": {"static.example.org": {"root": "/srv"}},
            "docker": {"redis": {"domain": "redis.example.org"}, "homepage": {"domain": "home.example.org"}}}
    result = resolve_docker_config(data)
    assert result[0] == data["hostnames"]
    assert result[1] == {"127.0.0.1": ["home.example.org"]}
    assert result[2]["static.example.org"] == {"root": "/srv"}
    assert result[2]["home.example.org"]["reverse_proxy"] == "127.0.0.1:8020"
    assert result[4] == {"home.example.org": "homepage"}
    result[0]["127.0.0.1"].append("changed.example.org")
    assert data["hostnames"]["127.0.0.1"] == ["localhost"]


@pytest.mark.parametrize("data", [
    {"hostnames": []},
    {"hostnames": {"127.0.0.1": "localhost"}},
    {"hostnames": {"127.0.0.1": [None]}},
    {"caddy_config": []},
    {"docker_caddy_defaults": []},
    {"docker_hostname_ip": "not-an-ip"},
])
def test_docker_config_rejects_invalid_shared_settings(data):
    with pytest.raises((ValueError, TypeError)):
        resolve_docker_config(data)


def test_docker_config_validates_manual_domains_switches_and_caddy_overrides():
    with pytest.raises(ValueError, match="also configured in hostnames"):
        resolve_docker_config({"hostnames": {"127.0.0.1": ["home.example.org"]},
                               "docker": {"homepage": {"domain": "home.example.org"}}})
    with pytest.raises(ValueError, match="switch"):
        resolve_docker_config({"docker": {"homepage": {"domain": "home.example.org", "hostname": "yes"}}})
    with pytest.raises(ValueError, match="Caddy override"):
        resolve_docker_config({"docker": {"homepage": {"domain": "home.example.org", "caddy": "enabled"}}})


def test_docker_config_cert_exclusion_and_caddy_false_are_respected():
    result = resolve_docker_config({"docker": {
        "homepage": {"domain": "home.example.org", "dehydrated": False, "caddy": False},
        "linkwarden": {"domain": "links.example.org", "caddy": {"encode": "gzip"}},
    }})
    assert result[1] == {"127.0.0.1": ["home.example.org", "links.example.org"]}
    assert "home.example.org" not in result[2]
    assert "home.example.org" in result[3]["127.0.0.1"]
    assert "links.example.org" in result[2]
    assert result[2]["links.example.org"]["encode"] == "gzip"
    assert result[2]["links.example.org"]["reverse_proxy"] == "127.0.0.1:8021"


def test_docker_config_caddy_replace_and_conflicting_sites():
    replaced = resolve_docker_config({"docker_caddy_defaults": {"encode": "gzip"},
                                      "docker": {"homepage": {"domain": "home.example.org",
                                                             "caddy": {"root": "/srv"},
                                                             "caddy_replace": True}}})
    assert replaced[2]["home.example.org"] == {"root": "/srv"}
    with pytest.raises(ValueError, match="also configured in caddy_config"):
        resolve_docker_config({"caddy_config": {"home.example.org": {}},
                               "docker": {"homepage": {"domain": "home.example.org"}}})


def test_docker_config_detects_duplicate_domains_and_host_ports():
    with pytest.raises(ValueError, match="Duplicate Docker domain"):
        resolve_docker_config({"docker": {"homepage": {"domain": "same.example.org"},
                                         "linkwarden": {"domain": "same.example.org"}}})
    with pytest.raises(ValueError, match="shared"):
        resolve_docker_config({"docker": {"homepage": {"domain": "home.example.org", "port": 8019},
                                         "nocodb": {"domain": "db.example.org", "port": 8019}}})


def test_docker_config_firefly_additional_endpoint_and_hostname_override():
    result = resolve_docker_config({"docker": {"firefly-iii": {
        "domain": "finance.example.org", "fints_domain": "bank.example.org",
        "fints_port": 8090, "fints_hostname": False,
    }}})
    assert result[1] == {"127.0.0.1": ["finance.example.org", "bank.example.org"]}
    assert result[2]["bank.example.org"]["reverse_proxy"] == "127.0.0.1:8090"
    assert result[3]["127.0.0.1"] == ["localhost", "finance.example.org", "bank.example.org"]


def test_docker_config_manual_caddy_sites_are_added_to_certificate_hosts():
    result = resolve_docker_config({"caddy_config": {"static.example.org": {"root": "/srv"},
                                                     "localhost": {"respond": "ok"}}})
    assert "static.example.org" in result[3]["127.0.0.1"]
    assert "localhost" in result[3]["127.0.0.1"]


def test_managed_service_names_and_sablier_defaults_and_exclusions():
    names = managed_service_names()
    assert "homepage" in names and "homeassistant" in names
    assert "redis" not in names and "caddy" not in names
    assert sablier_policy("homepage", {}, {}) == (False, "homepage", True)
    assert sablier_policy("homepage", {"sablier": {"group": "web", "enabled": True,
                                                     "stop_dependencies": False}},
                          {"enabled": True}) == (True, "web", False)
    assert sablier_policy("mdmesh", {}, {"enabled": True})[0] is False
    assert sablier_policy("homeassistant", {}, {"enabled": True})[0] is False
    assert sablier_policy("homepage", {"sablier": {"enabled": False}}, {"enabled": True})[0] is False
