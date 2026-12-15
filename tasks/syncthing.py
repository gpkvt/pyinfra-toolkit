"""Install and configure a per-user Syncthing service.

Configuration:
    syncthing (dict): Optional settings. Supported keys:
        gui_address (str): GUI listen address. Defaults to 127.0.0.1:8384.
        devices (dict): Selected remote devices, keyed by canonical device ID.
        folders (dict): Selected folders, keyed by folder ID; shares are additive.
    username (str): Account that owns the Syncthing instance.

The task installs the distribution package, enables the packaged
syncthing@.service instance for the configured user, and sets the GUI
listen address through Syncthing's CLI. Optional sharing settings use granular
REST changes as the owning user, without replacing identity or removing data.
"""

import json
from pathlib import Path
import shlex

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import apt, server, systemd

from helpers.syncthing_config import normalize
from common import command_output_text

if not hasattr(__import__("builtins"), "homedir"):
    from common import initialize

    initialize(host)

syncthing_config = host.data.get("syncthing", {})
username = host.data.get("username", "root")
gui_address = syncthing_config.get("gui_address", "127.0.0.1:8384")
sharing = {key: syncthing_config[key] for key in ("devices", "folders") if key in syncthing_config}
normalize(sharing)

apt.packages(
    name="Install Syncthing",
    packages=["syncthing"],
    _sudo=True,
)

systemd.service(
    name=f"Enable and start Syncthing for {username}",
    service=f"syncthing@{username}",
    enabled=True,
    running=True,
    _sudo=True,
)

def configure_sharing(settings, account):
    """Check only after service startup, apply only if selected persistent state differs."""
    if not any(settings.values()):
        return
    script = Path("helpers/syncthing_config.py").read_text(encoding="utf-8")
    payload = json.dumps(settings)
    status_command = shlex.join(["/usr/bin/python3", "-c", script, "status"])
    apply_command = shlex.join(["/usr/bin/python3", "-c", script, "apply"])

    def needs_change():
        success, output = host.run_shell_command(status_command, _stdin=payload, _sudo=True, _sudo_user=account,
                                                 print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"current", "needed"}:
            raise ValueError("Cannot safely inspect Syncthing sharing; verify the local service and selected settings")
        return status == "needed"

    server.shell(name="Configure selected Syncthing devices and folders", commands=[apply_command],
                 _stdin=payload, _sudo=True, _sudo_user=account, _if=needs_change)


configure_sharing(sharing, username)

# Configure the running instance as its owning user. Keeping the GUI bound
# to loopback by default avoids exposing the unauthenticated setup wizard.
# Read the current value as a fact so the operation is skipped when already
# configured; this keeps repeated deployments idempotent.
cli_prefix = f"runuser --user {shlex.quote(username)} -- syncthing cli config gui raw-address"
server.shell(
    name="Configure Syncthing GUI listen address",
    commands=[
        f"{cli_prefix} set {shlex.quote(gui_address)}"
    ],
    _sudo=True,
    _if=lambda: command_output_text(host.get_fact(
        Command,
        command=f"{cli_prefix} get",
    )).strip() != gui_address,
)
