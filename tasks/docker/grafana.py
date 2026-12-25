"""Deploy Grafana dashboards and monitoring UI with persistent host storage."""

from pyinfra import host
from helpers.docker_service_config import grafana_options
from tasks.docker import deploy_docker_service

grafana = host.data.get("docker", {}).get("grafana", {})

deploy_docker_service(
    service="grafana",
    description="Grafana Monitoring Dashboard",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["grafana"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    **grafana_options(grafana),
)
