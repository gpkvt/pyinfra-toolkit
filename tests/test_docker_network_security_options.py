"""Validate Docker network/security service configuration and credentials."""

import pytest

from helpers.docker_service_config import (
    dnscrypt_options, fail2ban_options, mosquitto_options, private_environment,
)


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
