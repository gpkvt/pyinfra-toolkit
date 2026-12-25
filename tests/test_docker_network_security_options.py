"""Validate Docker network/security service configuration and credentials."""

import pytest

from helpers.dropbear_config import options as dropbear_options

from helpers.docker_service_config import fail2ban_options, private_environment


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




SSH_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 "
    "test@host"
)


def test_native_dropbear_defaults_and_explicit_configuration():
    assert dropbear_options({"authorized_keys": [SSH_KEY]}) == {
        "port": 2222,
        "password_authentication": False,
        "authorized_keys": [SSH_KEY],
    }
    assert dropbear_options({
        "port": 2223,
        "password_authentication": True,
        "authorized_keys": [SSH_KEY],
    })["port"] == 2223


@pytest.mark.parametrize("config", [
    None,
    [],
    {"port": True, "authorized_keys": [SSH_KEY]},
    {"port": 0, "authorized_keys": [SSH_KEY]},
    {"port": 65536, "authorized_keys": [SSH_KEY]},
    {"password_authentication": "yes", "authorized_keys": [SSH_KEY]},
    {"authorized_keys": []},
    {"authorized_keys": "ssh-ed25519 AAAA"},
    {"authorized_keys": ["not-a-key"]},
    {"authorized_keys": [SSH_KEY + "\ncommand=malicious"]},
    {"authorized_keys": ["ssh-ed25519 short"]},
])
def test_native_dropbear_rejects_invalid_settings(config):
    with pytest.raises(ValueError):
        dropbear_options(config)
