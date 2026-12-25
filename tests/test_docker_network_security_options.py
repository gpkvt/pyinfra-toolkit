"""Validate Docker network/security service configuration and credentials."""

import pytest

from helpers.docker_service_config import dnscrypt_options, mosquitto_options, private_environment


SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 tester@host"


def test_mosquitto_defaults_and_loopback_publish_overrides():
    assert mosquitto_options({}) == {
        "image": "eclipse-mosquitto:2", "port": 1883, "listen_address": "127.0.0.1",
    }
    assert mosquitto_options({"port": 11883, "listen_address": "::1"})["port"] == 11883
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
