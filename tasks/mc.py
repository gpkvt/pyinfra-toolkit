"""Install Midnight Commander, its Solarized skin and selected user preferences."""

import builtins
import json
from pathlib import Path
import shlex

from pyinfra import host
from pyinfra.operations import apt, files, server

from helpers.portable_preferences import normalize

if not hasattr(builtins, "homedir"):
    from common import initialize
    initialize(host)


def configure_mc(settings, home, account):
    """Compare privately at execution time, after installing the skin."""
    script = (Path(__file__).resolve().parents[1] / "helpers/portable_preferences.py").read_text(encoding="utf-8")
    target = str(Path(home) / ".config/mc/ini")
    payload = json.dumps(settings)
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", "mc", target])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", "mc", target])

    def changed():
        success, output = host.run_shell_command(check, _stdin=payload, print_input=False, print_output=False,
                                                  _sudo=True, _sudo_user=account)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect Midnight Commander preferences")
        return status == "needed"

    server.shell(name="Configure mc skin and preferences", commands=[apply], _stdin=payload,
                 _if=changed, _sudo=True, _sudo_user=account)


preferences = normalize(host.data.get("portable_preferences", {})).get("mc", {})
username = host.data.get("username", "root")
home_directory = builtins.homedir

apt.packages(name="Install mc", packages=["mc"], _sudo=True)

files.put(
    name="Add mc skin",
    src="files/mc/solarized.ini",
    dest=f"{home_directory}/.config/mc/solarized.ini",
    user=username,
    group=host.data.get("usergroup", "root"),
    mode="640",
    _sudo=False,
)

configure_mc(preferences, home_directory, username)
