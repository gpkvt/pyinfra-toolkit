"""Deploy Silo, a maintained MinIO fork, as S3-compatible object storage."""

import re

from pyinfra import host, logger
from common import host_homedir, host_secrets
from helpers.docker_service_config import minio_options, private_environment
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

minio = host.data.get("docker", {}).get("minio", {})
minio_secrets = host_secrets(host).get("docker", {}).get("minio", {})

required_secrets = ("root_user", "root_password")
missing_secrets = [key for key in required_secrets if not minio_secrets.get(key)]
if missing_secrets:
    raise ValueError(
        "MinIO requires these encrypted secrets under docker.minio: "
        + ", ".join(missing_secrets)
    )
if not isinstance(minio_secrets["root_user"], str) or len(minio_secrets["root_user"]) < 3:
    raise ValueError("MinIO root_user must be a string of at least 3 characters")
if not isinstance(minio_secrets["root_password"], str) or len(minio_secrets["root_password"]) < 8:
    raise ValueError("MinIO root_password must be a string of at least 8 characters")

options = minio_options(minio)
if re.search(r"(^|/)minio/minio([:@]|$)", options["image"]):
    logger.warning(
        "docker.minio.image selects the discontinued MinIO image; remove the option "
        "to use its maintained successor Silo with the existing data"
    )

deploy_docker_service(
    service="minio",
    description="MinIO Object Storage",
    homedir=homedir,
    compose_services=["minio"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("minio", minio, minio_secrets),
    **options,
)
