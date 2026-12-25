"""Regression tests for native Fail2ban service configuration validation."""

import pytest

from helpers.fail2ban_config import options


def test_fail2ban_defaults_are_validated_and_rendered():
    assert options({}) == {
        "ignoreip": "127.0.0.1/8 ::1",
        "sshd_enabled": True,
        "maxretry": 5,
        "findtime": "10m",
        "bantime": "1h",
    }


def test_fail2ban_custom_allowlist_and_jail_settings():
    assert options({
        "ignoreip": "127.0.0.1 192.0.2.7/32",
        "sshd_enabled": False,
        "maxretry": 3,
        "findtime": "5m",
        "bantime": "2d",
    })["ignoreip"] == "127.0.0.1 192.0.2.7/32"


@pytest.mark.parametrize("config", [
    {"ignoreip": ""},
    {"ignoreip": "not-an-address"},
    {"sshd_enabled": "yes"},
    {"maxretry": True},
    {"maxretry": 0},
    {"findtime": "0m"},
    {"findtime": "10 minutes"},
    {"bantime": "-1h"},
    [],
])
def test_fail2ban_rejects_invalid_settings(config):
    with pytest.raises(ValueError):
        options(config)
