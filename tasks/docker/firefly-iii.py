# pylint: disable=E0401
"""Deploy Firefly III, MariaDB, cron and the FinTS importer.

All persistent state is stored in host directories below ~/.docker/firefly-iii/.
Secrets are read from secrets.docker.firefly-iii in the encrypted secrets file.
"""

import shlex

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import files, server

from common import command_output_text

from tasks.docker import deploy_docker_service, ensure_numeric_directory

firefly = host.data.get("docker", {}).get("firefly-iii", {})
fints_bank_sync = firefly.get("fints_bank_sync", "off")
if fints_bank_sync not in ("off", "booked", "effective"):
    raise ValueError("docker.firefly-iii.fints_bank_sync must be off, booked or effective")
firefly_secrets = secrets.get("docker", {}).get("firefly-iii", {})  # pylint: disable=undefined-variable

required_secrets = ("database_password", "mysql_root_password", "app_key", "cron_token")
missing_secrets = [key for key in required_secrets if not firefly_secrets.get(key)]
if missing_secrets:
    raise ValueError(
        "Firefly III requires these encrypted secrets under docker.firefly-iii: "
        + ", ".join(missing_secrets)
    )
if len(firefly_secrets["cron_token"]) != 32:
    raise ValueError("Firefly III cron_token must be exactly 32 characters")

username = host.data.get("username", "root")
usergroup = host.data.get("usergroup", "root")

# MariaDB's official image runs its database process as mysql (UID/GID 999).
ensure_numeric_directory(
    f"{homedir}/.docker/firefly-iii/database", 999, 999, "750" # pylint: disable=E0602
)

# Firefly III's upload storage is writable by its www-data user (UID/GID 33).
ensure_numeric_directory(
    f"{homedir}/.docker/firefly-iii/upload", 33, 33, "750" # pylint: disable=E0602
)

# The FinTS importer persists bank connection configurations here.
files.directory(
    name="Ensure Firefly III FinTS configuration directory",
    path=f"{homedir}/.docker/firefly-iii/fints",  # pylint: disable=undefined-variable
    user=username,
    group=usergroup,
    mode="750",
)

deploy_docker_service(
    service="firefly-iii",
    description="Firefly III Personal Finance",
    homedir=homedir,  # pylint: disable=undefined-variable
    compose_services=["db","app","cron","fints"],
    username=username,
    usergroup=usergroup,
    image=firefly.get("image", "fireflyiii/core:latest"),
    port=firefly.get("port", 8023),
    domain=firefly.get("domain", "firefly.21x9.org"),
    fints_image=firefly.get("fints_image", "docker.io/benkl/firefly-iii-fints-importer:latest"),
    fints_port=firefly.get("fints_port", 8024),
    fints_bank_sync=fints_bank_sync,
    fints_domain=firefly.get("fints_domain", "fints.21x9.org"),
    timezone=host.data.get("timezone", "UTC"),
    private_env={
        "DATABASE_PASSWORD": firefly_secrets["database_password"],
        "MYSQL_ROOT_PASSWORD": firefly_secrets["mysql_root_password"],
        "APP_KEY": firefly_secrets["app_key"],
        "STATIC_CRON_TOKEN": firefly_secrets["cron_token"],
    },
)

# Docker cp also works with stopped containers, so no Sablier wake-up is needed.
if firefly.get("fints_patch_tan", True):
    patch_path = f"{homedir}/.docker/firefly-iii/patch-fints-tan.py"  # pylint: disable=undefined-variable
    files.put(
        name="Install FinTS TAN patch helper",
        src="files/docker/firefly-iii/patch-fints-tan.py",
        dest=patch_path,
        user=username,
        group=usergroup,
        mode="700",
        _sudo=False,
    )
    compose_path = shlex.quote(f"{homedir}/.docker/firefly-iii/docker-compose.yml")  # pylint: disable=undefined-variable
    patch_command = (
        f'container=$(docker compose -f {compose_path} ps -a -q fints) && '
        'test -n "$container" && '
        f'python3 {shlex.quote(patch_path)} "$container"'
    )
    server.shell(
        name="Apply upstream FinTS TAN polling fix",
        commands=[patch_command + " --apply"],
        _sudo=False,
        _if=lambda: command_output_text(
            host.get_fact(Command, patch_command, _sudo=False)
        ).strip() == "needed",
    )

# Separate opt-in extension; a disabled mode does not change the default image.
if fints_bank_sync != "off":
    bank_dir = f"{homedir}/.docker/firefly-iii"  # pylint: disable=undefined-variable
    for asset in ("patch-fints-bank.py", "fints-bank-patches.json", "fints-bank-snapshot.php"):
        files.put(
            name=f"Install FinTS bank snapshot asset {asset}",
            src=f"files/docker/firefly-iii/{asset}",
            dest=f"{bank_dir}/{asset}",
            user=username,
            group=usergroup,
            mode="700" if asset.endswith(".py") else "600",
            _sudo=False,
        )
    bank_compose = shlex.quote(f"{bank_dir}/docker-compose.yml")
    bank_helper = shlex.quote(f"{bank_dir}/patch-fints-bank.py")
    bank_command = (
        f'container=$(docker compose -f {bank_compose} ps -a -q fints) && '
        'test -n "$container" && '
        f'python3 {bank_helper} "$container"'
    )
    server.shell(
        name="Apply FinTS bank snapshot extension",
        commands=[bank_command + " --apply"],
        _sudo=False,
        _if=lambda: command_output_text(
            host.get_fact(Command, bank_command, _sudo=False)
        ).strip() != "unchanged",
    )
