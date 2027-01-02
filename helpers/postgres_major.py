"""Choose a PostgreSQL major version that can open a service's existing database."""

import re
import shlex

from common import command_output
from helpers.docker_service_config import POSTGRES_MAJOR


def postgres_major_command(path):
    """Print the major version of a database directory, `new` without one, or `unknown`."""
    quoted = shlex.quote(path)
    return (
        f"if [ -s {quoted}/PG_VERSION ]; then cat {quoted}/PG_VERSION; "
        f"elif [ ! -e {quoted} ]; then echo new; "
        f"elif entries=$(ls -A {quoted}) && [ -z \"$entries\" ]; then echo new; "
        "else echo unknown; fi"
    )


def image_major(image):
    """Return the major version named by a PostgreSQL image tag, if it names one."""
    match = re.search(r":(\d+)(?:[.-][\w.-]*)?(?:@sha256:[0-9a-f]+)?\Z", image or "")
    return int(match[1]) if match else None


def deployed_postgres_major(host, service, path, requested=None):
    """Keep an existing database on its major version; start new ones on the newest supported.

    PostgreSQL cannot open files of another major version, so a configured
    version that differs from the existing database stops the deployment.
    """
    found = command_output(host, postgres_major_command(path), _sudo=True).strip()
    if found == "new":
        return requested or POSTGRES_MAJOR
    if not re.fullmatch(r"[1-9]\d*", found):
        raise ValueError(
            f"Cannot determine the PostgreSQL version of the {service} database in {path}"
        )
    if requested and requested != int(found):
        raise ValueError(
            f"The {service} database in {path} uses PostgreSQL {found}, but PostgreSQL "
            f"{requested} is configured. Upgrade the database first; see docs/docker.md"
        )
    return int(found)
