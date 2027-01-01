"""Deploy Grafana dashboards and monitoring UI with persistent host storage."""

from pyinfra import host
from common import host_homedir
from helpers.docker_service_config import grafana_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

grafana = host.data.get("docker", {}).get("grafana", {})

deploy_docker_service(
    service="grafana",
    description="Grafana Monitoring Dashboard",
    homedir=homedir,
    compose_services=["grafana"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    **grafana_options(grafana),
)
