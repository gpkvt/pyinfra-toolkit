"""Deploy Icinga 2 monitoring core and Icinga Web 2 UI with persistent host storage."""

import shlex

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import server
from common import command_output_text, host_homedir, host_secrets
from helpers.docker_service_config import icinga_options, private_environment
from tasks.docker import deploy_docker_service, ensure_numeric_directory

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

options = icinga_options(icinga)
core_data = f"{homedir}/.docker/icinga/icinga2"

# Both images run as unprivileged users and cannot fix ownership themselves.
ensure_numeric_directory(core_data, 5665, 5665, "750")
ensure_numeric_directory(f"{homedir}/.docker/icinga/icingaweb", 33, 33, "750")

# The image keeps its default configuration in /data, where the bind mount hides
# it, and Icinga 2 does not start without it. Existing files are never replaced.
core_config = shlex.quote(f"{core_data}/etc/icinga2/icinga2.conf")
server.shell(
    name="Copy the default Icinga 2 configuration from the image",
    commands=[
        f"docker run --rm --entrypoint sh -v {shlex.quote(core_data)}:/target "
        f"{shlex.quote(options['icinga_image'])} -c 'cp --archive --no-clobber /data/* /target/'"
    ],
    _sudo=False,
    _if=lambda: command_output_text(host.get_fact(
        Command, f"if [ -e {core_config} ]; then echo present; else echo missing; fi", _sudo=True,
    )).strip() == "missing",
)

deploy_docker_service(
    service="icinga",
    description="Icinga 2 Monitoring and Icinga Web 2",
    homedir=homedir,
    compose_services=["icinga2", "db", "icingaweb"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("icinga", icinga, icinga_secrets),
    **options,
)
