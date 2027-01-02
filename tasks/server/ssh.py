"""Install and enable the OpenSSH server after its policy drop-in is deployed.

On systems where systemd opens the SSH port (ssh.socket, such as Ubuntu 24.04),
a changed Port is applied here. This runs after the firewall task, so the new
port is already open.
"""

from pyinfra import host
from pyinfra.operations import server

from helpers.ssh_socket import socket_command, socket_needs_update

server.service(
    name="Enable OpenSSH server",
    service="ssh",
    running=True,
    enabled=True,
    _sudo=True,
)

server.shell(
    name="Apply the configured SSH port to ssh.socket",
    commands=[socket_command("apply")],
    _if=lambda: socket_needs_update(host),
    _sudo=True,
)
