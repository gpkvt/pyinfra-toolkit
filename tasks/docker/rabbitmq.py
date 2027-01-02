"""Deploy RabbitMQ broker and management UI with persistent host storage."""

from pyinfra import host
from common import host_homedir, host_secrets
from helpers.docker_service_config import private_environment, rabbitmq_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

rabbitmq = host.data.get("docker", {}).get("rabbitmq", {})
rabbitmq_secrets = host_secrets(host).get("docker", {}).get("rabbitmq", {})
required_secrets = ("username", "password")
missing_secrets = [key for key in required_secrets if not rabbitmq_secrets.get(key)]
if missing_secrets:
    raise ValueError("RabbitMQ requires encrypted username and password under docker.rabbitmq: " + ", ".join(missing_secrets))
if not isinstance(rabbitmq_secrets["username"], str) or not rabbitmq_secrets["username"].isalnum():
    raise ValueError("RabbitMQ username must contain only letters and digits")
if not isinstance(rabbitmq_secrets["password"], str) or len(rabbitmq_secrets["password"]) < 16:
    raise ValueError("RabbitMQ password must be at least 16 characters")

deploy_docker_service(
    service="rabbitmq",
    description="RabbitMQ Message Broker",
    homedir=homedir,
    compose_services=["rabbitmq"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("rabbitmq", rabbitmq, rabbitmq_secrets),
    **rabbitmq_options(rabbitmq),
)
