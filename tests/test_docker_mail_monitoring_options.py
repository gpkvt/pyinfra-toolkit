"""Regression tests for Icinga, Munin and Postfix Docker option helpers."""

import pytest

from helpers.docker_service_config import icinga_options, munin_options, postfix_options, private_environment


def test_icinga_defaults_and_image_port_overrides():
    assert icinga_options({}) == {
        "icinga_image": "icinga/icinga2:latest",
        "web_image": "icinga/icingaweb2:latest",
        "database_image": "mariadb:lts",
        "api_port": 5665,
        "web_port": 8032,
    }
    assert icinga_options({"web_port": 18032, "database_image": "mariadb:10.11"})["web_port"] == 18032


def test_munin_image_and_port_defaults():
    assert munin_options({}) == {"image": "dockurr/munin:latest", "port": 8033, "nodes": "", "timezone": "UTC"}
    assert munin_options({"image": "munin:stable", "port": 18033, "nodes": "host:10.0.0.2",
                          "timezone": "Europe/Amsterdam"}) == {
        "image": "munin:stable", "port": 18033, "nodes": "host:10.0.0.2", "timezone": "Europe/Amsterdam"
    }


def test_postfix_relay_defaults_and_overrides():
    defaults = postfix_options({})
    assert defaults["image"] == "ghcr.io/bokysan/postfix:latest"
    assert defaults["port"] == 1587
    assert defaults["relayhost"] == ""
    assert defaults["mynetworks"] == "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
    configured = postfix_options({"relayhost": "smtp.example.net:587", "hostname": "mx.example.net",
                                  "allowed_sender_domains": "example.net", "port": 11587})
    assert configured["relayhost"] == "smtp.example.net:587"
    assert configured["hostname"] == "mx.example.net"
    assert configured["port"] == 11587
    assert postfix_options({"allowed_sender_domains": "example.net example.org"})["allowed_sender_domains"] == "example.net example.org"


@pytest.mark.parametrize("relayhost", ["bad host", "smtp.example;evil", "smtp.example\\nother", "smtp.example\\x00"])
def test_postfix_rejects_malformed_relayhost(relayhost):
    with pytest.raises(ValueError, match="relayhost"):
        postfix_options({"relayhost": relayhost})


def test_postfix_auth_is_optional_but_requires_both_credentials():
    assert private_environment("postfix", {}, {}) == {}
    with pytest.raises(ValueError, match="Missing or invalid Docker vault credential"):
        private_environment("postfix", {}, {"relayhost_username": "synthetic-user"})


def test_grafana_icinga_passwords_and_optional_redis_auth():
    assert private_environment("redis", {"password_enabled": False}, {}) == {}
    with pytest.raises(ValueError, match="Grafana admin password"):
        private_environment("grafana", {}, {"admin_password": "short"})
    with pytest.raises(ValueError, match="Icinga passwords"):
        private_environment("icinga", {}, {
            "web_admin_password": "short",
            "database_password": "synthetic-db-password-123",
            "database_root_password": "synthetic-root-password-123",
        })


def test_icinga_and_postfix_private_environment_selection():
    assert private_environment("icinga", {}, {
        "web_admin_password": "synthetic-web-password-123",
        "database_password": "synthetic-db-password-123",
        "database_root_password": "synthetic-root-password-123",
    }) == {
        "ICINGAWEB_ADMIN_PASSWORD": "synthetic-web-password-123",
        "ICINGAWEB_DB_PASSWORD": "synthetic-db-password-123",
        "MARIADB_ROOT_PASSWORD": "synthetic-root-password-123",
    }
    assert private_environment("postfix", {}, {
        "relayhost_username": "synthetic-user",
        "relayhost_password": "synthetic-relay-password",
    }) == {
        "RELAYHOST_USERNAME": "synthetic-user",
        "RELAYHOST_PASSWORD": "synthetic-relay-password",
    }
    with pytest.raises(ValueError, match="Missing or invalid Docker vault credential"):
        private_environment("icinga", {}, {"web_admin_password": "synthetic-password"})

@pytest.mark.parametrize(("helper", "options", "message"), [
    (icinga_options, {"api_port": 70000}, "valid TCP port"),
    (munin_options, {"nodes": "bad node"}, "name:address"),
    (munin_options, {"timezone": "UTC;bad"}, "IANA timezone"),
    (postfix_options, {"hostname": "bad host"}, "DNS hostname"),
    (postfix_options, {"allowed_sender_domains": "example.com;bad"}, "DNS domains"),
    (postfix_options, {"mynetworks": "not-cidr"}, "invalid IP address"),
    (postfix_options, {"port": 0}, "valid TCP port"),
])
def test_new_service_helpers_reject_invalid_compose_values(helper, options, message):
    with pytest.raises(ValueError, match=message):
        helper(options)
