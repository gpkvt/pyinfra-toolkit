# pylint: disable=E0401, C0115, C0116
"""
Install and manage Flatpak applications and updates using pyinfra.

This module ensures Flatpak is installed, installs configured
applications and checks for updates. Optional signed remotes, explicit package
remote selection and selected user permission overrides are supported.
"""

import shlex

from pyinfra.operations import flatpak, server, apt
from pyinfra import host, logger, state
from pyinfra.api import FactBase, operation
from pyinfra.facts.server import Command

from helpers.flatpak_config import normalize, normalize_remotes, discover, flags, remote_rows, remote_additions, normalize_package_remotes

if not hasattr(__import__('builtins'), 'homedir'):
    from common import initialize
    initialize(host, check_flatpak=True)

flatpak_packages = host.data.get("flatpak_packages", [])


class FlatpakRemoteApplications(FactBase):
    """Return application and runtime IDs grouped by user remote in one query."""
    command = "flatpak remote-ls --user --columns=ref,origin"

    def process(self, output):
        applications = {}
        for line in output:
            fields = line.split()
            if len(fields) < 2 or fields[0].lower() == "ref":
                continue
            package_id = flatpak_ref_ids([fields[0]])[0]
            applications.setdefault(fields[1], set()).add(package_id)
        return applications


class FlatpakUpdates(FactBase):
    command = "flatpak remote-ls --user --updates --columns=application"

    def process(self, output):
        return [line for line in output if line.strip()]


def _command_lines(output):
    """Convert pyinfra Command fact output into normalized non-empty lines."""
    if output is None:
        return []
    if isinstance(output, str):
        return [line.strip() for line in output.splitlines() if line.strip()]
    return [str(line).strip() for line in output if str(line).strip()]


def flatpak_ref_ids(output):
    """Extract IDs from application and runtime refs."""
    package_ids = []
    for ref in _command_lines(output):
        parts = ref.split("/")
        if len(parts) >= 4 and parts[0] in {"app", "runtime"}:
            package_ids.append(parts[1])
        elif len(parts) >= 3:
            # Installed refs omit the app/runtime kind.
            package_ids.append(parts[0])
        else:
            # Some Flatpak versions/commands return bare application IDs.
            package_ids.append(ref)
    return package_ids


def select_flatpak_remote(package_id, remote_applications):
    """Prefer Flathub, otherwise require exactly one matching remote."""
    matches = sorted(
        remote for remote, applications in remote_applications.items()
        if package_id in applications
    )
    if "flathub" in matches:
        return "flathub"
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ValueError(
            f"Flatpak application {package_id!r} is unavailable from configured remotes"
        )
    raise ValueError(
        f"Flatpak application {package_id!r} is available from multiple non-Flathub "
        f"remotes: {', '.join(matches)}"
    )


def read_settings(command):
    """Distinguish a successful empty result from a failed discovery command."""
    output = host.get_fact(Command, command=command + " && printf '\\nPYINFRA_FLATPAK_OK\\n'", _sudo=False)
    if not isinstance(output, str) or not output.rstrip().endswith("PYINFRA_FLATPAK_OK"):
        raise ValueError("Cannot read Flatpak configuration")
    return output.rstrip().removesuffix("PYINFRA_FLATPAK_OK").rstrip()


def configure_remotes(desired):
    """Add missing signed remotes without modifying existing definitions."""
    if not desired:
        return
    actual = remote_rows(read_settings("flatpak remotes --user --columns=name,url,options"))
    new_remotes = remote_additions(actual, desired)
    for name, entry in sorted(new_remotes.items()):
        server.shell(name=f"Add signed Flatpak remote {name}", commands=[shlex.join([
            "flatpak", "remote-add", "--user", "--if-not-exists",
            "--gpg-import=" + entry["gpg_key_file"], name, entry["url"],
        ])], _sudo=False)


def configure_overrides(desired):
    """Reconcile only explicitly configured permission entries."""
    for app, groups in sorted(desired.items()):
        if not any(groups.values()):
            continue
        actual = discover(read_settings(f"flatpak override --user --show {shlex.quote(app)}"))
        changes = flags(actual, groups)
        if changes:
            server.shell(name=f"Configure Flatpak overrides for {app}", commands=[shlex.join([
                "flatpak", "override", "--user", *changes, app,
            ])], _sudo=False)


remote_config = normalize_remotes(host.data.get("flatpak_remotes", {}))
overrides = normalize(host.data.get("flatpak_overrides", {}))
package_remotes = normalize_package_remotes(host.data.get("flatpak_package_remotes", {}))

# Ensure Flatpak is installed.
apt.packages(
    name="Install flatpak",
    packages=["flatpak"],
)

configure_remotes(remote_config)

# Resolve each configured application or runtime to one explicit remote. This prevents Flatpak from
# prompting when duplicate refs exist and makes Flathub the consistent default.
if flatpak_packages:
    installed = set(flatpak_ref_ids(host.get_fact(
        Command,
        command="flatpak list --user --columns=ref",
        _sudo=False,
    )))
    missing = dict.fromkeys(package for package in flatpak_packages if package not in installed)
    available_by_remote = (
        host.get_fact(FlatpakRemoteApplications, _sudo=False) if any(package not in package_remotes for package in missing) else {}
    )

    packages_by_remote = {}
    for package in missing:
        remote = package_remotes.get(package) or select_flatpak_remote(package, available_by_remote)
        packages_by_remote.setdefault(remote, []).append(package)

    for remote, packages in sorted(packages_by_remote.items()):
        flatpak.packages(
            name=f"Install Flatpak packages from {remote}",
            packages=packages,
            remote=remote,
            user=True,
            _sudo=False,
            _retries=3,
            _retry_delay=5,
            _ignore_errors=True,
        )


configure_overrides(overrides)

# Update user Flatpak applications and runtimes only.
server.shell(
    name="Update user Flatpak packages",
    commands=[
        """
        # Keep the lock in a user-owned runtime/cache directory, not shared /tmp.
        lock_dir="${XDG_RUNTIME_DIR:-$HOME/.cache}"
        mkdir -p "$lock_dir"
        umask 077
        exec 9>"$lock_dir/pyinfra-flatpak-update.lock"
        if ! flock -n 9; then
            echo "Flatpak update already running. Skipping."
            exit 0
        fi
        flatpak update --user -y
        """
    ],
    _sudo=False,
    _retries=3,
    _retry_delay=5,
    _ignore_errors=True,
    _if=lambda: bool(host.get_fact(FlatpakUpdates, _sudo=False)),
)

def _output_as_text(result) -> str:
    """Normalize whatever run_shell_command returns into plain text."""
    logger.debug("raw run_shell_command result: %r", result)

    if isinstance(result, str):
        return result

    if isinstance(result, (tuple, list)):
        return "\n".join(
            part for part in (_output_as_text(item) for item in result) if part
        )

    for attr in ("stdout", "stderr", "combined", "output", "text"):
        val = getattr(result, attr, None)
        if val is None:
            continue
        if isinstance(val, str):
            return val
        if isinstance(val, (list, tuple)):
            return "\n".join(str(line) for line in val)

    return repr(result)


@operation()
def uninstall_unused_packages():
    """Perform runtime-only maintenance; Flatpak has no read-only uninstall plan."""
    # pyinfra iterates operation generators during preparation, including dry
    # runs. Never invoke the mutating cleanup until execution actually starts.
    if not state.is_executing:
        return

    result = host.run_shell_command(
        """
        set -e
        before=$(flatpak list --user --all --columns=application,arch,branch,installation)
        before=$(printf '%s\\n' "$before" | sort)
        flatpak uninstall --user --unused --noninteractive --assumeyes
        after=$(flatpak list --user --all --columns=application,arch,branch,installation)
        after=$(printf '%s\\n' "$after" | sort)
        if [ "$before" = "$after" ]; then
            echo UNCHANGED
        else
            echo REMOVED
        fi
        """
    )
    if isinstance(result, tuple) and result and result[0] is False:
        raise RuntimeError("Flatpak unused package cleanup failed")
    output = _output_as_text(result)
    lines = output.splitlines()
    removed = "REMOVED" in lines
    nothing = "UNCHANGED" in lines

    if not removed and not nothing:
        logger.warning("Unexpected flatpak output:\n%s", output)

    if not removed:
        return  # zero commands -> pyinfra reports "No Change"

    logger.info("Unused flatpak refs removed")
    yield "true"  # change already happened via run_shell_command; record it


# Remove unused user packages and runtimes only.
uninstall_unused_packages(
    name="Remove unused user Flatpak packages and runtimes",
    _sudo=False,
)
