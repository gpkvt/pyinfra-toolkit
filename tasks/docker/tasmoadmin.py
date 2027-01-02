# pylint: disable=E0401
"""
Deploy and manage TasmoAdmin using Docker Compose.

Configuration:
    docker.tasmoadmin (dict):
        image (str): Docker image. Defaults to the official GHCR image.
        port (int): Local HTTP port. Defaults to 8016.

Persistent data:
    ~/.docker/tasmoadmin/data/
"""

from pyinfra import host
from pyinfra.facts.files import Directory
from pyinfra.operations import files

from common import host_homedir
from helpers.docker_service_config import tasmoadmin_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

tasmoadmin = host.data.get("docker", {}).get("tasmoadmin", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

data_directory = f"{homedir}/.docker/tasmoadmin/data"

# The container takes ownership of its data, so set the owner only once.
files.directory(
    name="Create TasmoAdmin data directory",
    path=data_directory,
    user=username,
    group=usergroup,
    mode="750",
    _if=lambda: not host.get_fact(Directory, path=data_directory),
)

deploy_docker_service(
    service="tasmoadmin",
    description="TasmoAdmin Tasmota Management",
    homedir=homedir,
    compose_services=["tasmoadmin"],
    username=username,
    usergroup=usergroup,
    **tasmoadmin_options(tasmoadmin),
)
