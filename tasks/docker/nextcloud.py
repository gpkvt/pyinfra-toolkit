# pylint: disable=E0401
"""Deploy Nextcloud with PostgreSQL, Redis and ONLYOFFICE Document Server."""


from pyinfra import host
from common import host_homedir, host_secrets
from tasks.docker import deploy_docker_service, ensure_numeric_directory
from helpers.docker_service_config import nextcloud_options, private_environment
from helpers.postgres_major import deployed_postgres_major, image_major

nextcloud = host.data.get("docker", {}).get("nextcloud", {})
nextcloud_secrets = host_secrets(host).get("docker", {}).get("nextcloud", {})
required = ("postgres_password", "admin_user", "admin_password", "onlyoffice_jwt_secret")
if any(not isinstance(nextcloud_secrets.get(key), str) or not nextcloud_secrets[key]
       for key in required):
    raise ValueError("Nextcloud requires postgres_password, admin_user, admin_password and onlyoffice_jwt_secret in encrypted secrets")

username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")
homedir = host_homedir(host)

# PostgreSQL Alpine uses UID/GID 70; Nextcloud's Apache process uses 33.
ensure_numeric_directory(f"{homedir}/.docker/nextcloud/postgres", 70, 70, "700")
ensure_numeric_directory(f"{homedir}/.docker/nextcloud/data", 33, 33, "750")

postgres_major = deployed_postgres_major(
    host, "nextcloud", f"{homedir}/.docker/nextcloud/postgres", image_major(nextcloud.get("postgres_image")),
)
deploy_docker_service(
    service="nextcloud",
    description="Nextcloud with ONLYOFFICE",
    homedir=homedir,
    compose_services=["db", "redis", "nextcloud", "onlyoffice"],
    username=username,
    usergroup=usergroup,
    private_env=private_environment("nextcloud", nextcloud, nextcloud_secrets),
    **nextcloud_options(nextcloud, postgres_major=postgres_major),
)
