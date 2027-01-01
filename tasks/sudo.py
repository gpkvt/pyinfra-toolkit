# pylint: disable=C0103
"""
Manage custom sudoers configuration.

Configuration:
    sudoers_rules:
        List of complete sudoers rules. An empty or missing list removes the
        managed file, and so revokes its rules. A file without the managed
        header is never removed.

Managed file:
    /etc/sudoers.d/99-local

Requirements:
    - sudo
    - visudo
"""

import shlex

from io import StringIO

from pyinfra import host
from pyinfra.api import FactBase
from pyinfra.operations import files, server

# Custom fact: retrieve current sudoers configuration
class SudoersFile(FactBase):
    """
    Return the contents of the managed sudoers file.
    """

    command = "cat /etc/sudoers.d/99-local 2>/dev/null || true"

    def process(self, output):
        if not output:
            return ""

        return "\n".join(output) + "\n"

# Load configuration
sudoers_rules = host.data.get("sudoers_rules", [])

sudoers_dir = "/etc/sudoers.d"
sudoers_file = f"{sudoers_dir}/99-local"
MANAGED_HEADER = "# Managed by pyinfra - do not edit manually\n"

# Validate configuration
if not isinstance(sudoers_rules, list):
    raise ValueError("sudoers_rules must be a list")

for rule in sudoers_rules:
    if not isinstance(rule, str) or not rule.strip():
        raise ValueError("Invalid sudoers rule")

    if "\n" in rule or "\r" in rule:
        raise ValueError(
            "Multiline sudoers rules are not allowed"
        )

# Retrieve current configuration; pyinfra returns None for a fact without output.
current_content = host.get_fact(SudoersFile, _sudo=True) or ""

if sudoers_rules:
    # Ensure sudoers directory exists
    files.directory(
        name="Ensure sudoers directory exists",
        path=sudoers_dir,
        user="root",
        group="root",
        mode="755",
        _sudo=True,
    )

    # Build sudoers configuration
    content = (
        MANAGED_HEADER
        + "\n".join(rule.strip() for rule in sudoers_rules)
        + "\n"
    )

    # Only validate and install when configuration differs
    if current_content != content:
        # Validate changed content before installing it.
        validation_command = (
            f"printf '%s' {shlex.quote(content)} "
            "| visudo -cf -"
        )

        server.shell(
            name="Validate custom sudoers configuration",
            commands=[validation_command],
            _sudo=True,
        )

    # Always reconcile content and metadata. files.put is idempotent and
    # repairs ownership or permissions even when the contents already match.
    files.put(
        name="Manage custom sudoers configuration",
        src=StringIO(content),
        dest=sudoers_file,
        user="root",
        group="root",
        mode="440",
        _sudo=True,
    )
elif current_content.startswith(MANAGED_HEADER):
    # Revoke retired rules, but never delete an administrator's own file.
    files.file(
        name="Remove retired custom sudoers configuration",
        path=sudoers_file,
        present=False,
        _sudo=True,
    )
