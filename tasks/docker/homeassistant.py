"""Deploy Home Assistant Container with persistent configuration and host networking.

Enable with docker.homeassistant. Its optional image setting defaults to
ghcr.io/home-assistant/home-assistant:stable.
"""

from pyinfra import host
from pyinfra.operations import files

from common import host_homedir
from helpers.docker_service_config import homeassistant_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

homeassistant = host.data.get("docker", {}).get("homeassistant", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

files.directory(
    name="Create Home Assistant configuration directory",
    path=f"{homedir}/.docker/homeassistant/config",
    user=username,
    group=usergroup,
    mode="750",
)

deploy_docker_service(
    service="homeassistant",
    description="Home Assistant",
    homedir=homedir,
    compose_services=["homeassistant"],
    username=username,
    usergroup=usergroup,
    **homeassistant_options(homeassistant),
)
