"""Deploy Prometheus metrics collection with persistent host storage."""

from pyinfra import host
from pyinfra.operations import files
from common import host_homedir
from helpers.docker_service_config import prometheus_options
from tasks.docker import deploy_docker_service, ensure_numeric_directory

homedir = host_homedir(host)

prometheus = host.data.get("docker", {}).get("prometheus", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

files.directory(
    name="Create Prometheus configuration directory",
    path=f"{homedir}/.docker/prometheus/config/",
    user=username,
    group=usergroup,
    mode="755",
)

files.put(
    name="Deploy Prometheus scrape configuration",
    src="files/docker/prometheus/prometheus.yml",
    dest=f"{homedir}/.docker/prometheus/config/prometheus.yml",
    user=username,
    group=usergroup,
    mode="644",
)

# The image runs as nobody, so it needs a writable database directory and a
# readable configuration. The configuration contains no credentials.
ensure_numeric_directory(f"{homedir}/.docker/prometheus/data", 65534, 65534, "750")

deploy_docker_service(
    service="prometheus",
    description="Prometheus Metrics Server",
    homedir=homedir,
    compose_services=["prometheus"],
    username=username,
    usergroup=usergroup,
    **prometheus_options(prometheus),
)
