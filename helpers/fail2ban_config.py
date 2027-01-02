"""Validate Fail2ban system-service configuration and render jail defaults."""

import ipaddress
import re


def sshd_ports(server, portable):
    """Return the ports to block for banned addresses, including a configured sshd port.

    Port 22 ("ssh") stays included: sshd may still use it, for example until a
    changed port is applied later in the same deployment.
    """
    ssh = server.get("ssh", {})
    managed = server.get("enabled", False) and ssh.get("enabled", False)
    port = (ssh.get("options", {}) if managed else portable.get("sshd", {})).get("Port", 22)
    return "ssh" if port == 22 else f"ssh,{port}"


def options(config):
    """Validate opt-in SSH jail settings for the native host daemon."""
    if not isinstance(config, dict):
        raise ValueError("fail2ban configuration must be a mapping")
    ignoreip = config.get("ignoreip", "127.0.0.1/8 ::1")
    if not isinstance(ignoreip, str) or not ignoreip.strip():
        raise ValueError("fail2ban ignoreip must be a non-empty IP/CIDR list")
    for value in ignoreip.split():
        try:
            ipaddress.ip_network(value, strict=False)
        except ValueError as error:
            raise ValueError(f"Invalid Fail2ban ignoreip address: {value}") from error
    enabled = config.get("sshd_enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("fail2ban sshd_enabled must be boolean")
    maxretry = config.get("maxretry", 5)
    findtime = config.get("findtime", "10m")
    bantime = config.get("bantime", "1h")
    if isinstance(maxretry, bool) or not isinstance(maxretry, int) or not 1 <= maxretry <= 100:
        raise ValueError("fail2ban maxretry must be an integer from 1 to 100")
    for key, value in (("findtime", findtime), ("bantime", bantime)):
        if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]*(?:s|m|h|d|w)", value):
            raise ValueError(f"fail2ban {key} must use a positive duration such as 10m or 1h")
    return {"ignoreip": ignoreip, "sshd_enabled": enabled, "maxretry": maxretry,
            "findtime": findtime, "bantime": bantime}
