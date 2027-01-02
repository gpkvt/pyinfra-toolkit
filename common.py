"""
Shared initialization utilities for pyinfra deployments.

Decrypts the shared GPG secrets document and resolves the secrets for
the current inventory host. Shared values are recursively merged with
host-specific values, which take precedence. Resolved secrets stay on their
host object because pyinfra prepares several hosts concurrently.
"""

import json
import re
import shlex
import socket
import subprocess
from pathlib import Path

from pyinfra.facts.server import Command

from helpers.vault_config import select_host_secrets


class VaultError(RuntimeError):
    """The encrypted secrets document could not be decrypted."""


def decrypt_vault(path):
    """Return the decrypted document, or explain in GPG's own words why it failed."""
    result = subprocess.run(
        ["gpg", "--decrypt", path], check=False, capture_output=True, text=True,
    )
    if result.returncode:
        # Never include stdout: it can hold decrypted content even after a failure.
        reason = result.stderr.strip() or f"gpg exited with status {result.returncode}"
        raise VaultError(
            f"Cannot decrypt {path}; nothing was changed.\n{reason}\n"
            f"Unlock it in this terminal, then deploy again: gpg --decrypt {path} > /dev/null\n"
            "See docs/secrets.md, section 'Decryption problems'."
        )
    return result.stdout


def command_output_text(output: str | list[str] | None) -> str:
    """Normalize pyinfra Command fact output (a list of lines) to text."""
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    return "\n".join(str(line) for line in output)


def command_output(host, command: str, **kwargs) -> str:
    """Run a Command fact and normalize its output to text."""
    return command_output_text(host.get_fact(Command, command, **kwargs))


def deployment_uid(host, username=None):
    """Reuse stable account IDs on this deployment host during preparation."""
    state = getattr(host, "state", None)
    cached_state, cache = getattr(host, "_toolkit_deployment_uids", (None, None))
    if cached_state is not state or cache is None:
        cache = {}
        host._toolkit_deployment_uids = (state, cache)  # pylint: disable=protected-access
    if username in cache:
        return cache[username]
    query = "id -u" if username is None else f"id -u {shlex.quote(username)}"
    uid = command_output(host, query, _sudo=False).strip()
    if uid.isdigit():
        cache[username] = uid
    return uid


def initialize(host):
    """
    Load the secrets of one host and keep them on that host object.

    pyinfra prepares hosts concurrently and switches between them whenever one
    waits for a fact, so resolved values must never be shared between hosts.
    Read them with host_secrets().

    Args:
        host: The pyinfra host object.

    Raises:
        VaultError: If GPG decryption fails.
        json.JSONDecodeError: If decrypted content is invalid JSON.
        ValueError: If the secrets document has an invalid structure.
    """
    secrets_file = Path("secrets.json.gpg")

    if secrets_file.is_file():
        decrypted_secrets = json.loads(decrypt_vault(str(secrets_file)))
        name = getattr(host, "name", None)
        hostname = host.data.get("hostname")
        if not hostname:
            # The controller's own hostname identifies only the local target.
            hostname = socket.gethostname() if name in (None, "@local") else name
        host.toolkit_secrets = select_host_secrets(decrypted_secrets, hostname, name)
        print(f"    Loading Secrets: Decrypted successfully for {hostname}")
    else:
        host.toolkit_secrets = {}
        print("    Loading Secrets: None, skipping...")


def host_secrets(host):
    """Return this host's resolved secrets, loading them once when needed."""
    if getattr(host, "toolkit_secrets", None) is None:
        initialize(host)
    return host.toolkit_secrets


def host_homedir(host):
    """Return this host's configured home directory."""
    return host.data.get("homedir", "/root/")


def compose_configuration_matches(host, compose_command):
    """Return whether Compose would leave every managed container unchanged.

    Compose's own dry-run planner uses the same engine-level comparison as
    `up`, avoiding fragile comparisons between config hashes and container
    labels (which can differ for resolved env_file values and image metadata).
    """
    # --no-deps keeps this planning check independent of dependency health.
    # A dependency may be unhealthy while the Compose project still needs
    # reconciliation. Keep shell failures inside the check: an inconclusive
    # planner result must trigger deployment rather than abort pyinfra.
    output = command_output(
        host,
        f"{compose_command} --dry-run up --no-deps -d 2>&1 || true",
    )
    if not output or re.search(
        r"\b(?:error|failed|failure)\b",
        output,
        re.IGNORECASE,
    ):
        return False

    # Docker Compose's dry-run output includes non-container resources such
    # as networks and images. In particular, "Network ... Created" does not
    # mean that an already-running service container needs to restart.
    # Only a planned *container* lifecycle change requires reconciliation.
    container_change = re.search(
        r"\bContainer\s+\S+\s+"
        r"(?:Creating|Created|Recreating|Recreated|Starting|Started|"
        r"Stopping|Stopped|Removing|Removed)\b",
        output,
        re.IGNORECASE,
    )
    if container_change:
        return False

    # Do not accept an arbitrary successful command message as proof of a
    # converged project. The planner must positively identify containers
    # that are already running/healthy (or deliberately paused by Sablier).
    return bool(re.search(
        r"\bContainer\s+\S+\s+(?:Running|Healthy|Paused)\b",
        output,
        re.IGNORECASE,
    ))


def docker_images_need_pull(host, compose_command):
    """Check registry descriptors without downloading unchanged images.

    A missing local image requires a pull even when registry discovery fails.
    For existing images, an unavailable registry must not trigger changes.
    """
    command = (
        "images=$(" + compose_command + " config --images 2>/dev/null) || exit 0; "
        "for image in $(printf '%s\\n' \"$images\" | LC_ALL=C sort -u); do "
        "if ! local=$(docker image inspect --format "
        "'{{range .RepoDigests}}{{println .}}{{end}}' \"$image\" 2>/dev/null); then "
        "printf 'needed\\n'; exit 0; fi; "
        "remote=$(timeout 20 docker buildx imagetools inspect \"$image\" 2>/dev/null "
        "| awk '/^Digest:/ {print $2; exit}'); "
        "case \"$remote\" in sha256:*) ;; *) continue ;; esac; "
        "if ! printf '%s\\n' \"$local\" | grep -Fq \"@$remote\"; then "
        "printf 'needed\\n'; exit 0; fi; "
        "done; printf 'current\\n'"
    )
    return command_output(host, command, _sudo=False).strip() == "needed"


def compose_container_images_match(host, compose_command):
    """Require positive image evidence without starting paused or stopped containers."""
    command = (
        "containers=$(" + compose_command + " ps -a -q 2>/dev/null) || exit 0; "
        "test -n \"$containers\" || { printf drift; exit 0; }; "
        "images=$(docker inspect -f '{{.Config.Image}} {{.Image}}' $containers) || exit 0; "
        "test -n \"$images\" || exit 0; "
        "images=$(printf '%s\\n' \"$images\" | LC_ALL=C sort -u) || exit 0; "
        "while IFS=' ' read -r reference actual extra; do "
        "test -n \"$reference\" && test -n \"$actual\" && test -z \"$extra\" || exit 0; "
        "expected=$(docker image inspect -f '{{.Id}}' \"$reference\") || exit 0; "
        "if [ \"$actual\" != \"$expected\" ]; then printf drift; exit 0; fi; "
        "done <<PYINFRA_IMAGES\n$images\nPYINFRA_IMAGES\nprintf match"
    )
    return command_output(host, command, _sudo=False).strip() == "match"
