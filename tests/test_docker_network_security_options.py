"""Validate Docker network/security service configuration and credentials."""

import pytest

from helpers.docker_service_config import (
    dnscrypt_options, dropbear_options, fail2ban_options, mosquitto_options, private_environment,
)


SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 tester@host"


def test_mosquitto_defaults_and_loopback_publish_overrides():
    assert mosquitto_options({}) == {
        "image": "eclipse-mosquitto:2", "port": 1883, "listen_address": "127.0.0.1",
    }
    assert mosquitto_options({"port": 11883, "listen_address": "[::1]"})["port"] == 11883
    assert mosquitto_options({"listen_address": "::1"})["listen_address"] == "[::1]"


@pytest.mark.parametrize("address", ["0.0.0.0", "192.0.2.1", "999.1.1.1", "not-an-ip", 123])
def test_mosquitto_refuses_non_loopback_or_invalid_publish_address(address):
    with pytest.raises(ValueError, match="loopback"):
        mosquitto_options({"listen_address": address})


def test_dnscrypt_defaults_and_port_override():
    assert dnscrypt_options({}) == {
        "image": "klutchell/dnscrypt-proxy:latest", "port": 5353,
        "listen_address": "127.0.0.1", "timezone": "UTC",
    }
    assert dnscrypt_options({"port": 15353, "timezone": "Europe/Amsterdam"})["port"] == 15353


def test_dropbear_requires_public_keys_and_defaults_to_loopback():
    assert dropbear_options({"authorized_keys": [SSH_KEY]}) == {
        "image": "tozd/dropbear:alpine-322", "port": 2222,
        "listen_address": "127.0.0.1", "authorized_keys": [SSH_KEY],
    }
    assert dropbear_options({"authorized_keys": [SSH_KEY], "port": 2223})["port"] == 2223


@pytest.mark.parametrize("keys", [[], "ssh-ed25519 abc", ["bad-key"], [SSH_KEY + "\ncommand=bad"]])
def test_dropbear_rejects_missing_or_malformed_authorized_keys(keys):
    with pytest.raises(ValueError, match="valid SSH public-key"):
        dropbear_options({"authorized_keys": keys})


def test_fail2ban_defaults_and_threshold_overrides():
    assert fail2ban_options({}) == {
        "image": "ghcr.io/crazy-max/fail2ban:latest",
        "ignoreip": "127.0.0.1/8 ::1", "sshd_enabled": False,
        "maxretry": 5, "findtime": "10m", "bantime": "1h",
    }
    assert fail2ban_options({"sshd_enabled": False, "maxretry": 8, "bantime": "2h"})["maxretry"] == 8


@pytest.mark.parametrize(("options", "message"), [
    ({"ignoreip": "127.0.0.1;rm"}, "IP addresses"),
    ({"ignoreip": "999.999.999.999"}, "invalid IP address"),
    ({"sshd_enabled": "yes"}, "must be boolean"),
    ({"maxretry": 0}, "1 to 100"),
    ({"findtime": "0m"}, "positive duration"),
    ({"bantime": "1 hour"}, "positive duration"),
    ({"image": "bad image"}, "image reference"),
])
def test_fail2ban_rejects_invalid_configuration(options, message):
    with pytest.raises(ValueError, match=message):
        fail2ban_options(options)


def test_mosquitto_private_environment_validates_and_selects_credentials():
    assert private_environment("mosquitto", {}, {
        "username": "mqtt_client", "password": "synthetic-mqtt-password-long",
    }) == {"MQTT_USERNAME": "mqtt_client", "MQTT_PASSWORD": "synthetic-mqtt-password-long"}
    with pytest.raises(ValueError, match="Missing or invalid Docker vault credential"):
        private_environment("mosquitto", {}, {"username": "client"})
    with pytest.raises(ValueError, match="20 characters"):
        private_environment("mosquitto", {}, {"username": "client", "password": "short"})
    with pytest.raises(ValueError, match="username"):
        private_environment("mosquitto", {}, {"username": "bad user", "password": "synthetic-mqtt-password-long"})
    with pytest.raises(ValueError, match="control characters"):
        private_environment("mosquitto", {}, {"username": "client", "password": "synthetic-mqtt-password-long\ninvalid"})
