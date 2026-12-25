"""Install and enable the OpenSSH server after its policy drop-in is deployed."""

from pyinfra.operations import apt, server

apt.packages(name="Install OpenSSH server", packages=["openssh-server"])
server.service(
    name="Enable OpenSSH server",
    service="ssh",
    running=True,
    enabled=True,
    _sudo=True,
)
