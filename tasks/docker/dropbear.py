"""Deploy a public-key-only Dropbear SSH endpoint on loopback."""

from pyinfra import host
from pyinfra.operations import files
from helpers.docker_service_config import dropbear_options
from tasks.docker import deploy_docker_service

dropbear = host.data.get("docker", {}).get("dropbear", {})
dropbear_config = dropbear_options(dropbear)
service_home = f"{homedir}/.docker/dropbear"  # pylint: disable=undefined-variable

files.directory(
    name="Create Dropbear persistent host-key and SSH configuration directory",
    path=service_home,
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="750",
)
files.template(
    name="Install explicitly configured Dropbear authorized public keys",
    src="templates/docker/dropbear/authorized_keys.j2",
    dest=f"{service_home}/authorized_keys",
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="600",
    config={"authorized_keys": "\\n".join(dropbear_config["authorized_keys"])},
)

deploy_docker_service(
    service="dropbear",
    description="Dropbear Lightweight SSH Server",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["dropbear"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    **dropbear_config,
)
