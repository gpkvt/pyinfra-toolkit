# pylint: disable=E0401
"""

Deploy and manage the Miniflux Docker service using pyinfra.


This module configures and deploys Miniflux using the shared
deploy_docker_service deployment defined in tasks/docker.py.

The Docker Compose configuration is generated from:
    templates/docker/miniflux/docker-compose.yml.j2

The systemd service unit is generated from:
    templates/docker/systemd.service.j2

Configuration:
    docker.miniflux (dict): Miniflux configuration retrieved from
        host.data.docker.miniflux.

        Supported options:
            postgres_version (int): PostgreSQL version used by Miniflux.
                Optional: an existing database keeps its major version and a
                new one uses the newest supported version.

            port (int): Host port exposed by Miniflux.
                Defaults to 8081.

    secrets.docker.miniflux (dict): Miniflux credentials retrieved from
        the deployment secrets configuration.

        Supported options:
            postgres_password (str): Required PostgreSQL database password.
            admin_username (str): Required Miniflux administrator username.
            admin_password (str): Required Miniflux administrator password.

    homedir (str): Home directory of the configured user.
        Defined globally in the main deployment configuration.

    username (str): User who owns deployed files and directories.
        Retrieved from host.data.username. Defaults to "root".

    usergroup (str): Group that owns deployed files and directories.
        Retrieved from host.data.usergroup. Defaults to "root".

Operations:
    Delegates deployment and service management to deploy_docker_service()
    with the following parameters:

        service:
            miniflux

        description:
            Miniflux Docker Service

        Private environment:
            POSTGRES_PASSWORD
            ADMIN_PASSWORD

        Non-secret template variables:
            postgres_version
            admin_username
            port
            homedir

File locations:
    Docker configuration directory:
        ~/.docker/miniflux/

    Docker Compose configuration:
        ~/.docker/miniflux/docker-compose.yml

    systemd service unit:
        ~/.config/systemd/user/miniflux.service

File permissions:
    - Docker configuration directory: 0750.
    - Docker Compose configuration: 0640.
    - Private environment file: 0600.
    - systemd service unit: 0644.

Service:
    miniflux.service

    Managed through the user's systemd instance:

        systemctl --user daemon-reload
        systemctl --user enable miniflux
        systemctl --user restart miniflux

Notes:
    - Docker Compose and systemd configurations are generated using
      shared Jinja2 templates and deployment logic.
    - Database and administrator passwords are written to a mode-0600
      project .env file and interpolated by Docker Compose. The administrator
      username remains a non-secret Compose setting.
    - File deployment and service management run without sudo.
    - The systemd daemon is reloaded and the service enabled when
      the systemd unit file changes.
    - The service is restarted when either the Docker Compose
      configuration or systemd unit file changes.
    - Docker image updates are not automatically pulled.
"""
import re

from pyinfra import host
from common import host_homedir, host_secrets
from helpers.docker_service_config import miniflux_options, private_environment
from helpers.postgres_major import deployed_postgres_major
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

miniflux = host.data.get("docker", {}).get("miniflux", {})
miniflux_secrets = (
    host_secrets(host).get("docker", {}).get("miniflux", {})
)
postgres_version = miniflux.get("postgres_version")
if postgres_version is not None and (
    isinstance(postgres_version, bool) or not isinstance(postgres_version, int) or postgres_version < 1
):
    raise ValueError("docker.miniflux.postgres_version must be a positive integer")

required_secrets = ("postgres_password", "admin_username", "admin_password")
missing_secrets = [key for key in required_secrets if not miniflux_secrets.get(key)]
if missing_secrets:
    raise ValueError(
        "Miniflux requires these encrypted secrets under docker.miniflux: "
        + ", ".join(missing_secrets)
    )
if not re.fullmatch(r"[A-Za-z0-9_-]+", miniflux_secrets["postgres_password"]):
    raise ValueError("Miniflux PostgreSQL password must be URL-safe")

postgres_major = deployed_postgres_major(
    host, "miniflux", f"{homedir}/.docker/miniflux/db", postgres_version,
)
deploy_docker_service(
    service="miniflux",
    description="Miniflux Docker Service",
    homedir=homedir,
    compose_services=["miniflux","db"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("miniflux", miniflux, miniflux_secrets),
    **miniflux_options(miniflux, credentials=miniflux_secrets, postgres_major=postgres_major),
)
