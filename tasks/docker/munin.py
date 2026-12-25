"""Deploy Munin monitoring and graphing UI with persistent host storage."""

from pyinfra import host
from helpers.docker_service_config import munin_options
from tasks.docker import deploy_docker_service

munin = host.data.get("docker", {}).get("munin", {})

deploy_docker_service(
    service="munin",
    description="Munin Network and Host Monitoring",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["munin"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    **munin_options(munin),
)
