"""Regression tests for native Dropbear SSH configuration validation."""

import pytest

from helpers.dropbear_config import options


SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 tester@host"


def test_dropbear_defaults_and_public_key_settings():
    assert options({"authorized_keys": [SSH_KEY]}) == {
        "port": 2222, "password_authentication": False, "authorized_keys": [SSH_KEY],
    }
    assert options({"port": 2223, "password_authentication": True, "authorized_keys": [SSH_KEY]}) == {
        "port": 2223, "password_authentication": True, "authorized_keys": [SSH_KEY],
    }


@pytest.mark.parametrize("config", [
    {},
    {"authorized_keys": []},
    {"authorized_keys": "ssh-ed25519 abc"},
    {"authorized_keys": ["bad-key"]},
    {"authorized_keys": [SSH_KEY + "\\ncommand=bad"]},
    {"authorized_keys": ["ssh-ed25519 AAAA tester@host"]},
    {"port": 0, "authorized_keys": [SSH_KEY]},
    {"port": 65536, "authorized_keys": [SSH_KEY]},
    {"port": True, "authorized_keys": [SSH_KEY]},
    {"password_authentication": "yes", "authorized_keys": [SSH_KEY]},
    [],
])
def test_dropbear_rejects_invalid_configuration(config):
    with pytest.raises(ValueError):
        options(config)
