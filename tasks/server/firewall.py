"""Apply the server firewall policy through the shared UFW task."""

import re

from pyinfra import host, local

config = host.data.get("server", {}).get("firewall", {})
rules = config.get("rules", {})
if not isinstance(rules, dict):
    raise ValueError("server.firewall.rules must be a dictionary")


def default_ssh_rule():
    """Open the configured SSH port, unless another rule already covers it."""
    ssh = host.data.get("server", {}).get("ssh", {})
    port = ssh.get("options", {}).get("Port", 22) if ssh.get("enabled", False) else 22
    custom = (rule.get("rule") if isinstance(rule, dict) else None for rule in rules.values())
    if port == 22 or any(re.search(rf"\b{port}\b", rule) for rule in custom if isinstance(rule, str)):
        return "Allow"
    return {"action": "Allow", "rule": f"{port}/tcp"}


# Preserve remote access by allowing SSH unless the operator explicitly
# supplies a different ssh rule. HTTP(S) are opened only for enabled Nginx.
managed = {"ssh": default_ssh_rule(), **rules}
for interface, settings in (
    host.data.get("wireguard_config", {}).items()
    if host.data.get("server", {}).get("vpn", {}).get("enabled", False)
    else ()
):
    if not isinstance(interface, str) or (interface in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", interface)):
        raise ValueError("Invalid WireGuard interface name in server configuration")
    interface_config = settings.get("interface", {}) if isinstance(settings, dict) else {}
    if not isinstance(interface_config, dict):
        raise ValueError(f"Invalid WireGuard interface settings for {interface}")
    listen_port = interface_config.get("ListenPort")
    if listen_port is not None:
        if not isinstance(listen_port, int) or isinstance(listen_port, bool) or not 1 <= listen_port <= 65535:
            raise ValueError(f"Invalid WireGuard ListenPort for {interface}")
        managed.setdefault(f"wireguard-{interface}", {
            "action": "Allow", "rule": f"{listen_port}/udp",
        })
if host.data.get("server", {}).get("nginx", {}).get("enabled", False):
    managed.setdefault("http", {"action": "Allow", "rule": "80/tcp"})
    managed.setdefault("https", {"action": "Allow", "rule": "443/tcp"})
if host.data.get("ufw"):
    raise ValueError("Use server.firewall.rules instead of defining ufw separately on server-role hosts")
host.data["ufw"] = managed
local.include("tasks/ufw.py")
