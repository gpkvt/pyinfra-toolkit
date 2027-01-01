"""Deploy Icinga 2 monitoring core and Icinga Web 2 UI with persistent host storage."""

from pyinfra import host
from common import host_homedir, host_secrets
from helpers.docker_service_config import icinga_options, private_environment
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

icinga = host.data.get("docker", {}).get("icinga", {})
icinga_secrets = host_secrets(host).get("docker", {}).get("icinga", {})
required = ("web_admin_password", "database_password", "database_root_password")
missing = [key for key in required if not icinga_secrets.get(key)]
if missing:
    raise ValueError("Icinga requires encrypted web_admin_password, database_password and database_root_password under docker.icinga: "
                     + ", ".join(missing))
if any(not isinstance(icinga_secrets[key], str) or len(icinga_secrets[key]) < 16 for key in required):
    raise ValueError("Icinga passwords must be at least 16 characters")

deploy_docker_service(
    service="icinga",
    description="Icinga 2 Monitoring and Icinga Web 2",
    homedir=homedir,
    compose_services=["icinga2", "db", "icingaweb"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("icinga", icinga, icinga_secrets),
    **icinga_options(icinga),
)
