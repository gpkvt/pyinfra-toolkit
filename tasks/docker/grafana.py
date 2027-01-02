"""Deploy Grafana dashboards and monitoring UI with persistent host storage."""

from pyinfra import host
from common import host_homedir, host_secrets
from helpers.docker_service_config import grafana_options, private_environment
from tasks.docker import deploy_docker_service, ensure_numeric_directory

homedir = host_homedir(host)

grafana = host.data.get("docker", {}).get("grafana", {})
grafana_secrets = host_secrets(host).get("docker", {}).get("grafana", {})
private_env = private_environment("grafana", grafana, grafana_secrets)

# The image runs as UID 472 in the root group and cannot fix ownership itself.
ensure_numeric_directory(f"{homedir}/.docker/grafana/data", 472, 0, "750")

deploy_docker_service(
    service="grafana",
    description="Grafana Monitoring Dashboard",
    homedir=homedir,
    compose_services=["grafana"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_env,
    **grafana_options(grafana),
)
