# pylint: disable=E1101
"""
Manage basic system configuration.

Configuration:
    hostname:
        System hostname.

    timezone:
        System timezone.

    locale:
        System-wide default locale (default: en_US.UTF-8).

    editor:
        Default CLI editor (e.g. mcedit).

    visual_editor:
        Default visual editor (e.g. cosmic-editor).

    keyboard:
        System-wide keyboard layout configuration.

        Supported settings:
            layout: XKB keyboard layout (default: us).
            model: Keyboard model (default: pc105).
            variant: Keyboard variant (default: empty).
            options: Keyboard options (default: empty).

    sysctl:
        Dictionary of Linux kernel parameters.
        Parameters are applied immediately and persisted
        in /etc/sysctl.d/99-local.conf.

    udev:
        Dictionary of udev rules.
        Keys are rule filenames, values are rule contents.

    portable_preferences:
        Selected audio, Bluetooth, security, login-manager and font preferences.

    network_profiles:
        Selected persistent Ethernet/Wi-Fi profiles and DNS settings via NetworkManager.

    mounts:
        Persistent non-system data mount records, without mounting or unmounting.

    systemd_units:
        Reviewed custom system and user unit files, drop-ins and optional lifecycle state.

    systemd_settings:
        Selected journald, timesyncd, sleep, coredump and logind settings in managed drop-ins.

    supplementary_groups:
        Add these existing supplementary groups to the configured existing user.
        Never remove memberships or create accounts. Empty list disables management.

    usbguard:
        USBGuard configuration for controlling USB device access.

        USBGuard provides a default-deny security policy that allows
        only explicitly authorized USB devices. Rules can identify
        devices by vendor/product ID, serial number, device hash,
        parent hash, physical port and USB interface.

        Configuration is managed through host.data:
            enabled:
                Install and enable the USBGuard daemon.
            implicit_policy:
                Default action for devices not matching any rule
                (allow, block or reject). Defaults to block.
            present_device_policy:
                Policy applied to devices already connected when
                USBGuard starts.
            rules:
                List of USBGuard policy rules.

        Rules are persisted in /etc/usbguard/rules.conf and
        daemon settings in /etc/usbguard/usbguard-daemon.conf.
        Changes trigger a USBGuard service restart.

        Adding new USB devices:
            1. Connect the new USB device.
            2. List connected devices:
                   sudo usbguard list-devices
            3. Identify the device ID of the blocked device.
            4. Temporarily authorize the device:
                   sudo usbguard allow-device <ID>
               Or permanently authorize it:
                   sudo usbguard allow-device -p <ID>
            5. Retrieve the generated policy rules:
                   sudo usbguard list-rules
            6. Copy the corresponding allow rule into
               host.data['usbguard']['rules'] in group_data.
            7. Deploy the updated configuration using pyinfra.

        Useful commands:
            List all devices:
                sudo usbguard list-devices

            List blocked devices:
                sudo usbguard list-devices -b

            List allowed devices:
                sudo usbguard list-devices -a

            List active rules:
                sudo usbguard list-rules

            Temporarily allow a device:
                sudo usbguard allow-device <ID>

            Permanently allow a device:
                sudo usbguard allow-device -p <ID>

            Temporarily block a device:
                sudo usbguard block-device <ID>

            Permanently reject a device:
                sudo usbguard reject-device -p <ID>

            Generate initial policy from connected devices:
                sudo usbguard generate-policy

        Important:
            Permanent authorization modifies the active USBGuard
            policy, but pyinfra manages rules.conf as the source
            of truth. Always copy new rules into group_data to
            preserve them across deployments.

            Review generated rules before accepting them.
            USBGuard rules may be tied to physical USB ports
            and parent controllers.

            Ensure keyboards, mice and other essential devices
            are authorized before enabling a default-deny policy.

Target:
    Debian / Ubuntu
"""

import builtins
import json
import re
import shlex
from io import StringIO
from pathlib import Path, PurePosixPath
from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.facts.server import Command, Locales, Timezone
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed
from common import command_output_text
from helpers.editor_environment import validate as validate_editors
from helpers.failure_notifications import UNIT as NOTIFICATION_UNIT, UNIT_CONTENT as NOTIFICATION_CONTENT, configuration as notification_configuration
from helpers.network_profiles import PROFILES_QUERY, normalize as normalize_network_profiles, profile_rows, profile_query, parse_properties, create_keyfile
from helpers.portable_preferences import FILES as PREFERENCE_FILES, normalize as normalize_preferences, target_source as preference_source
from helpers.mount_config import changes as mount_changes, normalize as normalize_mounts
from helpers.crypttab_config import normalize as normalize_crypttab, key_paths as crypttab_keys
from helpers.systemd_units import normalize as normalize_units, desired_files as unit_files, reconcile as reconcile_unit
from helpers.rclone_crypt import normalize as normalize_crypt, credentials as crypt_credentials
from helpers.systemd_settings import normalize as normalize_systemd_settings, render as render_systemd_settings
from helpers.systemd_boot import normalize as normalize_boot

def configure_supplementary_groups(groups):
    """Add requested memberships to an existing account without removing others."""
    if not isinstance(groups, list) or not all(
        isinstance(group, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\$?", group)
        for group in groups
    ):
        raise ValueError("supplementary_groups must contain valid group names")
    if not groups:
        return
    username = host.data.get("username")
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\$?", username):
        raise ValueError("A valid existing username is required for supplementary_groups")
    memberships = host.get_fact(Command, command=f"id -Gn -- {shlex.quote(username)}", _sudo=False)
    if not isinstance(memberships, str) or not memberships.strip():
        raise ValueError("Cannot determine existing account group memberships")
    missing = sorted(set(groups) - set(memberships.split()))
    if not missing:
        return
    existing = host.get_fact(Command, command="getent group " + " ".join(map(shlex.quote, missing)), _sudo=False)
    if not isinstance(existing, str) or not set(missing) <= {line.split(":", 1)[0] for line in existing.splitlines()}:
        raise ValueError("Configured supplementary groups must already exist")
    server.user(
        name="Add configured supplementary group memberships",
        user=username,
        groups=missing,
        append=True,
        ensure_home=False,
        _sudo=True,
    )


configure_supplementary_groups(host.data.get("supplementary_groups", []))

def configure_systemd_settings(settings):
    """Install isolated drop-ins and restart only already-running affected daemons."""
    normalized = normalize_systemd_settings(settings)
    for family, settings_values in sorted(normalized.items()):
        if not settings_values:
            continue
        dropin_result = files.put(
            name=f"Configure systemd {family} settings",
            src=StringIO(render_systemd_settings(family, settings_values)),
            dest=f"/etc/systemd/{family}.conf.d/90-pyinfra-toolkit.conf",
            user="root", group="root", mode="0644", _sudo=True,
        )
        # Never restart logind during deployment; doing so could disrupt active sessions.
        if family in {"journald", "timesyncd"}:
            systemd.service(
                name=f"Apply changed systemd {family} settings to running daemon",
                service=f"systemd-{family}.service",
                running=None, restarted=True, _if=dropin_result.did_change, _sudo=True,
            )


configure_systemd_settings(host.data.get("systemd_settings", {}))


def configure_boot_policy(settings):
    """Stage selected existing systemd-boot policy after read-only validation."""
    desired = normalize_boot(settings)
    if not any(desired.values()):
        return
    if host.data.get("portable_preferences", {}).get("grub"):
        raise ValueError("Select either systemd-boot or GRUB policy, not both")
    script = Path("helpers/systemd_boot.py").read_text(encoding="utf-8")
    payload = json.dumps(desired)
    check = shlex.join(["/usr/bin/python3", "-c", script, "status"])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply"])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect existing systemd-boot configuration")
        return status == "needed"

    if needed():
        server.shell(name="Stage reviewed systemd-boot policy", commands=[apply], _stdin=payload, _if=needed, _sudo=True)


configure_boot_policy(host.data.get("systemd_boot", {}))

def configure_mounts(settings):
    """Preserve unrelated fstab records and never activate or remove mounts."""
    normalized = normalize_mounts(settings)
    if not normalized:
        return
    metadata = host.get_fact(File, path="/etc/fstab", _sudo=True)
    if not isinstance(metadata, dict):
        raise ValueError("Mount management requires an existing regular /etc/fstab")
    current = host.get_fact(FileContents, path="/etc/fstab", _sudo=True)
    if not isinstance(current, list):
        raise ValueError("Cannot read /etc/fstab")
    updates = mount_changes(current, normalized)
    for target in sorted(normalized):
        files.directory(name=f"Ensure data mountpoint {target}", path=target, _sudo=True)
        if target in updates:
            files.line(name=f"Manage persistent data mount {target}", path="/etc/fstab",
                       line=r"^[ \t]*[^# \t]+[ \t]+" + re.escape(target) + r"[ \t]+.*$",
                       replace=updates[target], extended_regex=True, ensure_newline=True, _sudo=True)


def configure_crypttab(settings):
    """Stage selected existing encrypted data volumes without activation."""
    desired = normalize_crypttab(settings)
    if not desired:
        return
    secrets = getattr(builtins, "secrets", {}).get("crypttab_secrets", {})
    crypttab_keys(desired, secrets)
    payload = json.dumps({"settings": desired, "secrets": {name: secrets[name] for name, entry in desired.items() if entry["keyfile"]}})
    script = Path("helpers/crypttab_config.py").read_text(encoding="utf-8")
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", "/etc/crypttab"])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", "/etc/crypttab"])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect selected LUKS data mappings")
        return status == "needed"

    if needed():
        server.shell(name="Stage reviewed LUKS data mappings", commands=[apply], _stdin=payload, _if=needed, _sudo=True)


configure_crypttab(host.data.get("crypttab", {}))
configure_mounts(host.data.get("mounts", {}))

def unit_file_update(path, desired, owner, owner_group):
    """Inspect one regular file and refuse unintended ownership or configuration takeover."""
    privileges = {"_sudo": True, **({"_sudo_user": owner} if owner != "root" else {})}
    metadata = host.get_fact(File, path=path, **privileges)
    if metadata is None:
        current = None
        mode = "0644"
    else:
        if not isinstance(metadata, dict) or metadata.get("user") != owner:
            raise ValueError("Managed systemd file must be regular and have the expected owner")
        contents = host.get_fact(FileContents, path=path, **privileges)
        if not isinstance(contents, list):
            raise ValueError("Cannot read existing systemd unit file")
        current = "\n".join(contents) + "\n"
        mode = str(metadata["mode"]).zfill(4)
        owner_group = metadata["group"]
    updated = reconcile_unit(current, desired)
    if updated is not None:
        return path, updated, owner_group, mode
    return None


def _user_unit_scope(units):
    """Validate account/home and inspect user manager availability without changing it."""
    account, group, home = (host.data.get(key) for key in ("username", "usergroup", "homedir"))
    valid_account = isinstance(account, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", account)
    valid_home = isinstance(home, str) and PurePosixPath(home).is_absolute() and ".." not in PurePosixPath(home).parts
    if not valid_account or not group or not valid_home:
        raise ValueError("User units require a valid account and absolute home")
    directory = f"{home.rstrip('/')}/.config/systemd/user"
    manager = host.get_fact(Command, command=f"systemctl --user --machine={account}@.host show-environment >/dev/null 2>&1 && printf ready || printf unavailable", _sudo=True)
    available = isinstance(manager, str) and manager.strip() == "ready"
    if not available and any(set(entry) & {"running", "enabled", "restart_on_change"} for entry in units.values()):
        raise ValueError("User systemd manager must be running to manage lifecycle")
    return account, group, directory, available


def _unit_file_updates(directory, account, group, units):
    """Resolve and preflight all selected unit/drop-in paths before writes."""
    updates = {}
    for unit, entry in sorted(units.items()):
        updates[unit] = []
        for relative, desired in unit_files(unit, entry).items():
            change = unit_file_update(f"{directory}/{relative}", desired, account, group)
            if change:
                updates[unit].append(change)
    return updates


def prepare_unit_scope(scope, units):
    """Validate paths and state requests before scheduling writes."""
    user_mode = scope == "user"
    account, group, directory, available = _user_unit_scope(units) if user_mode else (
        "root", "root", "/etc/systemd/system", True)
    updates = _unit_file_updates(directory, account, group, units)
    manager_options = {"user_mode": user_mode, "_sudo": True}
    if user_mode:
        manager_options["user_name"] = account
    return account, available, manager_options, updates# pylint: disable=E1101
"""
Manage basic system configuration.

Configuration:
    hostname:
        System hostname.

    timezone:
        System timezone.

    locale:
        System-wide default locale (default: en_US.UTF-8).

    editor:
        Default CLI editor (e.g. mcedit).

    visual_editor:
        Default visual editor (e.g. cosmic-editor).

    keyboard:
        System-wide keyboard layout configuration.

        Supported settings:
            layout: XKB keyboard layout (default: us).
            model: Keyboard model (default: pc105).
            variant: Keyboard variant (default: empty).
            options: Keyboard options (default: empty).

    sysctl:
        Dictionary of Linux kernel parameters.
        Parameters are applied immediately and persisted
        in /etc/sysctl.d/99-local.conf.

    udev:
        Dictionary of udev rules.
        Keys are rule filenames, values are rule contents.

    portable_preferences:
        Selected audio, Bluetooth, security, login-manager and font preferences.

    network_profiles:
        Selected persistent Ethernet/Wi-Fi profiles and DNS settings via NetworkManager.

    mounts:
        Persistent non-system data mount records, without mounting or unmounting.

    systemd_units:
        Reviewed custom system and user unit files, drop-ins and optional lifecycle state.

    systemd_settings:
        Selected journald, timesyncd, sleep, coredump and logind settings in managed drop-ins.

    supplementary_groups:
        Add these existing supplementary groups to the configured existing user.
        Never remove memberships or create accounts. Empty list disables management.

    usbguard:
        USBGuard configuration for controlling USB device access.

        USBGuard provides a default-deny security policy that allows
        only explicitly authorized USB devices. Rules can identify
        devices by vendor/product ID, serial number, device hash,
        parent hash, physical port and USB interface.

        Configuration is managed through host.data:
            enabled:
                Install and enable the USBGuard daemon.
            implicit_policy:
                Default action for devices not matching any rule
                (allow, block or reject). Defaults to block.
            present_device_policy:
                Policy applied to devices already connected when
                USBGuard starts.
            rules:
                List of USBGuard policy rules.

        Rules are persisted in /etc/usbguard/rules.conf and
        daemon settings in /etc/usbguard/usbguard-daemon.conf.
        Changes trigger a USBGuard service restart.

        Adding new USB devices:
            1. Connect the new USB device.
            2. List connected devices:
                   sudo usbguard list-devices
            3. Identify the device ID of the blocked device.
            4. Temporarily authorize the device:
                   sudo usbguard allow-device <ID>
               Or permanently authorize it:
                   sudo usbguard allow-device -p <ID>
            5. Retrieve the generated policy rules:
                   sudo usbguard list-rules
            6. Copy the corresponding allow rule into
               host.data['usbguard']['rules'] in group_data.
            7. Deploy the updated configuration using pyinfra.

        Useful commands:
            List all devices:
                sudo usbguard list-devices

            List blocked devices:
                sudo usbguard list-devices -b

            List allowed devices:
                sudo usbguard list-devices -a

            List active rules:
                sudo usbguard list-rules

            Temporarily allow a device:
                sudo usbguard allow-device <ID>

            Permanently allow a device:
                sudo usbguard allow-device -p <ID>

            Temporarily block a device:
                sudo usbguard block-device <ID>

            Permanently reject a device:
                sudo usbguard reject-device -p <ID>

            Generate initial policy from connected devices:
                sudo usbguard generate-policy

        Important:
            Permanent authorization modifies the active USBGuard
            policy, but pyinfra manages rules.conf as the source
            of truth. Always copy new rules into group_data to
            preserve them across deployments.

            Review generated rules before accepting them.
            USBGuard rules may be tied to physical USB ports
            and parent controllers.

            Ensure keyboards, mice and other essential devices
            are authorized before enabling a default-deny policy.

Target:
    Debian / Ubuntu
"""

import builtins
import json
import re
import shlex
from io import StringIO
from pathlib import Path, PurePosixPath
from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.facts.server import Command, Locales, Timezone
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed
from common import command_output_text
from helpers.editor_environment import validate as validate_editors
from helpers.failure_notifications import UNIT as NOTIFICATION_UNIT, UNIT_CONTENT as NOTIFICATION_CONTENT, configuration as notification_configuration
from helpers.network_profiles import PROFILES_QUERY, normalize as normalize_network_profiles, profile_rows, profile_query, parse_properties, create_keyfile
from helpers.portable_preferences import FILES as PREFERENCE_FILES, normalize as normalize_preferences, target_source as preference_source
from helpers.mount_config import changes as mount_changes, normalize as normalize_mounts
from helpers.crypttab_config import normalize as normalize_crypttab, key_paths as crypttab_keys
from helpers.systemd_units import normalize as normalize_units, desired_files as unit_files, reconcile as reconcile_unit
from helpers.rclone_crypt import normalize as normalize_crypt, credentials as crypt_credentials
from helpers.systemd_settings import normalize as normalize_systemd_settings, render as render_systemd_settings
from helpers.systemd_boot import normalize as normalize_boot

def configure_supplementary_groups(groups):
    """Add requested memberships to an existing account without removing others."""
    if not isinstance(groups, list) or not all(
        isinstance(group, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\$?", group)
        for group in groups
    ):
        raise ValueError("supplementary_groups must contain valid group names")
    if not groups:
        return
    username = host.data.get("username")
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\$?", username):
        raise ValueError("A valid existing username is required for supplementary_groups")
    memberships = host.get_fact(Command, command=f"id -Gn -- {shlex.quote(username)}", _sudo=False)
    if not isinstance(memberships, str) or not memberships.strip():
        raise ValueError("Cannot determine existing account group memberships")
    missing = sorted(set(groups) - set(memberships.split()))
    if not missing:
        return
    existing = host.get_fact(Command, command="getent group " + " ".join(map(shlex.quote, missing)), _sudo=False)
    if not isinstance(existing, str) or not set(missing) <= {line.split(":", 1)[0] for line in existing.splitlines()}:
        raise ValueError("Configured supplementary groups must already exist")
    server.user(
        name="Add configured supplementary group memberships",
        user=username,
        groups=missing,
        append=True,
        ensure_home=False,
        _sudo=True,
    )


configure_supplementary_groups(host.data.get("supplementary_groups", []))

def configure_systemd_settings(settings):
    """Install isolated drop-ins and restart only already-running affected daemons."""
    normalized = normalize_systemd_settings(settings)
    for family, settings_values in sorted(normalized.items()):
        if not settings_values:
            continue
        dropin_result = files.put(
            name=f"Configure systemd {family} settings",
            src=StringIO(render_systemd_settings(family, settings_values)),
            dest=f"/etc/systemd/{family}.conf.d/90-pyinfra-toolkit.conf",
            user="root", group="root", mode="0644", _sudo=True,
        )
        # Never restart logind during deployment; doing so could disrupt active sessions.
        if family in {"journald", "timesyncd"}:
            systemd.service(
                name=f"Apply changed systemd {family} settings to running daemon",
                service=f"systemd-{family}.service",
                running=None, restarted=True, _if=dropin_result.did_change, _sudo=True,
            )


configure_systemd_settings(host.data.get("systemd_settings", {}))


def configure_boot_policy(settings):
    """Stage selected existing systemd-boot policy after read-only validation."""
    desired = normalize_boot(settings)
    if not any(desired.values()):
        return
    if host.data.get("portable_preferences", {}).get("grub"):
        raise ValueError("Select either systemd-boot or GRUB policy, not both")
    script = Path("helpers/systemd_boot.py").read_text(encoding="utf-8")
    payload = json.dumps(desired)
    check = shlex.join(["/usr/bin/python3", "-c", script, "status"])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply"])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect existing systemd-boot configuration")
        return status == "needed"

    if needed():
        server.shell(name="Stage reviewed systemd-boot policy", commands=[apply], _stdin=payload, _if=needed, _sudo=True)


configure_boot_policy(host.data.get("systemd_boot", {}))

def configure_mounts(settings):
    """Preserve unrelated fstab records and never activate or remove mounts."""
    normalized = normalize_mounts(settings)
    if not normalized:
        return
    metadata = host.get_fact(File, path="/etc/fstab", _sudo=True)
    if not isinstance(metadata, dict):
        raise ValueError("Mount management requires an existing regular /etc/fstab")
    current = host.get_fact(FileContents, path="/etc/fstab", _sudo=True)
    if not isinstance(current, list):
        raise ValueError("Cannot read /etc/fstab")
    updates = mount_changes(current, normalized)
    for target in sorted(normalized):
        files.directory(name=f"Ensure data mountpoint {target}", path=target, _sudo=True)
        if target in updates:
            files.line(name=f"Manage persistent data mount {target}", path="/etc/fstab",
                       line=r"^[ \t]*[^# \t]+[ \t]+" + re.escape(target) + r"[ \t]+.*$",
                       replace=updates[target], extended_regex=True, ensure_newline=True, _sudo=True)


def configure_crypttab(settings):
    """Stage selected existing encrypted data volumes without activation."""
    desired = normalize_crypttab(settings)
    if not desired:
        return
    secrets = getattr(builtins, "secrets", {}).get("crypttab_secrets", {})
    crypttab_keys(desired, secrets)
    payload = json.dumps({"settings": desired, "secrets": {name: secrets[name] for name, entry in desired.items() if entry["keyfile"]}})
    script = Path("helpers/crypttab_config.py").read_text(encoding="utf-8")
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", "/etc/crypttab"])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", "/etc/crypttab"])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect selected LUKS data mappings")
        return status == "needed"

    if needed():
        server.shell(name="Stage reviewed LUKS data mappings", commands=[apply], _stdin=payload, _if=needed, _sudo=True)


configure_crypttab(host.data.get("crypttab", {}))
configure_mounts(host.data.get("mounts", {}))

def unit_file_update(path, desired, owner, owner_group):
    """Inspect one regular file and refuse unintended ownership or configuration takeover."""
    privileges = {"_sudo": True, **({"_sudo_user": owner} if owner != "root" else {})}
    metadata = host.get_fact(File, path=path, **privileges)
    if metadata is None:
        current = None
        mode = "0644"
    else:
        if not isinstance(metadata, dict) or metadata.get("user") != owner:
            raise ValueError("Managed systemd file must be regular and have the expected owner")
        contents = host.get_fact(FileContents, path=path, **privileges)
        if not isinstance(contents, list):
            raise ValueError("Cannot read existing systemd unit file")
        current = "\n".join(contents) + "\n"
        mode = str(metadata["mode"]).zfill(4)
        owner_group = metadata["group"]
    updated = reconcile_unit(current, desired)
    if updated is not None:
        return path, updated, owner_group, mode
    return None


def prepare_unit_scope(scope, units):
    """Validate paths and state requests before scheduling writes."""
    user_mode = scope == "user"
    if user_mode:
        account = host.data.get("username")
        group = host.data.get("usergroup")
        home = host.data.get("homedir")
        valid_account = isinstance(account, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", account)
        valid_home = isinstance(home, str) and PurePosixPath(home).is_absolute() and ".." not in PurePosixPath(home).parts
        if not valid_account or not group or not valid_home:
            raise ValueError("User units require a valid account and absolute home")
        directory = f"{home.rstrip('/')}/.config/systemd/user"
        manager = host.get_fact(Command, command=f"systemctl --user --machine={account}@.host show-environment >/dev/null 2>&1 && printf ready || printf unavailable", _sudo=True)
        available = isinstance(manager, str) and manager.strip() == "ready"
        if not available and any(set(entry) & {"running", "enabled", "restart_on_change"} for entry in units.values()):
            raise ValueError("User systemd manager must be running to manage lifecycle")
    else:
        account, group, directory, available = "root", "root", "/etc/systemd/system", True
    updates = {}
    for unit, entry in sorted(units.items()):
        updates[unit] = []
        for relative, desired in unit_files(unit, entry).items():
            change = unit_file_update(f"{directory}/{relative}", desired, account, group)
            if change:
                updates[unit].append(change)
    manager_options = {"user_mode": user_mode, "_sudo": True}
    if user_mode:
        manager_options["user_name"] = account
    return account, available, manager_options, updates


def configure_systemd_units(settings):
    """Manage reviewed unit files, reload on change and preserve unspecified state."""
    normalized = normalize_units(settings)
    plans = {scope: prepare_unit_scope(scope, units) for scope, units in normalized.items() if units}
    for scope, (account, available, manager_options, updates) in plans.items():
        unit_results = {}
        for unit, changes in updates.items():
            unit_results[unit] = [
                files.put(name=f"Manage {scope} systemd unit file {PurePosixPath(path).name}",
                          src=StringIO(content), dest=path, user=account, group=group, mode=mode,
                          _sudo=True, **({"_sudo_user": account} if scope == "user" else {}))
                for path, content, group, mode in changes
            ]
        changed = [item for results in unit_results.values() for item in results]
        if available and changed:
            systemd.daemon_reload(name=f"Reload {scope} systemd manager after unit changes",
                                  _if=any_changed(*changed), **manager_options)
        if not available:
            continue
        for unit, entry in normalized[scope].items():
            if "running" in entry or "enabled" in entry:
                systemd.service(name=f"Manage {scope} systemd state of {unit}", service=unit,
                                running=entry.get("running"), enabled=entry.get("enabled"), **manager_options)
            if entry.get("restart_on_change") and unit_results[unit]:
                systemd.service(name=f"Restart changed running {scope} unit {unit}", service=unit,
                                running=None, restarted=True, _if=any_changed(*unit_results[unit]), **manager_options)


def configure_failure_notifications(settings, custom_units):
    """Provision private destinations before making the notification unit available."""
    if not isinstance(settings, dict):
        raise ValueError("failure_notifications must be a mapping")
    if not settings:
        return custom_units
    secrets = getattr(builtins, "secrets", {}).get("notification_secrets", {})
    channels = notification_configuration(settings, secrets)
    units = normalize_units(custom_units)
    if NOTIFICATION_UNIT in units.get("system", {}):
        raise ValueError("Failure notification template conflicts with custom systemd units")
    script = Path("helpers/failure_notifications.py").read_text(encoding="utf-8")
    payload = json.dumps({"channels": channels, "script": script})
    check = shlex.join(["/usr/bin/python3", "-c", script, "status"])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply"])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect failure notification configuration")
        return status == "needed"

    if needed():
        server.shell(name="Configure private failure notifications", commands=[apply], _stdin=payload,
                     _if=needed, _sudo=True)
    units.setdefault("system", {})[NOTIFICATION_UNIT] = {"content": NOTIFICATION_CONTENT}
    return units


configure_systemd_units(configure_failure_notifications(
    host.data.get("failure_notifications", {}), host.data.get("systemd_units", {}),
))

def read_network_profile(command):
    """Require successful non-secret nmcli output, including an explicit empty listing."""
    output = command_output_text(host.get_fact(Command, command=command + " && printf '\\nPYINFRA_NM_OK\\n'", _sudo=True))
    if not output.rstrip().endswith("PYINFRA_NM_OK"):
        raise ValueError("Cannot read NetworkManager profiles")
    return output.rstrip().removesuffix("PYINFRA_NM_OK").rstrip("\n")


def new_network_profile(identity, entry):
    """Plan a private keyfile seed followed by a profile load, never connection up."""
    password = None
    if entry["kind"] == "wifi":
        private = getattr(builtins, "secrets", {}).get("network_secrets", {})
        record = private.get(identity, {}) if isinstance(private, dict) else {}
        password = record.get("psk") if isinstance(record, dict) else None
    payload = create_keyfile(identity, entry, password)
    profile_path = f"/etc/NetworkManager/system-connections/pyinfra-{identity}.nmconnection"
    script = Path("helpers/network_profile_seed.py").read_text(encoding="utf-8")
    status_command = shlex.join(["/usr/bin/python3", "-c", script, "status", profile_path])
    success, output = host.run_shell_command(status_command, _stdin=payload, _sudo=True, print_input=False, print_output=False)
    status = output.stdout.strip() if success else "invalid"
    if status not in {"needed", "current"}:
        raise ValueError("Cannot safely seed NetworkManager profile; review existing file privately")
    return profile_path, payload, script, status


def configure_network_profiles(settings):
    """Manage persistent profiles by UUID, preserving unrelated settings and live interfaces."""
    desired = normalize_network_profiles(settings)
    if not desired:
        return
    existing = profile_rows(read_network_profile(PROFILES_QUERY))
    plans = []
    for identity, entry in sorted(desired.items()):
        if identity not in existing:
            if not entry.get("create") or any(name == entry["name"] for _, name in existing.values()):
                raise ValueError("Network profile missing or name conflicts; explicit reviewed creation required")
            plans.append((identity, "create", new_network_profile(identity, entry)))
            continue
        if existing[identity] != (entry["kind"], entry["name"]):
            raise ValueError("Network profile UUID identity conflicts; review manually")
        wanted = entry["settings"]
        if wanted:
            actual = parse_properties(read_network_profile(profile_query(identity, tuple(sorted(wanted)))), wanted)
            modifications = [part for key, value in sorted(wanted.items()) if actual[key] != value for part in (key, value)]
            if modifications:
                plans.append((identity, "modify", modifications))
    for identity, action, details in plans:
        if action == "modify":
            server.shell(name=f"Update persistent NetworkManager profile {identity}",
                         commands=[shlex.join(["nmcli", "connection", "modify", "uuid", identity, *details])], _sudo=True)
            continue
        profile_path, payload, script, status = details
        if status == "needed":
            server.shell(name=f"Create private NetworkManager profile {identity}",
                         commands=[shlex.join(["/usr/bin/python3", "-c", script, "apply", profile_path])],
                         _stdin=payload, _sudo=True)
        server.shell(name=f"Load new NetworkManager profile {identity}",
                     commands=[shlex.join(["nmcli", "connection", "load", profile_path])], _sudo=True)


configure_network_profiles(host.data.get("network_profiles", {}))

def preference_plan(family, settings, script):
    """Inspect persistent configuration without exposing unrelated private values."""
    scope, relative, _kind = PREFERENCE_FILES[family]
    privileges = {"_sudo": True}
    if scope == "user":
        account = host.data.get("username")
        home = host.data.get("homedir")
        if not isinstance(account, str) or not account or not isinstance(home, str):
            raise ValueError("User preferences require explicit username and home")
        if not PurePosixPath(home).is_absolute() or ".." in PurePosixPath(home).parts:
            raise ValueError("User preferences require a normalized absolute home")
        target_path = f"{home.rstrip('/')}/{relative}"
        privileges["_sudo_user"] = account
    else:
        target_path = relative
    payload = json.dumps(settings, ensure_ascii=True)
    status_command = shlex.join(["/usr/bin/python3", "-c", script, "status", family, target_path])
    apply_command = shlex.join(["/usr/bin/python3", "-c", script, "apply", family, target_path])

    def needs_change():
        success, output = host.run_shell_command(status_command, _stdin=payload, print_input=False, print_output=False, **privileges)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError(f"Cannot safely inspect {family} preferences; review existing configuration privately")
        return status == "needed"

    return needs_change, apply_command, payload, privileges


def apply_preference_plan(family, plan):
    """Apply one preference plan and conditionally reload server sshd."""
    needed, command, payload, privileges = plan
    operation = server.shell(
        name=f"Configure {family} persistent preferences",
        commands=[command],
        _stdin=payload,
        _if=needed,
        **privileges,
    )
    if (
        family == "sshd"
        and host.data.get("server", {}).get("enabled", False)
        and host.data.get("server", {}).get("ssh", {}).get("enabled", False)
    ):
        server.shell(
            name="Validate OpenSSH configuration before restart",
            commands=["sshd -t"],
            _if=operation.did_change,
            _sudo=True,
        )
        server.service(
            name="Restart OpenSSH after sshd policy changes",
            service="ssh",
            running=True,
            enabled=True,
            restarted=True,
            _if=operation.did_change,
            _sudo=True,
        )


def configure_portable_preferences(settings):
    """Apply preferences only on drift; reload server sshd only after a policy change."""
    desired = normalize_preferences(settings)
    if not any(desired.values()):
        return
    script = preference_source()
    plans = []
    for family, settings_values in sorted(desired.items()):
        if settings_values and family != "mc":  # MC task also reconciles its managed skin.
            plan = preference_plan(family, settings_values, script)
            if plan[0]():
                plans.append((family, plan))
    for family, plan in plans:
        apply_preference_plan(family, plan)

def configure_rclone_crypt(settings):
    """Reconcile selected vault-backed crypt definitions after other preferences."""
    desired = normalize_crypt(settings)
    if not desired["remotes"]:
        return
    account, home = host.data.get("username"), host.data.get("homedir")
    if not isinstance(account, str) or not account or not isinstance(home, str) or not PurePosixPath(home).is_absolute() or ".." in PurePosixPath(home).parts:
        raise ValueError("Rclone crypt requires explicit account and home")
    if desired["encrypted"] and desired["config_file"] == "rclone.conf":
        if host.data.get("portable_preferences", {}).get("rclone") or host.data.get("backup", {}).get("configure_rclone"):
            raise ValueError("Encrypted crypt configuration requires a separate config_file when using plaintext provisioning")
    secrets = getattr(builtins, "secrets", {}).get("rclone_crypt_secrets", {})
    selected, master = crypt_credentials(desired, secrets)
    path = f"{home.rstrip('/')}/.config/rclone/{desired['config_file']}"
    script = Path("helpers/rclone_crypt.py").read_text(encoding="utf-8")
    payload = json.dumps({"settings": settings, "secrets": {"remotes": selected, "config_password": master}})
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", path])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", path])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, _sudo_user=account,
                                                 print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect rclone crypt configuration")
        return status == "needed"

    server.shell(name="Configure private rclone crypt remotes", commands=[apply], _stdin=payload,
                 _if=needed, _sudo=True, _sudo_user=account)


configure_portable_preferences(host.data.get("portable_preferences", {}))
configure_rclone_crypt(host.data.get("rclone_crypt", {}))

# Load configuration
hostname = host.data.get("hostname")
timezone = host.data.get("timezone")
locale = host.data.get("locale", "en_US.UTF-8")

editor = host.data.get("editor")
visual_editor = host.data.get("visual_editor", editor)

keyboard = host.data.get("keyboard", {})

# Configure hostname
if hostname:
    if (
        len(hostname) > 253
        or not re.fullmatch(
            r"(?=.{1,253}\Z)"
            r"[a-zA-Z0-9]"
            r"(?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?",
            hostname,
        )
    ):
        raise ValueError(f"Invalid hostname: {hostname}")

    server.hostname(
        name=f"Set hostname to {hostname}",
        hostname=hostname,
        _sudo=True,
    )

# Configure timezone
if timezone:
    if not re.fullmatch(
        r"[a-zA-Z0-9_+-]+(?:/[a-zA-Z0-9_+-]+)*",
        timezone,
    ):
        raise ValueError(f"Invalid timezone: {timezone}")

    current_timezone = host.get_fact(Timezone)
    timezone_aliases = {
        "Etc/UTC": "UTC",
        "Etc/GMT": "UTC",
        "GMT": "UTC",
        "UCT": "UTC",
        "Universal": "UTC",
    }

    if timezone_aliases.get(current_timezone, current_timezone) != timezone_aliases.get(
        timezone, timezone
    ):
        server.timezone(
            name=f"Set timezone to {timezone}",
            timezone=timezone,
            _sudo=True,
        )

# Configure system locale
if locale:
    if not isinstance(locale, str) or not re.fullmatch(
        r"[a-zA-Z0-9_@.-]+",
        locale,
    ):
        raise ValueError(f"Invalid locale: {locale}")

    if not locale.upper().endswith("UTF-8"):
        raise ValueError(
            f"System locale must use UTF-8 encoding: {locale}"
        )

    # Locale aliases such as C.utf8 and C.UTF-8 are equivalent. Avoid
    # scheduling locale generation when an equivalent locale is installed.
    normalized_locale = re.sub(r"[^a-z0-9]", "", locale.lower())
    installed_locales = host.get_fact(Locales)
    if not any(
        re.sub(r"[^a-z0-9]", "", installed.lower()) == normalized_locale
        for installed in installed_locales
    ):
        server.locale(
            name=f"Enable locale: {locale}",
            locale=locale,
            present=True,
            _sudo=True,
        )

    files.line(
        name=f"Set system default locale: {locale}",
        path="/etc/default/locale",
        line="^LANG=",
        replace=f'LANG="{locale}"',
        present=True,
        _sudo=True,
    )

# Configure default CLI editors
editor_settings = {name: value for name, value in {"EDITOR": editor, "VISUAL": visual_editor}.items() if value}
validate_editors(editor_settings)
if editor_settings:
    editor_script = Path("helpers/editor_environment.py").read_text(encoding="utf-8")
    editor_payload = json.dumps(editor_settings)
    editor_check = shlex.join(["/usr/bin/python3", "-c", editor_script, "status", "/etc/environment"])
    editor_apply = shlex.join(["/usr/bin/python3", "-c", editor_script, "apply", "/etc/environment"])

    def editors_needed():
        """Check the target privately, including immediately before execution."""
        success, output = host.run_shell_command(editor_check, _stdin=editor_payload, _sudo=True,
                                                 print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect default editor assignments")
        return status == "needed"

    if editors_needed():
        server.shell(name="Reconcile default editor assignments", commands=[editor_apply],
                     _stdin=editor_payload, _if=editors_needed, _sudo=True)

# Configure keyboard layout
if keyboard:
    if not isinstance(keyboard, dict):
        raise ValueError(
            "Keyboard configuration must be a dictionary"
        )

    layout = keyboard.get("layout", "us")
    model = keyboard.get("model", "pc105")
    variant = keyboard.get("variant", "")
    options = keyboard.get("options", "")

    for field, value in {
        "layout": layout,
        "model": model,
        "variant": variant,
        "options": options,
    }.items():
        if not isinstance(value, str):
            raise ValueError(
                f"Keyboard {field} must be a string"
            )

        if not re.fullmatch(
            r"[a-zA-Z0-9_,+-]*",
            value,
        ):
            raise ValueError(
                f"Invalid keyboard {field}: {value}"
            )

    if not layout:
        raise ValueError(
            "Keyboard layout cannot be empty"
        )

    keyboard_config = (
        f'XKBMODEL="{model}"\n'
        f'XKBLAYOUT="{layout}"\n'
        f'XKBVARIANT="{variant}"\n'
        f'XKBOPTIONS="{options}"\n'
        'BACKSPACE="guess"\n'
    )

    files.put(
        name=f"Configure keyboard layout: {layout}",
        src=StringIO(keyboard_config),
        dest="/etc/default/keyboard",
        user="root",
        group="root",
        mode="644",
        _sudo=True,
    )

# Configure sysctl parameters
sysctl = host.data.get("sysctl", {})

if sysctl:
    if not isinstance(sysctl, dict):
        raise ValueError(
            "Sysctl configuration must be a dictionary"
        )

    for key, value in sysctl.items():
        # Validate parameter name
        if not isinstance(key, str) or not re.fullmatch(
            r"[a-zA-Z0-9_.-]+",
            key,
        ):
            raise ValueError(
                f"Invalid sysctl parameter: {key}"
            )

        # Validate parameter value
        if isinstance(value, bool):
            raise ValueError(
                f"Invalid sysctl value for {key}: {value}"
            )

        if isinstance(value, (str, int)):
            values = [value]
        elif isinstance(value, list):
            values = value
        else:
            raise ValueError(
                f"Invalid sysctl value type for {key}: "
                f"{type(value).__name__}"
            )

        if not values:
            raise ValueError(
                f"Sysctl value cannot be empty: {key}"
            )

        for item in values:
            if (
                isinstance(item, bool)
                or not isinstance(item, (str, int))
                or not str(item)
                or "\n" in str(item)
                or "\r" in str(item)
            ):
                raise ValueError(
                    f"Invalid sysctl value for {key}: {item}"
                )

        server.sysctl(
            name=f"Configure sysctl: {key}",
            key=key,
            value=value,
            persist=True,
            persist_file="/etc/sysctl.d/99-local.conf",
            _sudo=True,
        )

# Configure udev rules
udev = host.data.get("udev", {})
udev_operations = []

if udev:
    if not isinstance(udev, dict):
        raise ValueError("udev configuration must be a dictionary")

    for filename, content in udev.items():
        if not isinstance(filename, str) or not re.fullmatch(
            r"[0-9]{2}-[a-zA-Z0-9_.-]+\.rules",
            filename,
        ):
            raise ValueError(f"Invalid udev rule filename: {filename}")

        if not isinstance(content, str):
            raise ValueError(
                f"udev rule content must be a string: {filename}"
            )

        result = files.put(
            name=f"Configure udev rules: {filename}",
            src=StringIO(content.rstrip() + "\n"),
            dest=f"/etc/udev/rules.d/{filename}",
            user="root",
            group="root",
            mode="644",
            _sudo=True,
        )

        udev_operations.append(result)

    server.shell(
        name="Reload udev rules",
        commands=["udevadm control --reload-rules"],
        _sudo=True,
        _if=any_changed(*udev_operations),
    )

# Configure USBGuard
usbguard = host.data.get("usbguard", {})

if usbguard:
    if not isinstance(usbguard, dict):
        raise ValueError("USBGuard configuration must be a dictionary")

    enabled = usbguard.get("enabled", False)

    if not isinstance(enabled, bool):
        raise ValueError("USBGuard enabled must be a boolean")

    if enabled:
        rules = usbguard.get("rules", [])
        implicit_policy = usbguard.get("implicit_policy", "block")
        present_device_policy = usbguard.get(
            "present_device_policy",
            "apply-policy",
        )

        if not isinstance(rules, list) or not rules:
            raise ValueError(
                "USBGuard requires an explicit, non-empty rules list"
            )

        if implicit_policy not in ("allow", "block", "reject"):
            raise ValueError(
                f"Invalid USBGuard implicit policy: {implicit_policy}"
            )

        if present_device_policy not in (
            "allow",
            "block",
            "reject",
            "keep",
            "apply-policy",
        ):
            raise ValueError(
                "Invalid USBGuard present device policy: "
                f"{present_device_policy}"
            )

        for rule in rules:
            if (
                not isinstance(rule, str)
                or not re.fullmatch(r"(?:allow|block|reject)(?:\s+.*)?", rule)
                or "\n" in rule
                or "\r" in rule
                or "\x00" in rule
            ):
                raise ValueError(
                    "Invalid USBGuard rule format"
                )

        # Install USBGuard
        apt.packages(
            name="Install USBGuard",
            packages=["usbguard"],
            present=True,
            _sudo=True,
        )

        # Create USBGuard configuration directory
        files.directory(
            name="Create USBGuard configuration directory",
            path="/etc/usbguard",
            present=True,
            user="root",
            group="root",
            mode="700",
            _sudo=True,
        )

        # Configure USBGuard daemon
        daemon_config = (
            "RuleFile=/etc/usbguard/rules.conf\n"
            f"ImplicitPolicyTarget={implicit_policy}\n"
            f"PresentDevicePolicy={present_device_policy}\n"
            "PresentControllerPolicy=keep\n"
            "InsertedDevicePolicy=apply-policy\n"
            "IPCAllowedUsers=root\n"
        )

        daemon_result = files.put(
            name="Configure USBGuard daemon",
            src=StringIO(daemon_config),
            dest="/etc/usbguard/usbguard-daemon.conf",
            user="root",
            group="root",
            mode="600",
            _sudo=True,
        )

        # Configure USBGuard rules
        rules_result = files.put(
            name="Configure USBGuard rules",
            src=StringIO("\n".join(rules) + "\n"),
            dest="/etc/usbguard/rules.conf",
            user="root",
            group="root",
            mode="600",
            _sudo=True,
        )

        # Operation metadata is finalized after execution. Use callbacks so
        # restart decisions reflect actual changes, not prepare-time state.
        configuration_operations = [daemon_result, rules_result]
        server.service(
            name="Enable and restart USBGuard",
            service="usbguard",
            running=True,
            enabled=True,
            restarted=True,
            _sudo=True,
            _if=any_changed(*configuration_operations),
        )
        server.service(
            name="Ensure USBGuard is enabled and running",
            service="usbguard",
            running=True,
            enabled=True,
            _sudo=True,
            _if=lambda: not any_changed(*configuration_operations)(),
        )
