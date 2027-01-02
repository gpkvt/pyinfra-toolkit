# pylint: disable=E0401
"""

Deploy and manage Linkwarden using Docker Compose.

Configuration:
    docker.linkwarden (dict):
        image (str): Linkwarden image. Defaults to ghcr.io/linkwarden/linkwarden:latest.
        port (int): Host loopback port. Defaults to 8021.
        domain (str): Public hostname. Defaults to linkwarden.21x9.org.

Secrets:
    secrets.docker.linkwarden (dict):
        postgres_password (str): URL-safe PostgreSQL password.
        nextauth_secret (str): Secret used to sign authentication sessions.
        meili_master_key (str): Meilisearch master key.

Persistent data:
    Host bind mounts at:
        ~/.docker/linkwarden/postgres/
        ~/.docker/linkwarden/data/
        ~/.docker/linkwarden/meili/
"""
import re

from pyinfra import host
from pyinfra.operations import files

from common import host_homedir, host_secrets
from helpers.docker_service_config import linkwarden_options, private_environment
from tasks.docker import deploy_docker_service, ensure_numeric_directory

homedir = host_homedir(host)

linkwarden = host.data.get("docker", {}).get("linkwarden", {})
linkwarden_secrets = (
    host_secrets(host).get("docker", {}).get("linkwarden", {})
)
required_secrets = ("postgres_password", "nextauth_secret", "meili_master_key")
missing_secrets = [key for key in required_secrets if not linkwarden_secrets.get(key)]
if missing_secrets:
    raise ValueError(
        "Linkwarden requires these encrypted secrets under docker.linkwarden: "
        + ", ".join(missing_secrets)
    )
if not re.fullmatch(r"[A-Za-z0-9_-]+", linkwarden_secrets["postgres_password"]):
    raise ValueError("Linkwarden PostgreSQL password must be URL-safe")
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

# PostgreSQL 16 Alpine runs as UID/GID 70:70 and needs exclusive access.
ensure_numeric_directory(
    f"{homedir}/.docker/linkwarden/postgres", 70, 70, "700"
)

for directory in ("data", "meili"):
    files.directory(
        name=f"Create Linkwarden {directory} storage directory",
        path=f"{homedir}/.docker/linkwarden/{directory}/",
        user=username,
        group=usergroup,
        mode="750",
    )

deploy_docker_service(
    service="linkwarden",
    description="Linkwarden Bookmark Manager",
    homedir=homedir,
    compose_services=["postgres","meilisearch","linkwarden"],
    username=username,
    usergroup=usergroup,
    private_env=private_environment("linkwarden", linkwarden, linkwarden_secrets),
    **linkwarden_options(linkwarden),
)
