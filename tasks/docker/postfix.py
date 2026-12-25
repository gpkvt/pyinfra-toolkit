"""Deploy a loopback-only Postfix SMTP relay for trusted application containers."""

from pyinfra import host
from helpers.docker_service_config import postfix_options, private_environment
from tasks.docker import deploy_docker_service

postfix = host.data.get("docker", {}).get("postfix", {})
postfix_secrets = secrets.get("docker", {}).get("postfix", {})  # pylint: disable=undefined-variable
if postfix.get("relayhost_username") and not postfix_secrets.get("relayhost_password"):
    raise ValueError("Postfix relayhost_username requires encrypted relayhost_password under docker.postfix")
if postfix_secrets.get("relayhost_password") and not postfix.get("relayhost_username"):
    raise ValueError("Postfix relayhost_password requires docker.postfix.relayhost_username")

deploy_docker_service(
    service="postfix",
    description="Postfix Outbound SMTP Relay",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["postfix"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("postfix", postfix, postfix_secrets),
    **postfix_options(postfix),
)
