"""Deploy Prometheus metrics collection with persistent host storage."""

from pyinfra import host
from pyinfra.operations import files
from helpers.docker_service_config import prometheus_options
from tasks.docker import deploy_docker_service

prometheus = host.data.get("docker", {}).get("prometheus", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

files.directory(
    name="Create Prometheus configuration directory",
    path=f"{homedir}/.docker/prometheus/config/",  # pylint: disable=undefined-variable
    user=username,
    group=usergroup,
    mode="750",
)

files.put(
    name="Deploy Prometheus scrape configuration",
    src="files/docker/prometheus/prometheus.yml",
    dest=f"{homedir}/.docker/prometheus/config/prometheus.yml",  # pylint: disable=undefined-variable
    user=username,
    group=usergroup,
    mode="640",
)

deploy_docker_service(
    service="prometheus",
    description="Prometheus Metrics Server",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["prometheus"],
    username=username,
    usergroup=usergroup,
    **prometheus_options(prometheus),
)
