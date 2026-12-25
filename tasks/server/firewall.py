"""Apply the server firewall policy through the shared UFW task."""

from pyinfra import host, local

config = host.data.get("server", {}).get("firewall", {})
rules = config.get("rules", {})
if not isinstance(rules, dict):
    raise ValueError("server.firewall.rules must be a dictionary")

# Preserve remote access by allowing SSH unless the operator explicitly
# supplies a different ssh rule. HTTP(S) are opened only for enabled Nginx.
managed = {"ssh": "Allow", **rules}
if host.data.get("server", {}).get("nginx", {}).get("enabled", False):
    managed.setdefault("http", {"action": "Allow", "rule": "80/tcp"})
    managed.setdefault("https", {"action": "Allow", "rule": "443/tcp"})
if host.data.get("ufw"):
    raise ValueError("Use server.firewall.rules instead of defining ufw separately on server-role hosts")
host.data["ufw"] = managed
local.include("tasks/ufw.py")
