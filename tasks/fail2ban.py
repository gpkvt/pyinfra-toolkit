"""Install and configure Fail2ban as a native system daemon."""

from pyinfra import host
from pyinfra.operations import apt, files, server
from pyinfra.operations.util import any_changed

from helpers.fail2ban_config import options, sshd_ports

config = host.data.get("fail2ban", {})
if config.get("enabled", False):
    settings = options(config)
    apt.packages(name="Install native Fail2ban daemon", packages=["fail2ban"], _sudo=True)
    jail = files.template(
        name="Configure native Fail2ban SSH jail",
        src="templates/fail2ban/sshd.local.j2",
        dest="/etc/fail2ban/jail.d/pyinfra-toolkit.local",
        user="root",
        group="root",
        mode="0644",
        sshd_port=sshd_ports(host.data.get("server", {}), host.data.get("portable_preferences", {})),
        **settings,
        _sudo=True,
    )
    server.service(
        name="Enable and restart Fail2ban after jail configuration changes",
        service="fail2ban",
        running=True,
        enabled=True,
        restarted=True,
        _if=any_changed(jail),
        _sudo=True,
    )
    server.service(
        name="Ensure Fail2ban daemon is enabled and running",
        service="fail2ban",
        running=True,
        enabled=True,
        _sudo=True,
    )
