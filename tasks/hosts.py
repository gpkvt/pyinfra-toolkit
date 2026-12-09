# pylint: disable=C0301, E0401
"""
Manage system hostname mappings in /etc/hosts using pyinfra.

Configuration: hostnames (dict[str, list[str]]): Mapping of IP addresses to
lists of hostnames, retrieved from host.data.hostnames.

    Defaults to:
        {"127.0.0.1": ["localhost"]}

Operations:

1. Validate that each IP address maps to a list of non-empty hostnames.
2. Ensure each non-empty mapping is present in `/etc/hosts`.
3. Remove an IP address entry when its configured hostname list is empty.

Notes:

- Existing `/etc/hosts` entries are managed by pyinfra.
- Multiple hostnames are represented as individual list items.
- An empty list removes all `/etc/hosts` entries for that IP address.
- If no custom hostname mappings are configured, localhost is configured as
  the default entry.
"""

import json
import shlex

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import server
from common import command_output_text, initialize
from helpers.docker_config import resolve_docker_config

if not hasattr(__import__('builtins'), 'homedir'):
    initialize(host)

hostnames, docker_hosts, _, _, _ = resolve_docker_config(host.data)
if not isinstance(hostnames, dict):
    raise ValueError("hostnames must be a mapping of IP addresses to lists of hostnames")

for ip in list(docker_hosts):
    if ip in hostnames:
        hostnames[ip].extend(docker_hosts.pop(ip))

for ip, names in hostnames.items():
    if not isinstance(names, list) or any(
        not isinstance(name, str) or not name.strip() for name in names
    ):
        raise ValueError(
            f"Invalid hostnames for {ip}: expected a list of non-empty strings"
        )

    if not names:
        server.etc_hosts(
            name=f"Remove hostnames for {ip}",
            ip=ip,
            present=False,
            _sudo=True,
        )
        continue

    server.etc_hosts(
        name=f"Set hostnames for {ip}",
        ip=ip,
        hostnames=names,
        _sudo=True,
    )

# Own only the marked Docker block, preserving unrelated lines and comments.
_DOCKER_HOSTS_SCRIPT = r"""
import json
import sys
from pathlib import Path

path = Path("/etc/hosts")
original = path.read_text()
start = "# BEGIN PYINFRA DOCKER HOSTS"
end = "# END PYINFRA DOCKER HOSTS"
lines = original.splitlines(keepends=True)
output = []
inside = False
for line in lines:
    if line.strip() == start:
        if inside:
            raise ValueError("Duplicate Docker hosts marker")
        inside = True
    elif line.strip() == end:
        if not inside:
            raise ValueError("Unmatched Docker hosts marker")
        inside = False
    elif not inside:
        output.append(line)
if inside:
    raise ValueError("Unterminated Docker hosts block")
entries = json.loads(sys.argv[1])
updated = "".join(output)
if entries:
    if updated and not updated.endswith("\n"):
        updated += "\n"
    updated += start + "\n"
    for address, names in sorted(entries.items()):
        updated += address + "\t" + " ".join(names) + "\n"
    updated += end + "\n"
if updated != original:
    if sys.argv[2] == "apply":
        path.write_text(updated)
    print("change")
"""
command = "python3 -c " + shlex.quote(_DOCKER_HOSTS_SCRIPT) + " " + shlex.quote(json.dumps(docker_hosts))
server.shell(
    name="Reconcile managed Docker hostnames",
    commands=[command + " apply"],
    _sudo=True,
    _if=lambda: command_output_text(host.get_fact(Command, command + " check", _sudo=True)).strip() == "change",
)
