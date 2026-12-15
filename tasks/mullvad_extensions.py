# pylint: disable=C0301, E0401
"""
Manage Mullvad Browser extensions and user preferences using pyinfra.

Configures the Mullvad Browser distribution directory, reconciles configured browser extensions, and installs a managed user.js file containing browser preferences.

Host configuration:

mullvad_browser_dir:
    Mullvad Browser distribution directory.
    Defaults to /usr/lib/mullvad-browser/distribution.

mullvad_profile_root:
    User profile registry directory; defaults to ~/.mullvad/mullvadbrowser.

mullvad_extensions:
    Dictionary of extensions to download and deploy. Each entry
    must contain:
        url: Download URL of the extension XPI file.
        id: Firefox extension/add-on ID used as the XPI filename.

username:
    Owner of the extensions directory and downloaded extensions.
    Defaults to root.

usergroup:
    Group owner of the extensions directory and downloaded
    extensions. Defaults to root.

Operations:

1. Initialize common host configuration if necessary.
2. Create the Mullvad Browser extensions directory.
3. Use native files.download with retries and staged promotion for configured extensions, naming each XPI file
   after its extension ID, skipping extensions already installed in the default
   Mullvad profile.
4. Deploy the managed user.js file to the distribution directory and
   reconcile a marked block in existing default profiles.

Restart Mullvad Browser after deployment for changes to take effect.
"""

import hashlib
import json
import math
from io import StringIO
from pathlib import Path
import re
import shlex
from urllib.parse import urlsplit

from pyinfra import host, logger
from pyinfra.operations import files, server
from pyinfra.operations.util import any_changed

from common import command_output, initialize
from helpers.browser_resources import normalize as normalize_resources

if not hasattr(__import__('builtins'), 'homedir'):
    initialize(host)

def configure_resources(settings, directory):
    """Privately add selected local distribution policies without touching profile data."""
    normalize_resources(settings)
    if not any(settings.values()):
        return
    target = Path(directory) / "policies.json"
    if not target.is_absolute() or ".." in target.parts:
        raise ValueError("Mullvad distribution directory must be absolute")
    script = Path("helpers/browser_resources.py").read_text(encoding="utf-8")
    payload = json.dumps(settings)
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", str(target)])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", str(target)])

    def needed():
        success, response = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        result_status = response.stdout.strip() if success else "invalid"
        if result_status not in {"current", "needed"}:
            raise ValueError("Cannot safely inspect Mullvad Browser distribution policies")
        return result_status == "needed"

    if needed():
        server.shell(name="Manage selected Mullvad Browser bookmarks and search engines", commands=[apply],
                     _stdin=payload, _sudo=True, _if=needed)


profile_dir = host.data.get("mullvad_browser_dir") or "/usr/lib/mullvad-browser/distribution"
extensions = host.data.get("mullvad_extensions", {})
if not isinstance(extensions, dict):
    raise ValueError("mullvad_extensions must be a dictionary")
extensions_dir = f"{profile_dir}/extensions"
configure_resources(host.data.get("mullvad_resources", {}), profile_dir)

user = host.data.get("username", "root")
group = host.data.get("usergroup", "root")

# Create extensions directory
files.directory(
    name="Create Mullvad Browser extensions directory",
    path=extensions_dir,
    user=user,
    group=group,
    mode="0700",
)

# Validate configuration before querying the host or scheduling downloads.
# Collect metadata locally, then inspect all installed XPIs in a single fact
# query rather than issuing two separate remote checks per extension.
extension_specs = []
for name, extension in extensions.items():
    if not isinstance(extension, dict):
        raise ValueError(f"Invalid Mullvad extension configuration: {name}")
    extension_id = extension.get("id")
    url = extension.get("url")
    if (
        not isinstance(extension_id, str)
        or not re.fullmatch(
            r"(?:[A-Za-z0-9._@+-]+|\{[0-9A-Fa-f-]{36}\})",
            extension_id,
        )
    ):
        raise ValueError(f"Invalid Mullvad extension ID: {extension_id!r}")

    try:
        parsed_url = urlsplit(url) if isinstance(url, str) else None
        valid_url = (
            parsed_url is not None
            and parsed_url.scheme == "https"
            and bool(parsed_url.hostname)
            and not parsed_url.username
            and not parsed_url.password
        )
    except ValueError:
        valid_url = False

    if not valid_url:
        raise ValueError(f"Invalid Mullvad extension URL for {name!r}")

    if any(existing_id == extension_id for _, existing_id, *_ in extension_specs):
        raise ValueError(f"Duplicate Mullvad extension ID: {extension_id!r}")

    extension_path = f"{extensions_dir}/{extension_id}.xpi"
    source_marker = f"{extension_path}.source-sha256"
    source_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    extension_specs.append(
        (name, extension_id, url, extension_path, source_marker, source_hash)
    )

# Use a single-line command and unambiguous output tokens. Avoid printf
# escaping through connector shell wrappers.
check_commands = [
    f"if test -s {shlex.quote(path)} "
    f"&& test \"$(cat {shlex.quote(marker)} 2>/dev/null)\" "
    f"= {shlex.quote(source_hash)}; then "
    f"echo {shlex.quote('CURRENT:' + extension_id)}; fi"
    for _, extension_id, _, path, marker, source_hash in extension_specs
]
current_extensions = set()
if check_commands:
    output = command_output(host, "; ".join(check_commands), _sudo=True)
    current_extensions = {
        line.strip()[len("CURRENT:"):]
        for line in output.splitlines()
        if line.strip().startswith("CURRENT:")
    }

# The browser may move distribution XPIs into the user's profile.
# Check the actual profile before staging another copy.
profile_root = host.data.get("mullvad_profile_root") or (
    f"{host.data.get('homedir', '/root').rstrip('/')}/.mullvad/mullvadbrowser"
)
profile_check = """
import configparser
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
config = configparser.ConfigParser(interpolation=None)
try:
    config.read(root / "profiles.ini", encoding="utf-8")
except (OSError, configparser.Error, UnicodeError):
    pass
profiles = []
for section in config.sections():
    if section.startswith("Install") and config.has_option(section, "Default"):
        profiles.append(root / config.get(section, "Default"))
if not profiles:
    for section in config.sections():
        if section.startswith("Profile") and config.get(section, "Default", fallback="0") == "1":
            path = Path(config.get(section, "Path", fallback=""))
            profiles.append(root / path if config.get(section, "IsRelative", fallback="1") == "1" else path)
if not profiles:
    profiles = list(root.glob("*.default-release"))
installed_sets = []
for profile in profiles:
    installed = set()
    try:
        addons = json.loads((profile / "extensions.json").read_text(encoding="utf-8")).get("addons", [])
        installed.update(
            addon["id"] for addon in addons
            if isinstance(addon, dict)
            and isinstance(addon.get("id"), str)
            and addon.get("type") == "extension"
            and not addon.get("pendingUninstall", False)
            and addon.get("location") in ("app-profile", "app-builtin", "app-system-defaults", "app-system-addons")
        )
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    for extension_id in sys.argv[2:]:
        xpi = profile / "extensions" / (extension_id + ".xpi")
        if xpi.is_file() and xpi.stat().st_size > 0:
            installed.add(extension_id)
    installed_sets.append(installed)
if installed_sets:
    for extension_id in sorted(set.intersection(*installed_sets)):
        print(extension_id)
"""
if extension_specs:
    profile_command = " ".join(
        shlex.quote(arg) for arg in [
            "python3", "-c", profile_check, profile_root,
            *(spec[1] for spec in extension_specs),
        ]
    )
    current_extensions.update(
        line.strip()
        for line in command_output(
            host, profile_command, _sudo=True, _sudo_user=user
        ).splitlines()
        if line.strip()
    )

# Only stale or missing extensions need a download. Failed downloads preserve
# the old XPI and source marker, and remain retryable on the next deployment.
for name, extension_id, url, extension_path, source_marker, source_hash in extension_specs:
    if extension_id in current_extensions:
        continue
    temporary_path = f"{extension_path}.download"
    temporary_marker = f"{source_marker}.tmp"
    download = files.download(
        name=f"Download {name}",
        src=url,
        dest=temporary_path,
        user=user,
        group=group,
        mode="0600",
        force=True,
        _sudo=True,
        _retries=3,
        _retry_delay=2,
        _timeout=300,
        _ignore_errors=True,
    )
    # Promote only a successful download. The old XPI and marker survive
    # network failures and empty responses.
    server.shell(
        name=f"Promote Mullvad extension {name}",
        commands=[
            f"test -s {shlex.quote(temporary_path)} "
            f"&& mv {shlex.quote(temporary_path)} {shlex.quote(extension_path)} "
            f"&& printf '%s\\n' {shlex.quote(source_hash)} > {shlex.quote(temporary_marker)} "
            f"&& chown {shlex.quote(f'{user}:{group}')} {shlex.quote(temporary_marker)} "
            f"&& chmod 0600 {shlex.quote(temporary_marker)} "
            f"&& mv {shlex.quote(temporary_marker)} {shlex.quote(source_marker)}"
        ],
        _sudo=True,
        _ignore_errors=True,
        _if=any_changed(download),
    )

# Prefer explicit inventory-managed preferences when present. The default
# tracked user.js remains in use for inventories without this mapping.
prefs = host.data.get("mullvad_browser_prefs")
if prefs is None:
    preference_source = "files/mullvad-user.js"
else:
    if not isinstance(prefs, dict):
        raise ValueError("mullvad_browser_prefs must be a dictionary")
    managed_prefs = {"extensions.installDistroAddons": True, **prefs}
    lines = ["// Managed Mullvad Browser user.js (pyinfra)"]
    for key, value in sorted(managed_prefs.items()):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", key):
            raise ValueError(f"Invalid Mullvad Browser preference name: {key!r}")
        if (
            not isinstance(value, (str, int, float, bool))
            or isinstance(value, float) and not math.isfinite(value)
        ):
            raise ValueError(f"Unsupported Mullvad Browser preference value: {key!r}")
        lines.append(f"user_pref({json.dumps(key)}, {json.dumps(value)});")
    preference_source = StringIO("\n".join(lines) + "\n")

files.put(
    name="Manage Mullvad Browser preferences",
    src=preference_source,
    dest=f"{profile_dir}/user.js",
    mode="600",
)


# Update only our own block in existing profiles. Never copy or replace prefs.js.
# The same read-only comparison is used for scheduling and execution.
_PROFILE_PREFS = r'''
import configparser
import os
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1])
managed = sys.argv[2]
mode = sys.argv[3]
config = configparser.ConfigParser(interpolation=None)
config.read(root / "profiles.ini", encoding="utf-8")
installs = []
defaults = []
profiles = []
for section in config.sections():
    if section.startswith("Install") and config.has_option(section, "Default"):
        installs.append(root / config.get(section, "Default"))
    elif section.startswith("Profile") and config.has_option(section, "Path"):
        path = Path(config.get(section, "Path"))
        if config.get(section, "IsRelative", fallback="1") == "1":
            path = root / path
        profiles.append(path)
        if config.get(section, "Default", fallback="0") == "1":
            defaults.append(path)
selected = set()
for candidates in (installs, defaults, profiles, list(root.glob("*.default-release")),
                   list(root.glob("*.default"))):
    selected = {path.resolve() for path in candidates if path.is_dir()}
    if selected:
        break
if len(selected) > 1:
    print("ambiguous")
    sys.exit(0)

begin = "// BEGIN PYINFRA MULLVAD PREFERENCES"
end = "// END PYINFRA MULLVAD PREFERENCES"
for profile in sorted(selected):
    target = profile / "user.js"
    if target.is_symlink():
        raise ValueError(f"Refusing symlinked user.js: {target}")
    original = target.read_bytes().decode("utf-8") if target.is_file() else ""
    lines = original.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.strip() == begin]
    ends = [i for i, line in enumerate(lines) if line.strip() == end]
    if starts or ends:
        if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
            raise ValueError(f"Malformed managed preference markers: {target}")
        unmanaged = "".join(lines[:starts[0]] + lines[ends[0] + 1:])
    else:
        unmanaged = original
    # Append our block last so the inventory wins over duplicate local keys.
    desired = unmanaged
    if managed:
        if desired and not desired.endswith("\n"):
            desired += "\n"
        desired += begin + "\n" + managed + end + "\n"
    if desired == original:
        continue
    if mode == "check":
        print("drift")
        continue
    fd, temporary = tempfile.mkstemp(prefix=".pyinfra-user.js.", dir=profile)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(desired.encode("utf-8"))
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
'''


if prefs is not None:
    # Empty mapping removes the previously managed block without touching local
    # preferences. Existing prefs.js values are not automatically reset.
    managed_content = preference_source.getvalue() if prefs else ""
    profile_args = ["python3", "-c", _PROFILE_PREFS, profile_root, managed_content]
    status = command_output(
        host, shlex.join([*profile_args, "check"]), _sudo=True, _sudo_user=user,
    ).strip()
    if status == "ambiguous":
        logger.warning("Multiple Mullvad profiles found; skipping profile preference deployment")
    elif status == "drift":
        server.shell(
            name="Reconcile managed Mullvad Browser profile preferences",
            commands=[shlex.join([*profile_args, "apply"])],
            _sudo=True,
            _sudo_user=user,
        )
