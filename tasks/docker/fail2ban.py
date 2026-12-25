"""Deploy Fail2ban with host firewall access and read-only host logs."""

from pyinfra import host
from pyinfra.operations import files
from helpers.docker_service_config import fail2ban_options
from tasks.docker import deploy_docker_service

fail2ban = host.data.get("docker", {}).get("fail2ban", {})
fail2ban_config = fail2ban_options(fail2ban)
service_home = f"{homedir}/.docker/fail2ban"  # pylint: disable=undefined-variable

files.directory(
    name="Create persistent Fail2ban configuration and database directory",
    path=f"{service_home}/data/jail.d",
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="750",
)
files.template(
    name="Configure Fail2ban SSH jail with explicit retry and ban thresholds",
    src="templates/docker/fail2ban/sshd.local.j2",
    dest=f"{service_home}/data/jail.d/sshd.local",
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="640",
    config=fail2ban_config,
)

deploy_docker_service(
    service="fail2ban",
    description="Fail2ban Host Intrusion Prevention",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["fail2ban"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    **fail2ban_config,
)
