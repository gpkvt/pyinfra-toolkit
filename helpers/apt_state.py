"""Check APT's actual proposed changes before running package operations."""

import re
import shlex

from pyinfra.facts.server import Command

from common import command_output_text


def apt_change_needed(host, packages, *, present=True, **kwargs):
    """Simulate against current package state; never treat errors as no changes."""
    action = "install" if present else "remove"
    command = (
        "LC_ALL=C apt-get -s -o Dir::Cache::pkgcache= "
        "-o Dir::Cache::srcpkgcache= "
        f"{action} -- {shlex.join(packages)}"
    )
    output = command_output_text(host.get_fact(Command, command, **kwargs))
    summary = re.search(
        r"(?m)^(\d+) upgraded, (\d+) newly installed, (\d+) to remove and \d+ not upgraded\.$",
        output,
    )
    if summary is None:
        raise RuntimeError(f"Unable to verify APT {action} simulation")
    return any(int(value) for value in summary.groups()) or any(
        line.startswith(("Inst ", "Conf ", "Remv ", "Purg "))
        for line in output.splitlines()
    )
