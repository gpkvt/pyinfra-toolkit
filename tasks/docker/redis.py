"""Deploy standalone Redis with persistent data and optional authentication."""

from pyinfra import host
from common import host_homedir, host_secrets
from helpers.docker_service_config import private_environment, redis_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

redis = host.data.get("docker", {}).get("redis", {})
redis_secrets = host_secrets(host).get("docker", {}).get("redis", {})
password = redis_secrets.get("password")
if password is not None and (not isinstance(password, str) or len(password) < 16):
    raise ValueError("Redis password must be a string of at least 16 characters")

deploy_docker_service(
    service="redis",
    description="Redis Cache and Data Store",
    homedir=homedir,
    compose_services=["redis"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("redis", redis, redis_secrets),
    **redis_options(redis),
)
