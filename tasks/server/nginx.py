"""Install Nginx and reconcile explicitly configured virtual-host files."""

import re

from pyinfra import host
from pyinfra.operations import apt, files, server
from pyinfra.operations.util import any_changed

config = host.data.get("server", {}).get("nginx", {})
sites = config.get("sites", {})
if not isinstance(sites, dict):
    raise ValueError("server.nginx.sites must be a dictionary mapping site names to Nginx configuration text")
for name, content in sites.items():
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
        raise ValueError("Nginx site names must be safe filenames (letters, digits, dot, underscore or hyphen)")
    if not isinstance(content, str) or not content.strip() or any(ord(char) < 32 and char not in (chr(10), chr(9), chr(13)) for char in content):
        raise ValueError(f"Nginx site {name!r} must contain non-empty text without control characters")

apt.packages(name="Install Nginx", packages=["nginx"])
site_operations = []
for name, content in sorted(sites.items()):
    site_operations.append(files.template(
        name=f"Configure Nginx site {name}",
        src="templates/server/nginx-site.conf.j2",
        config={"content": content},
        dest=f"/etc/nginx/sites-available/pyinfra-toolkit-{name}",
        user="root",
        group="root",
        mode="644",
        _sudo=True,
    ))
    site_operations.append(files.link(
        name=f"Enable Nginx site {name}",
        path=f"/etc/nginx/sites-enabled/pyinfra-toolkit-{name}",
        target=f"/etc/nginx/sites-available/pyinfra-toolkit-{name}",
        _sudo=True,
    ))
server.shell(name="Validate Nginx configuration", commands=["nginx -t"], _sudo=True)
server.service(name="Enable Nginx", service="nginx", running=True, enabled=True, _sudo=True)
if site_operations:
    server.shell(
        name="Reload Nginx when managed sites change",
        commands=["systemctl reload nginx"],
        _if=any_changed(*site_operations),
        _sudo=True,
    )
