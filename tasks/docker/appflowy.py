"""Deploy the official AppFlowy Self-Hosted Commercial Compose stack."""

import builtins
import re
from io import StringIO
from pathlib import Path

from pyinfra import host
from pyinfra.operations import files

from helpers.docker_service_config import compose_options, appflowy_env
from tasks.docker import deploy_docker_service, ensure_numeric_directory

appflowy = host.data.get("docker", {}).get("appflowy", {})
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")
homedir = host.data.get("homedir", getattr(builtins, "homedir", "/root"))
appflowy_secrets = getattr(builtins, "secrets", {}).get("docker", {}).get("appflowy", {})

required_secrets = (
    "postgres_password",
    "admin_password",
    "jwt_secret",
    "minio_access_key",
    "minio_secret_key",
)
missing = [key for key in required_secrets if not appflowy_secrets.get(key)]
if missing:
    raise ValueError(
        "Missing required secrets.docker.appflowy values: " + ", ".join(missing)
    )

# These values are interpolated into PostgreSQL connection URLs and must not
# require URL encoding. Keep the check narrow and never include secret values.
if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", appflowy_secrets["postgres_password"]):
    raise ValueError(
        "secrets.docker.appflowy.postgres_password must be at least 32 URL-safe characters"
    )
if not re.fullmatch(r"[A-Za-z0-9_-]{16,}", appflowy_secrets["admin_password"]):
    raise ValueError(
        "secrets.docker.appflowy.admin_password must be at least 16 URL-safe characters"
    )
if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", appflowy_secrets["jwt_secret"]):
    raise ValueError(
        "secrets.docker.appflowy.jwt_secret must be at least 32 URL-safe characters"
    )
if not re.fullmatch(r"[A-Za-z0-9_-]{20}", appflowy_secrets["minio_access_key"]):
    raise ValueError(
        "secrets.docker.appflowy.minio_access_key must be exactly 20 URL-safe characters"
    )
if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", appflowy_secrets["minio_secret_key"]):
    raise ValueError(
        "secrets.docker.appflowy.minio_secret_key must be at least 32 URL-safe characters"
    )


data_root = f"{homedir}/.docker/appflowy"
files.directory(
    name="Create AppFlowy Docker directory",
    path=data_root,
    user=username,
    group=usergroup,
    mode="750",
)

# PostgreSQL's official image runs its entrypoint as root and fixes ownership
# to its postgres user before starting the database.
ensure_numeric_directory(f"{data_root}/postgres", 999, 999, "700")
# MinIO and AppFlowy Search run as unprivileged container users. Their data
# directories are deliberately writable without making them world-accessible.
ensure_numeric_directory(f"{data_root}/minio", 1000, 1000, "750")
ensure_numeric_directory(f"{data_root}/search", 1000, 1000, "750")

# Upload the rendered secret-bearing environment file rather than using
# files.template: template diffs would expose credentials in pyinfra output.
env_template = Path("templates/docker/appflowy/.env.j2").read_text(encoding="utf-8")
env_content = appflowy_env(env_template, appflowy, appflowy_secrets)
env_file = files.put(
    name="Configure private AppFlowy environment",
    src=StringIO(env_content),
    dest=f"{data_root}/.env",
    user=username,
    group=usergroup,
    mode="600",
    _sudo=False,
)

# Remove the former secret file location after deploying the new .docker path.
files.file(
    name="Remove legacy AppFlowy environment file",
    path=f"{homedir}/appflowy/.env",
    present=False,
    _sudo=False,
)

nginx_config = files.template(
    name="Configure AppFlowy Nginx reverse proxy",
    src="templates/docker/appflowy/nginx.conf.j2",
    dest=f"{data_root}/nginx.conf",
    user=username,
    group=usergroup,
    mode="640",
    _sudo=False,
)

deploy_docker_service(
    service="appflowy",
    description="AppFlowy Self-Hosted",
    homedir=homedir,
    username=username,
    usergroup=usergroup,
    restart_if=[env_file, nginx_config],
    app_services=appflowy.get("app_services", ["nginx"]),
    compose_services=[
        "nginx",
        "minio",
        "postgres",
        "redis",
        "gotrue",
        "appflowy_cloud",
        "admin_frontend",
        "ai",
        "appflowy_worker",
        "appflowy_search",
        "appflowy_web",
    ],
    **compose_options("appflowy", appflowy),
)
