# pylint: disable=E0401
"""
Deploy and manage Vaultwarden using Docker Compose.

Configuration:
    docker.vaultwarden (dict):
        image (str): Container image. Defaults to vaultwarden/server:latest.
        port (int): Host loopback port. Defaults to 8018.
        domain (str): Public HTTPS URL.

Secrets:
    secrets.docker.vaultwarden.admin_token (str): Optional Argon2 PHC hash
        protecting the administrative interface. Generate it with the
        upstream container's /vaultwarden hash command.

Persistent data:
    A host bind mount at ~/.docker/vaultwarden/ stores the Vaultwarden data.

Security:
    Public signups and invitations are disabled by default. The HTTP
    interface is bound to loopback and should be exposed only through
    a trusted HTTPS reverse proxy.
"""

from pyinfra import host

from common import host_homedir, host_secrets
from helpers.docker_service_config import vaultwarden_options, private_environment
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

vaultwarden = host.data.get("docker", {}).get("vaultwarden", {})
vaultwarden_secrets = host_secrets(host).get("docker", {}).get("vaultwarden", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

deploy_docker_service(
    service="vaultwarden",
    description="Vaultwarden Password Manager",
    homedir=homedir,
    compose_services=["vaultwarden"],
    username=username,
    usergroup=usergroup,
    private_env=private_environment("vaultwarden", vaultwarden, vaultwarden_secrets),
    **vaultwarden_options(vaultwarden),
)
