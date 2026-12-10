"""
Install Proton applications.

Installation priority:
1. Official APT repository
2. Flathub
3. Official Proton DEB downloads (fallback)

APT repository configuration is managed by tasks/apt.py.
"""

import re
import shlex

from pyinfra import host, logger
from pyinfra.api import FactBase, StringCommand, operation
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server
from common import command_output_text


class InstalledFlatpakApps(FactBase):
    """Return user applications, excluding runtimes."""
    requires_command = "flatpak"
    command = "flatpak list --user --app --columns=application"
    default = set

    def process(self, output):
        return set(output)


@operation()
def install_proton_flatpaks(applications):
    """Compare all selected apps with one installed-state query."""
    installed = host.get_fact(InstalledFlatpakApps, _sudo=False)
    for application in applications:
        if application not in installed:
            yield StringCommand(
                "flatpak install --user --noninteractive --assumeyes flathub",
                application,
            )


proton = host.data.get("proton", {})

install_mail = proton.get("mail", True)
install_bridge = proton.get("bridge", True)
install_vpn = proton.get("vpn", True)
install_pass = proton.get("pass", True)

use_flatpak = proton.get("flatpak", True)

if install_vpn:
    apt.packages(
        name="Install Proton VPN",
        packages=[
            "proton-vpn-cli",
            "proton-vpn-gnome-desktop"
        ],
    )

flatpak_apps = []

if install_mail:
    flatpak_apps.append("me.proton.Mail")

if install_bridge:
    flatpak_apps.append("ch.protonmail.protonmail-bridge")

if install_pass:
    flatpak_apps.append("me.proton.Pass")


if use_flatpak and flatpak_apps:
    apt.packages(
        name="Install Flatpak",
        packages=["flatpak"],
    )

    server.shell(
        name="Configure Flathub",
        commands=[
            "flatpak remote-add --user --if-not-exists flathub "
            "https://flathub.org/repo/flathub.flatpakrepo",
        ],
        _if=lambda: "flathub" not in command_output_text(host.get_fact(
            Command,
            command="flatpak remote-list --user --columns=name",
            _sudo=False,
        )).splitlines(),
        _sudo=False,
    )

    install_proton_flatpaks(
        name="Install missing Proton Flatpak applications",
        applications=flatpak_apps,
        _sudo=False,
    )

# Proton Drive CLI
install_drive_cli = proton.get("drive_cli", True)

if install_drive_cli:
    drive_cli_version = proton.get("drive_cli_version", "latest")
    drive_cli_platform = "linux-x64"
    version_marker = "/usr/local/share/pyinfra/proton-drive-version"

    if not isinstance(drive_cli_version, str) or not drive_cli_version.strip():
        raise ValueError(
            "proton.drive_cli_version must be a non-empty string"
        )
    drive_cli_version = drive_cli_version.strip()

    drive_cli_url = (
        f"https://proton.me/download/drive/cli/"
        f"{drive_cli_version}/{drive_cli_platform}/proton-drive"
    )

    apt.packages(
        name="Install Proton Drive CLI dependencies",
        packages=["curl", "libsecret-1-0"],
    )
    files.directory(
        name="Create Proton Drive version marker directory",
        path="/usr/local/share/pyinfra",
        user="root",
        group="root",
        mode="755",
        _sudo=True,
    )

    # The marker tracks the selected release, not just binary existence.
    installed_drive_cli_version = command_output_text(host.get_fact(
        Command,
        command=(
            "test -x /usr/local/bin/proton-drive "
            f"&& cat {version_marker} 2>/dev/null || true"
        ),
    )).strip()

    if drive_cli_version == "latest":
        release_page = "https://proton.me/download/drive/cli/index.html"
        release_query = (
            "curl -fsSL --max-time 15 " + shlex.quote(release_page)
            + " | grep -oE '/drive/cli/[0-9]+[.][0-9]+[.][0-9]+/linux-x64/proton-drive' "
            + "| sort -u | cut -d/ -f4"
        )
        resolved = command_output_text(host.get_fact(Command, command=release_query)).strip()
        if re.fullmatch(r"\d+\.\d+\.\d+", resolved):
            drive_cli_version = resolved
        else:
            logger.warning("Proton Drive CLI release lookup unavailable; leaving installation unchanged")
            drive_cli_version = installed_drive_cli_version
        drive_cli_url = (
            f"https://proton.me/download/drive/cli/"
            f"{drive_cli_version}/{drive_cli_platform}/proton-drive"
        )

    if installed_drive_cli_version != drive_cli_version:
        server.shell(
            name="Install or update Proton Drive CLI",
            commands=[
                f"curl -fsSL {shlex.quote(drive_cli_url)} -o /tmp/proton-drive",
                "install -m 0755 /tmp/proton-drive /usr/local/bin/proton-drive",
                "rm -f /tmp/proton-drive",
                f"printf '%s\\n' {shlex.quote(drive_cli_version)} > {version_marker}",
            ],
            _sudo=True,
        )
