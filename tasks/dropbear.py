"""Install and configure Dropbear as a native SSH system daemon."""

from pyinfra import host
from pyinfra.operations import apt, files, server
from pyinfra.operations.util import any_changed

from helpers.dropbear_config import options

config = host.data.get("dropbear", {})
if not isinstance(config, dict):
    raise ValueError("Dropbear configuration must be a mapping")
enabled = config.get("enabled", False)
if not isinstance(enabled, bool):
    raise ValueError("Dropbear enabled must be boolean")
if enabled:
    settings = options(config)
    apt.packages(name="Install native Dropbear SSH daemon", packages=["dropbear"], _sudo=True)
    files.directory(
        name="Create root SSH authorized-keys directory",
        path="/root/.ssh",
        user="root",
        group="root",
        mode="0700",
        _sudo=True,
    )
    keys = files.template(
        name="Install explicitly configured Dropbear root authorized public keys",
        src="templates/dropbear/authorized_keys.j2",
        dest="/root/.ssh/authorized_keys",
        user="root",
        group="root",
        mode="0600",
        config={"authorized_keys": "\n".join(settings["authorized_keys"])},
        _sudo=True,
    )
    daemon_config = files.template(
        name="Configure native Dropbear listener and password authentication",
        src="templates/dropbear/default.j2",
        dest="/etc/default/dropbear",
        user="root",
        group="root",
        mode="0644",
        port=settings["port"],
        extra_args="" if settings["password_authentication"] else "-s",
        _sudo=True,
    )
    server.service(
        name="Restart Dropbear when its managed configuration changes",
        service="dropbear",
        running=True,
        enabled=True,
        restarted=True,
        _if=any_changed(keys, daemon_config),
        _sudo=True,
    )
    server.service(
        name="Ensure Dropbear SSH daemon is enabled and running",
        service="dropbear",
        running=True,
        enabled=True,
        _sudo=True,
    )
