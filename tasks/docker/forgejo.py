# pylint: disable=E0401
"""
Deploy and manage a Forgejo Git service using Docker Compose.

Configuration:
    docker.forgejo (dict):
        image (str): Container image. Defaults to the newest stable
            Forgejo release, or the deployed one without Codeberg access.
        port (int): Local HTTP host port. Defaults to 8027.
        ssh_port (int): Local Git SSH port. Defaults to 2222.
        domain (str): Public hostname used by Forgejo. Defaults to
            forgejo.21x9.org.

Persistent data:
    ~/.docker/forgejo/data/

The shared Docker deployment helper manages the Compose file and
user-level systemd service. Unchanged configuration does not trigger
image pulls or service restarts.
"""

import shlex

from pyinfra import host
from pyinfra.facts.server import Command

from common import command_output_text, deployment_uid, host_homedir
from helpers.docker_service_config import forgejo_options
from helpers.forgejo_release import newest_forgejo_image
from tasks.docker import deploy_docker_service, ensure_numeric_directory

homedir = host_homedir(host)

forgejo = host.data.get("docker", {}).get("forgejo", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

port = forgejo.get("port", 8027)
if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
    raise ValueError("docker.forgejo.port must be an integer between 1 and 65535")

# A configured image is used as is, without asking Codeberg for releases.
image = forgejo.get("image") or newest_forgejo_image(
    host, f"{homedir}/.docker/forgejo/docker-compose.yml",
)

# Keep persistent data owned by the configured host user, and let the container
# use the same IDs. Forgejo does not run as root, so root gets the image default.
uid = deployment_uid(host, username)
gid = command_output_text(host.get_fact(Command, f"id -g {shlex.quote(username)}", _sudo=False)).strip()
if uid == "0":
    uid = gid = "1000"
if not uid.isdigit() or not gid.isdigit():
    raise ValueError(f"Cannot determine the user and group ID of {username}")
ensure_numeric_directory(f"{homedir}/.docker/forgejo/data", uid, gid, "750")

deploy_docker_service(
    service="forgejo",
    description="Forgejo Git Service",
    homedir=homedir,
    compose_services=["forgejo"],
    username=username,
    usergroup=usergroup,
    **forgejo_options(forgejo, default_image=image, uid=uid, gid=gid),
)
