# pylint: disable=E0401
"""
Deploy and manage Wallabag using Docker Compose.

Configuration:
    docker.wallabag (dict):
        image (str): Wallabag image. Defaults to wallabag/wallabag:latest.
        port (int): Host loopback port. Defaults to 8017.
        domain (str): Public HTTPS URL. Defaults to https://wallabag.21x9.org.

Persistent data:
    Host bind mounts below ~/.docker/wallabag/ store the SQLite database, application
    data, and article images. Docker manages their ownership so the
    container's www-data process can write to them.

The shared Docker deployment helper manages the Compose file and
user-level systemd service. Unchanged configuration does not trigger
image pulls or service restarts.
"""

from pyinfra import host

from common import host_homedir
from helpers.docker_service_config import wallabag_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

wallabag = host.data.get("docker", {}).get("wallabag", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

deploy_docker_service(
    service="wallabag",
    description="Wallabag Read-it-later Service",
    homedir=homedir,
    compose_services=["wallabag"],
    username=username,
    usergroup=usergroup,
    **wallabag_options(wallabag),
)
