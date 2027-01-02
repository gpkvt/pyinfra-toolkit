"""Deploy DNSCrypt Proxy on a loopback-only alternate DNS port."""

from pyinfra import host
from common import host_homedir
from helpers.docker_service_config import dnscrypt_options
from tasks.docker import deploy_docker_service

homedir = host_homedir(host)

dnscrypt = host.data.get("docker", {}).get("dnscrypt_proxy", {})

deploy_docker_service(
    service="dnscrypt_proxy",
    description="DNSCrypt Proxy Resolver",
    homedir=homedir,
    compose_services=["dnscrypt-proxy"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    **dnscrypt_options(dnscrypt),
)
