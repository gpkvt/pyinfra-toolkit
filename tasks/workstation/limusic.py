# pylint: disable=C0301
"""
Install Limusic's latest stable Linux AppImage for the configured user.

The release AppImage is self-updating. The task installs it once per stable
release, verifies the published SHA-256 digest, and installs the matching
upstream application icon and a COSMIC-discoverable desktop entry. If GitHub's
release API is unavailable or rate-limited, the existing installation is left
untouched and the update is retried on the next deployment.
"""

import base64
import json
import shlex
from io import StringIO

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import files, server
from common import command_output_text


config = host.data.get("limusic", {})

if config.get("enabled", False):
    username = host.data.get("username")
    usergroup = host.data.get("usergroup", username)
    homedir = host.data.get("homedir")

    if not username or not homedir:
        raise ValueError(
            "username and homedir must be configured for limusic"
        )

    install_dir = f"{homedir}/.local/opt/limusic"
    appimage = f"{install_dir}/limusic.AppImage"
    version_file = f"{install_dir}/.release"
    icon_dir = f"{homedir}/.local/share/icons"
    icon_file = f"{icon_dir}/limusic.png"
    applications_dir = f"{homedir}/.local/share/applications"
    desktop_file = f"{applications_dir}/limusic.desktop"

    release_lookup_script = """
import base64
import json
import sys
import urllib.error
import urllib.request

request = urllib.request.Request(
    "https://api.github.com/repos/SimoHypers/limusic/releases/latest",
    headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "pyinfra-limusic-installer",
    },
)
try:
    with urllib.request.urlopen(request, timeout=30) as response:
        release = json.load(response)
    print(base64.b64encode(json.dumps(release).encode()).decode())
except (urllib.error.HTTPError, urllib.error.URLError, KeyError, ValueError) as error:
    print(f"Limusic release lookup unavailable: {error}", file=sys.stderr)
"""
    release_command = "python3 -c " + shlex.quote(release_lookup_script)
    release_data = command_output_text(host.get_fact(Command, release_command)).strip()

    # GitHub's unauthenticated API is rate-limited. If metadata is unavailable,
    # leave the existing installation untouched and retry on the next deploy.
    release = None
    if release_data:
        try:
            decoded_release = json.loads(base64.b64decode(release_data))
        except (ValueError, TypeError):
            # Ignore malformed or unexpected fact output just like an unavailable API.
            decoded_release = None
        if isinstance(decoded_release, dict):
            release = decoded_release

    if release is not None:
        latest_tag = release["tag_name"]
        installed_state_command = (
            f"if [ -x {shlex.quote(appimage)} ] && "
            f"[ -s {shlex.quote(icon_file)} ]; then "
            f"cat {shlex.quote(version_file)} 2>/dev/null || true; fi"
        )
        installed_tag = command_output_text(
            host.get_fact(Command, installed_state_command)
        ).strip()

        files.directory(
            name="Create Limusic AppImage directory",
            path=install_dir,
            user=username,
            group=usergroup,
            mode="0755",
        )
        files.directory(
            name="Create Limusic icon directory",
            path=icon_dir,
            user=username,
            group=usergroup,
            mode="0755",
        )
        files.directory(
            name="Create user desktop applications directory",
            path=applications_dir,
            user=username,
            group=usergroup,
            mode="0755",
        )

        if latest_tag != installed_tag:
            install_script = r'''
import base64
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
import urllib.request

expected_tag, release_data, appimage_path, icon_path, version_path = sys.argv[1:]
release = json.loads(base64.b64decode(release_data))
tag = release.get("tag_name")
if tag != expected_tag:
    raise RuntimeError(
        f"Limusic release changed during deployment: {tag!r} != {expected_tag!r}"
    )

assets = [
    asset for asset in release.get("assets", [])
    if re.fullmatch(r"limusic_.+_amd64\.AppImage", asset.get("name", ""))
]
if len(assets) != 1:
    raise RuntimeError(
        f"Expected one x86_64 Limusic AppImage in {tag}, found {len(assets)}"
    )

asset = assets[0]
digest = asset.get("digest", "")
if not digest.startswith("sha256:"):
    raise RuntimeError("Limusic release does not publish an AppImage SHA-256 digest")

appimage = pathlib.Path(appimage_path)
icon = pathlib.Path(icon_path)
version = pathlib.Path(version_path)

def atomic_write(destination, data, mode):
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

appimage.parent.mkdir(parents=True, exist_ok=True)


# Download and validate every upstream artifact before replacing the
# working installation. The v2 release layout publishes 128x128.png;
# icon.png is not present in the tagged source tree.
icon_url = (
    f"https://raw.githubusercontent.com/SimoHypers/limusic/{tag}/"
    "src-tauri/icons/128x128.png"
)
request = urllib.request.Request(
    icon_url, headers={"User-Agent": "pyinfra-limusic-installer"}
)
with urllib.request.urlopen(request, timeout=30) as response:
    icon_data = response.read()
if not icon_data.startswith(b"\x89PNG\r\n\x1a\n"):
    raise RuntimeError("Downloaded Limusic icon is not a PNG image")

fd, temporary = tempfile.mkstemp(dir=appimage.parent)
try:
    hasher = hashlib.sha256()
    with os.fdopen(fd, "wb") as output:
        request = urllib.request.Request(
            asset["browser_download_url"],
            headers={"User-Agent": "pyinfra-limusic-installer"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
                output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    if hasher.hexdigest() != digest.removeprefix("sha256:"):
        raise RuntimeError("Limusic AppImage SHA-256 verification failed")
    os.chmod(temporary, 0o755)
    # Update the icon before the executable. If writing the icon fails,
    # the currently working AppImage remains untouched.
    atomic_write(icon, icon_data, 0o644)
    os.replace(temporary, appimage)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)

atomic_write(version, (tag + "\n").encode(), 0o644)
    '''
            server.shell(
                name=f"Install Limusic AppImage {latest_tag}",
                commands=[
                    "python3 -c "
                    + shlex.quote(install_script)
                    + " "
                    + " ".join(
                        shlex.quote(value)
                        for value in (latest_tag, release_data, appimage, icon_file, version_file)
                    )
                ],
                _sudo=True,
                _sudo_user=username,
                _if=lambda: command_output_text(
                    host.get_fact(Command, installed_state_command)
                ).strip() != latest_tag,
            )

        desktop_exec = (
            '"'
            + appimage.replace("\\", "\\\\").replace('"', '\\"')
            + '" %U'
        )
        desktop_entry = (
            "[Desktop Entry]\n"
            "Version=1.0\n"
            "Type=Application\n"
            "Name=Limusic\n"
            "Comment=Listen to YouTube Music\n"
            f"Exec={desktop_exec}\n"
            f"TryExec={appimage}\n"
            f"Icon={icon_file}\n"
            "Terminal=false\n"
            "Categories=AudioVideo;Audio;Player;\n"
            "StartupWMClass=limusic\n"
        )
        files.put(
            name="Create Limusic COSMIC desktop launcher",
            src=StringIO(desktop_entry),
            dest=desktop_file,
            user=username,
            group=usergroup,
            mode="0644",
        )
