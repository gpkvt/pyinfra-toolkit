"""Regression tests for native Fail2ban service configuration validation."""

import pytest

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from conftest import ROOT
from helpers.fail2ban_config import options, sshd_ports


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


SSH = {"enabled": True, "ssh": {"enabled": True, "options": {"Port": 2222}}}


@pytest.mark.parametrize(("server", "portable", "expected"), [
    ({}, {}, "ssh"),
    (SSH, {}, "ssh,2222"),
    ({"enabled": True, "ssh": {"enabled": True}}, {}, "ssh"),
    ({**SSH, "enabled": False}, {}, "ssh"),
    ({"enabled": True, "ssh": {"enabled": False, "options": {"Port": 2222}}}, {}, "ssh"),
    ({}, {"sshd": {"Port": 2200}}, "ssh,2200"),
    ({}, {"sshd": {"Port": 22}}, "ssh"),
])
def test_bans_cover_the_configured_ssh_port(pyinfra_task_harness, server, portable, expected):
    assert sshd_ports(server, portable) == expected
    harness = pyinfra_task_harness
    harness.load("fail2ban.py", {
        "fail2ban": {"enabled": True}, "server": server, "portable_preferences": portable,
    })
    jail = next(call[2] for call in harness.calls if call[1] == "template")
    assert jail["sshd_port"] == expected


def render_jail(port):
    """Render the deployed jail like pyinfra, which does not trim blocks."""
    environment = Environment(loader=FileSystemLoader(ROOT), undefined=StrictUndefined,
                              keep_trailing_newline=True)
    return environment.get_template("templates/fail2ban/sshd.local.j2").render(**options({}), sshd_port=port)


def test_default_jail_is_unchanged_so_existing_hosts_are_not_restarted():
    assert render_jail("ssh").endswith("[sshd]\nenabled = true\nbackend = systemd\n")
    assert "[sshd]\nenabled = true\nport = ssh,2222\nbackend" in render_jail("ssh,2222")
