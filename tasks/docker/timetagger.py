# pylint: disable=E0401
"""
Deploy TimeTagger with credentials stored in a private environment file.

Required secret:
    secrets.docker.timetagger.credentials: username:bcrypt-hash.

The secret is written to ~/.docker/timetagger/.env with mode 0600.
It is deliberately excluded from the Compose template so pyinfra diffs
never print the credential hash.
"""

import builtins

from pyinfra import host
from pyinfra.operations import files

from helpers.docker_service_config import compose_options, private_environment
from tasks.docker import deploy_docker_service

timetagger = host.data.get("docker", {}).get("timetagger", {})
timetagger_secrets = (
    secrets.get("docker", {}).get("timetagger", {})  # pylint: disable=undefined-variable
)
credentials = timetagger_secrets.get("credentials")

if (
    not isinstance(credentials, str)
    or ":" not in credentials
    or not credentials.split(":", 1)[0]
    or not credentials.split(":", 1)[1]
    or any(character in credentials for character in ("\n", "\r", "\x00", '"', "'", "\\"))
):
    raise ValueError(
        "secrets.docker.timetagger.credentials must be a single-line "
        "username:bcrypt-hash value without quotes or backslashes"
    )

homedir = host.data.get("homedir", getattr(builtins, "homedir", "/root"))
username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")
rfp_compatibility = timetagger.get("rfp_compatibility", False)
if not isinstance(rfp_compatibility, bool):
    raise ValueError("docker.timetagger.rfp_compatibility must be boolean")
patch_file = None
if rfp_compatibility:
    patch_file = files.put(
        name="Deploy TimeTagger RFP compatibility launcher",
        src="files/docker/timetagger/rfp-compat.py",
        dest=f"{homedir}/.docker/timetagger/rfp-compat.py",
        user=username,
        group=usergroup,
        mode="640",
        _sudo=False,
    )

deploy_docker_service(
    service="timetagger",
    description="TimeTagger Docker Service",
    homedir=homedir,
    compose_services=["timetagger"],
    username=username,
    usergroup=usergroup,
    restart_if=patch_file,
    private_env=private_environment("timetagger", timetagger, timetagger_secrets),
    **compose_options("timetagger", timetagger),
)
