"""Deploy a loopback-only Postfix SMTP relay for trusted application containers."""

from pyinfra import host
from common import host_homedir, host_secrets
from helpers.docker_service_config import postfix_options, private_environment
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

postfix = host.data.get("docker", {}).get("postfix", {})
postfix_secrets = host_secrets(host).get("docker", {}).get("postfix", {})
has_relay_user = bool(postfix_secrets.get("relayhost_username"))
has_relay_password = bool(postfix_secrets.get("relayhost_password"))
if has_relay_user != has_relay_password:
    raise ValueError("Postfix upstream SMTP authentication requires both encrypted relayhost_username and relayhost_password")

deploy_docker_service(
    service="postfix",
    description="Postfix Outbound SMTP Relay",
    homedir=homedir,
    compose_services=["postfix"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_environment("postfix", postfix, postfix_secrets),
    **postfix_options(postfix),
)
