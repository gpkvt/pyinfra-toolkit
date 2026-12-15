# pylint: disable=C0116
"""
Manage VSCodium extensions and user settings.

Configuration:
    vscodium:
        extensions: List of extension IDs to install.
        settings: Optional JSON-compatible user settings to merge.
        settings_path: Optional absolute path to the user settings file.

Features:
    - Detect installed extensions for the configured user.
    - Schedule installation only for missing extensions.
    - Skip already installed extensions entirely.
    - Preserve manually installed extensions.
"""

import json
import re
import runpy
import shlex
from pathlib import Path

from pyinfra import host, logger
from pyinfra.api import FactBase
from pyinfra.operations import server

from common import command_output
from helpers.editor_profiles import normalize as normalize_profiles

class VSCodiumExtensions(FactBase):
    """
    Return installed VSCodium extension IDs.
    """

    # pyinfra binds custom fact arguments using the fact's command signature.
    def command(self, target_user):  # pylint: disable=arguments-differ
        return (
            f"sudo -H -u {shlex.quote(target_user)} -- "
            "sh -lc 'codium --list-extensions'"
        )

    def process(self, output):
        installed = set()

        for line in output:
            installed_id = line.strip().lower()

            if not installed_id:
                continue

            installed_id = installed_id.split("@", 1)[0]
            installed.add(installed_id)

        return installed

def configure_profiles(profile_config, account, user_home, directory=None):
    """Privately compare selected named/default profile resources and apply only drift."""
    normalize_profiles(profile_config)
    if any(entry.get("extensions") for entry in profile_config.get("profiles", {}).values()):
        profile_repo_root = Path(__file__).resolve().parents[1]
        profile_helper = runpy.run_path(str(profile_repo_root / "scripts/sync_common.py"))
        profile_local_ids = profile_helper["repository_extension_ids"](profile_repo_root)
        profile_config = {**profile_config, "profiles": {
            name: {**entry, "extensions": [
                identifier for identifier in entry["extensions"] if identifier.lower() not in profile_local_ids
            ]} if "extensions" in entry else entry
            for name, entry in profile_config["profiles"].items()
        }}
    if not any(profile_config.values()):
        return
    target = directory or (f"{user_home}/.config/VSCodium/User" if user_home else None)
    if not isinstance(target, str) or not Path(target).is_absolute() or ".." in Path(target).parts:
        raise ValueError("VSCodium profile resources require an absolute user directory")
    script = (Path(__file__).resolve().parents[1] / "helpers/editor_profiles.py").read_text(encoding="utf-8")
    payload = json.dumps(profile_config, allow_nan=False)
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", target])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", target])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, _sudo_user=account,
                                                 print_input=False, print_output=False)
        result_status = output.stdout.strip() if success else "invalid"
        if result_status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect VSCodium profile resources")
        return result_status == "needed"

    if needed():
        server.shell(name="Manage selected VSCodium profile resources", commands=[apply], _stdin=payload,
                     _sudo=True, _sudo_user=account, _if=needed)


# Load configuration
vscodium_config = host.data.get("vscodium", {})

if not isinstance(vscodium_config, dict):
    raise ValueError(
        "vscodium configuration must be a dictionary"
    )

if vscodium_config:
    username = host.data.get("username")

    if not username:
        raise ValueError(
            "username must be configured for VSCodium"
        )

    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", username):
        raise ValueError(
            f"Invalid VSCodium username: {username}"
        )

    profile_settings = {key: vscodium_config[key] for key in ("keybindings", "snippets", "profiles", "create_profiles") if key in vscodium_config}
    configure_profiles(profile_settings, username, host.data.get("homedir"), vscodium_config.get("profile_user_dir"))

    extension_list = vscodium_config.get("extensions", [])

    if not isinstance(extension_list, list):
        raise ValueError(
            "VSCodium extensions must be a list"
        )

    # Validate extension IDs
    for extension_id in extension_list:
        if not isinstance(extension_id, str) or not re.fullmatch(
            r"[a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]+"
            r"(?:@[a-zA-Z0-9.+_-]+)?",
            extension_id,
        ):
            raise ValueError(
                f"Invalid VSCodium extension ID: {extension_id}"
            )

    # Remove duplicate entries
    extension_list = list(dict.fromkeys(extension_list))
    if extension_list:
        repo_root = Path(__file__).resolve().parents[1]
        helper = runpy.run_path(str(repo_root / "scripts/sync_common.py"))
        local_ids = helper["repository_extension_ids"](repo_root)
        excluded = sorted({item.split("@", 1)[0].lower() for item in extension_list}
                          & local_ids)
        for identifier in excluded:
            logger.warning("Skipping repository-owned extension %s; install from the repository", identifier)
        extension_list = [item for item in extension_list
                          if item.split("@", 1)[0].lower() not in local_ids]

    # Avoid querying the target when there is nothing configured to install.
    if extension_list:
        installed_extensions = host.get_fact(
            VSCodiumExtensions,
            target_user=username,
        )

        # Schedule installation only for missing extensions.
        for extension_id in extension_list:
            normalized_id = extension_id.split("@", 1)[0].lower()

            if normalized_id in installed_extensions:
                continue

            server.shell(
                name=f"Install VSCodium extension: {extension_id}",
                commands=[
                    (
                        "codium --install-extension "
                        f"{shlex.quote(extension_id)}"
                    )
                ],
                _sudo=True,
                _sudo_user=username,
            )


    settings = vscodium_config.get("settings", {})
    if not isinstance(settings, dict) or not all(isinstance(key, str) for key in settings):
        raise ValueError("VSCodium settings must be a dictionary with string keys")
    if settings:
        home = host.data.get("homedir")
        path = vscodium_config.get("settings_path") or (
            f"{home}/.config/VSCodium/User/settings.json" if home else None
        )
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise ValueError("VSCodium requires an absolute settings path or homedir")
        # Use the same parser and reconciliation code on the target, without
        # fetching or printing private existing settings. No remote writes in check mode.
        scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
        shared = (scripts_dir / "sync_common.py").read_text(encoding="utf-8")
        utility = (scripts_dir / "sync-vscodium.py").read_text(encoding="utf-8")
        source = (
            "import sys, types\n"
            "module = types.ModuleType('sync_common')\n"
            "sys.modules[module.__name__] = module\n"
            f"exec({shared!r}, module.__dict__)\n"
            f"exec({utility!r})\n"
        )
        args = ["python3", "-c", source, "--settings-file", path,
                "--desired", json.dumps(settings, allow_nan=False), "--reconcile"]
        status = command_output(
            host, shlex.join([*args, "check"]), _sudo=True, _sudo_user=username,
        ).strip()
        if status not in ("drift", "unchanged"):
            raise RuntimeError("Unable to determine VSCodium settings state")
        if status == "drift":
            server.shell(
                name="Merge managed VSCodium user settings",
                commands=[shlex.join([*args, "apply"])],
                _sudo=True, _sudo_user=username,
            )
