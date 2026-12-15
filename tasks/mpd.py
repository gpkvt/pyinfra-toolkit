"""Install the opt-in MPD system daemon and/or terminal clients.

Configuration:
    mpd.server.enabled: Install and manage the system daemon (default False).
    mpd.server.mode: "system" (ALSA, default) or "user" (desktop PipeWire).
    mpd.server.music_directory: Existing readable music library (absolute path).
    mpd.server.manage_acl: Opt-in read/traverse ACLs and inheritance (default False).
    mpd.server.bind_address: Explicit IP address (default 127.0.0.1).
    mpd.server.port: TCP control port (default 6600).
    mpd.server.alsa_device: ALSA playback device (default "default").
    mpd.client.enabled: Install mpc and ncmpcpp (default False).

Clients control playback on the server; no audio streaming or firewall changes
are configured. Restrict remote access to a trusted LAN or VPN.
"""

import hashlib
import ipaddress
import posixpath
import shlex
from functools import lru_cache
from io import StringIO

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed

from common import command_output_text, deployment_uid
from tasks.config_preflight import mpd_mapping_errors


ACL_HELPER = "/usr/local/lib/pyinfra-mpd/library-acl.py"
SCAN_DIRECTORY = "/var/lib/pyinfra-mpd"
SCAN_MARKER = f"{SCAN_DIRECTORY}/library.scan"
USER_MODE_MARKER = "/etc/pyinfra-mpd-user-mode"
USER_UNIT = "pyinfra-mpd.service"
PIPEWIRE_PLUGIN_CHECK = "LC_ALL=C /usr/bin/mpd --version | awk '/^Output plugins:/{p=1; next} /^[^[:space:]]/{p=0} p{print}' | grep -qw pipewire"


SOCKET_DRIFT = (
    "if systemctl is-active --quiet mpd.service && "
    "! systemctl is-active --quiet mpd.socket; then echo yes; fi"
)


def safe_value(value, key):
    """Reject values that could break MPD's quoted configuration syntax."""
    if (not isinstance(value, str) or not value or not value.isprintable()
            or '"' in value or "\\" in value):
        raise ValueError(f"mpd.server.{key} must be a non-empty, safe string")
    return value


def server_settings(config):
    """Validate settings before preparing any operations."""
    mode = config.get("mode", "system")
    if mode not in ("system", "user"):
        raise ValueError("mpd.server.mode must be system or user")
    default_music = "/var/lib/mpd/music"
    if mode == "user":
        home = safe_value(host.data.get("homedir"), "homedir")
        if not posixpath.isabs(home) or posixpath.normpath(home) == "/":
            raise ValueError("mpd.server.homedir must be an absolute non-root path")
        default_music = posixpath.join(home, "Music")
    music_directory = safe_value(config.get("music_directory", default_music), "music_directory")
    if not posixpath.isabs(music_directory):
        raise ValueError("mpd.server.music_directory must be an absolute path")
    manage_acl = config.get("manage_acl", False)
    if mode == "system" and manage_acl and (posixpath.normpath(music_directory) in ("/", "//")
                       or music_directory.startswith("//") or ".." in music_directory.split("/")):
        raise ValueError("mpd.server.music_directory must be a non-root absolute path without '..' for ACL management")
    bind_address = config.get("bind_address", "127.0.0.1")
    try:
        if not isinstance(bind_address, str) or "%" in bind_address:
            raise ValueError
        address = ipaddress.ip_address(bind_address)
        if address.is_unspecified or address.is_multicast:
            raise ValueError
    except ValueError as error:
        raise ValueError("mpd.server.bind_address must be a specific unicast IP address") from error
    port = config.get("port", 6600)
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("mpd.server.port must be an integer from 1 to 65535")
    return {
        "mode": mode,
        "music_directory": music_directory,
        "manage_acl": manage_acl if mode == "system" else False,
        "bind_address": str(address),
        "port": port,
        "socket_address": f"[{address}]:{port}" if address.version == 6 else f"{address}:{port}",
        "alsa_device": safe_value(config.get("alsa_device", "default"), "alsa_device"),
    }


def checked_read(command, description):
    """Execute a read-only target command and report failures explicitly."""
    success, output = host.run_shell_command(
        command, _sudo=True, print_input=False, print_output=False,
    )
    if not success:
        raise ValueError(f"{description}: {output.stderr.strip()}")
    return output.stdout.strip()


def status_needs_change(command, description):
    """Check current target state at execution time; never confuse errors with no-op."""
    result = checked_read(command, description)
    if result not in ("needed", "current"):
        raise ValueError(f"{description}: unexpected status")
    return result == "needed"


def prepare_library(settings):
    """Install optional ACL tooling and return runtime restart/rescan conditions."""
    directory = shlex.quote(settings["music_directory"])
    scan_key = hashlib.sha256(settings["music_directory"].encode("utf-8")).hexdigest()
    files.directory(
        name="Create MPD scan state directory", path=SCAN_DIRECTORY,
        user="root", group="root", mode="0700", _sudo=True,
    )
    acl_changed = any_changed()
    if settings["manage_acl"]:
        files.put(
            name="Install MPD library ACL helper",
            src="helpers/mpd_acl.py", dest=ACL_HELPER,
            user="root", group="root", mode="0644", _sudo=True,
        )
        check = f"python3 {ACL_HELPER} check {directory}"
        acl_operation = server.shell(
            name="Reconcile MPD library permissions",
            commands=[f"rm -f -- {SCAN_MARKER} && python3 {ACL_HELPER} apply {directory}"],
            _sudo=True,
            _if=lambda: status_needs_change(check, "Cannot inspect MPD library ACLs"),
        )
        acl_changed = any_changed(acl_operation)

    @lru_cache(maxsize=1)
    def scan_pending():
        """Check access as the service account and remember one fresh scan decision."""
        command = (
            "if ! runuser -u mpd -- sh -c 'test -d \"$1\" && test -r \"$1\" && test -x \"$1\"' sh "
            f"{directory}; then echo 'MPD library is not readable/traversable by mpd' >&2; exit 1; fi; "
            f"if test -f {SCAN_MARKER} && test \"$(cat {SCAN_MARKER})\" = {scan_key} "
            "&& test -s /var/lib/mpd/tag_cache; then echo current; else echo needed; fi"
        )
        return status_needs_change(command, "Cannot access MPD music directory")

    def needs_permission_restart():
        """Restart watchers after ACL changes or an interrupted managed library setup."""
        return settings["manage_acl"] and (acl_changed() or scan_pending())

    def schedule_rescan():
        """Wait for indexing; retain pending state if the command fails."""
        command = shlex.join([
            "mpc", "--host", settings["bind_address"], "--port", str(settings["port"]), "rescan", "--wait",
        ])
        server.shell(
            name="Rescan MPD music library",
            commands=[
                f"umask 077; rm -f -- {SCAN_MARKER} && {command} "
                f"&& printf '%s\\n' {scan_key} > {SCAN_MARKER}",
            ],
            _sudo=True,
            _if=lambda: scan_pending() or acl_changed(),
        )

    return needs_permission_restart, schedule_rescan


def deploy_server(settings):
    """Keep the package's socket activation and daemon listener in agreement."""
    checked_read(
        f"test ! -e {USER_MODE_MARKER} && test ! -L {USER_MODE_MARKER}",
        "Desktop MPD is configured; stop its user service and follow the documented rollback before selecting system mode",
    )
    # Install the listener override before APT can start the packaged socket.
    listener = files.template(
        name="Configure MPD systemd socket listener",
        src="templates/mpd/socket.conf.j2",
        dest="/etc/systemd/system/mpd.socket.d/99-pyinfra.conf",
        socket_address=settings["socket_address"],
        user="root", group="root", mode="0644", _sudo=True,
    )
    configuration = files.template(
        name="Configure MPD server",
        src="templates/mpd/mpd.conf.j2", dest="/etc/pyinfra-mpd.conf",
        user="root", group="root", mode="0644", _sudo=True,
        music_directory=settings["music_directory"], bind_address=settings["bind_address"],
        port=settings["port"], alsa_device=settings["alsa_device"],
    )
    environment = files.template(
        name="Select managed MPD configuration",
        src="templates/mpd/mpd.env.j2", dest="/etc/default/pyinfra-mpd",
        user="root", group="root", mode="0644", _sudo=True,
    )
    service_override = files.template(
        name="Use managed configuration in the packaged MPD service",
        src="templates/mpd/service.conf.j2",
        dest="/etc/systemd/system/mpd.service.d/99-pyinfra.conf",
        user="root", group="root", mode="0644", _sudo=True,
    )
    server.shell(
        name="Reload changed MPD unit definitions",
        commands=["systemctl daemon-reload"], _sudo=True,
        _if=any_changed(listener, service_override),
    )
    packages = ["mpd", "mpc"]
    if settings["manage_acl"]:
        packages.append("python3")
    apt.packages(name="Install MPD server", packages=packages, no_recommends=True, _sudo=True)
    needs_permission_restart, schedule_rescan = prepare_library(settings)

    listener_changed = any_changed(listener)
    configuration_changed = any_changed(configuration, environment, service_override)

    def needs_service_stop():
        """Release listeners held by MPD before (re)starting its socket."""
        return listener_changed() or command_output_text(
            host.get_fact(Command, command=SOCKET_DRIFT)
        ).strip() == "yes"

    # Stop activation first so new requests cannot restart MPD during rebinding.
    systemd.service(
        name="Stop old MPD socket listener", service="mpd.socket",
        running=False, _sudo=True, _if=listener_changed,
    )
    systemd.service(
        name="Release MPD listener before rebinding", service="mpd.service",
        running=False, _sudo=True, _if=needs_service_stop,
    )
    systemd.service(
        name="Enable and start MPD socket", service="mpd.socket",
        enabled=True, running=True, _sudo=True,
    )
    systemd.service(
        name="Restart MPD after configuration or library access changes", service="mpd.service",
        restarted=True, _sudo=True,
        _if=lambda: not listener_changed() and (configuration_changed() or needs_permission_restart()),
    )
    systemd.service(
        name="Enable and start MPD server", service="mpd.service",
        enabled=True, running=True, _sudo=True,
    )
    schedule_rescan()


def user_command(uid, gid, *args):
    """Drop privileges without opening a PAM session, then use the existing user bus."""
    return shlex.join([
        "setpriv", f"--reuid={uid}", f"--regid={gid}", "--init-groups",
        "--reset-env", "--no-new-privs", "env",
        f"XDG_RUNTIME_DIR=/run/user/{uid}",
        f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus", *args,
    ])


def user_context(settings):
    """Validate the target session and refuse to take over unrelated MPD services."""
    username = host.data.get("username")
    home = posixpath.normpath(host.data["homedir"])
    if not isinstance(username, str) or not username or username.startswith("-"):
        raise ValueError("Desktop MPD requires a configured non-root username")
    uid = deployment_uid(host, username)
    if not uid.isdigit() or int(uid) == 0:
        raise ValueError("Desktop MPD requires an existing non-root user")
    gid = command_output_text(host.get_fact(Command, command=f"id -g {shlex.quote(username)}", _sudo=False)).strip()
    if not gid.isdigit():
        raise ValueError("Desktop MPD requires an existing primary group")
    control = user_command(uid, gid, "systemctl", "--user")
    home_check = user_command(
        uid, gid, "sh", "-c",
        'test "$HOME" = "$1" && test -d "$2" && test -r "$2" && test -x "$2"',
        "sh", home, settings["music_directory"],
    )
    checked_read(
        f"{home_check} || {{ echo 'Configured home or music directory is not accessible to the desktop user' >&2; exit 1; }}; "
        f"{control} show-environment >/dev/null && test -S /run/user/{uid}/pipewire-0",
        "Desktop MPD requires the configured user's active systemd/PipeWire session",
    )
    # Use a distinct user unit, never stop or overwrite a separately configured MPD.
    checked_read(
        f"if {control} is-active --quiet mpd.service mpd.socket || "
        f"{control} is-enabled --quiet mpd.service mpd.socket; then "
        "echo 'An independent user MPD service/socket is active or enabled' >&2; exit 1; fi; "
        "systemctl show-environment >/dev/null",
        "Cannot safely select desktop MPD",
    )
    quoted_user = shlex.quote(username)
    checked_read(
        f"if test -e {USER_MODE_MARKER}; then "
        f"test \"$(cat {USER_MODE_MARKER})\" = {quoted_user} || "
        "{ echo 'Desktop MPD belongs to a different configured user' >&2; exit 1; }; "
        "elif systemctl is-active --quiet mpd.service mpd.socket || "
        "systemctl is-enabled --quiet mpd.service mpd.socket; then "
        "grep -Fxq 'MPDCONF=/etc/pyinfra-mpd.conf' /etc/default/pyinfra-mpd && "
        "grep -Fxq 'EnvironmentFile=/etc/default/pyinfra-mpd' "
        "/etc/systemd/system/mpd.service.d/99-pyinfra.conf && "
        "grep -Fxq '# Managed by pyinfra-toolkit.' /etc/pyinfra-mpd.conf || "
        "{ echo 'Refusing to stop unmanaged system MPD' >&2; exit 1; }; fi; "
        "if test -x /usr/bin/mpd; then " + PIPEWIRE_PLUGIN_CHECK +
        " || { echo 'Installed MPD has no native PipeWire output plugin' >&2; exit 1; }; fi",
        "Cannot migrate MPD to the desktop session",
    )
    # Refuse pre-existing unrelated files even though these paths are deliberately distinct.
    config = f"{home}/.config/pyinfra-mpd/mpd.conf"
    unit = f"{home}/.config/systemd/user/{USER_UNIT}"
    ownership_check = user_command(
        uid, gid, "sh", "-c",
        'for path do if test -e "$path" || test -L "$path"; then '
        'test -f "$path" && test ! -L "$path" && grep -Fxq "# Managed by pyinfra-toolkit." "$path" || exit 1; '
        'fi; done',
        "sh", config, unit,
    )
    checked_read(
        f"{ownership_check} && {{ if {control} cat {USER_UNIT} >/dev/null 2>&1; then "
        f"fragment=$({control} show -p FragmentPath --value {USER_UNIT}) && "
        f"test \"$fragment\" = {shlex.quote(unit)}; fi; }}",
        "Refusing to overwrite an unmanaged desktop MPD file or unit",
    )
    return username, uid, gid, home


def stop_system_for_desktop(username, control):
    """Prevent packaged system socket activation, including during first APT installation."""
    guards = []
    for unit in ("mpd.socket", "mpd.service"):
        guards.append(files.template(
            name=f"Guard system {unit} while desktop MPD is selected",
            src="templates/mpd/desktop-guard.conf.j2",
            dest=f"/etc/systemd/system/{unit}.d/98-pyinfra-desktop.conf",
            user="root", group="root", mode="0644", _sudo=True,
        ))
    marker = files.put(
        name="Record desktop MPD selection", src=StringIO(username + "\n"),
        dest=USER_MODE_MARKER, user="root", group="root", mode="0644", _sudo=True,
    )
    def guards_need_reload():
        if any_changed(*guards, marker)():
            return True
        value = checked_read("systemctl show -p NeedDaemonReload --value mpd.socket mpd.service",
                             "Cannot inspect MPD system activation guards")
        if any(item not in ("yes", "no") for item in value.split()):
            raise ValueError("Unexpected MPD system daemon-reload status")
        return "yes" in value.split()

    # The guard is in place before package scripts can activate the system daemon.
    server.shell(
        name="Reload MPD system activation guards",
        commands=["systemctl daemon-reload"], _sudo=True, _if=guards_need_reload,
    )
    apt.packages(name="Install desktop MPD and control client", packages=["mpd", "mpc"],
                 no_recommends=True, _sudo=True)

    def verify_plugin():
        checked_read(PIPEWIRE_PLUGIN_CHECK, "Installed MPD does not support native PipeWire")
        checked_read(
            f"if {control} is-active --quiet mpd.service mpd.socket || "
            f"{control} is-enabled --quiet mpd.service mpd.socket; then "
            "echo 'An independent user MPD service/socket is active or enabled' >&2; exit 1; fi",
            "Cannot safely activate desktop MPD",
        )
        return True

    # Check before stopping existing playback. Both units remain installed; data is untouched.
    systemd.service(
        name="Disable system MPD socket for desktop mode", service="mpd.socket",
        running=False, enabled=False, _sudo=True, _if=verify_plugin,
    )
    systemd.service(
        name="Disable system MPD daemon for desktop mode", service="mpd.service",
        running=False, enabled=False, _sudo=True,
    )


def deploy_user_server(settings):
    """Use native PipeWire in the configured user's systemd session."""
    username, uid, gid, home = user_context(settings)
    control = user_command(uid, gid, "systemctl", "--user")
    state = f"{home}/.local/state/pyinfra-mpd"
    config_path = f"{home}/.config/pyinfra-mpd/mpd.conf"
    unit_path = f"{home}/.config/systemd/user/{USER_UNIT}"
    user_args = {"_sudo": True, "_sudo_user": username}
    for path in (f"{home}/.config/pyinfra-mpd", state, f"{state}/playlists"):
        files.directory(name=f"Create desktop MPD directory {posixpath.basename(path)}",
                        path=path, mode="0700", **user_args)
    files.template(
        name="Configure desktop MPD with PipeWire", src="templates/mpd/user-mpd.conf.j2",
        dest=config_path, mode="0600", state_directory=state,
        music_directory=settings["music_directory"], bind_address=settings["bind_address"],
        port=settings["port"], **user_args,
    )
    unit = files.template(
        name="Install desktop MPD user service", src="templates/mpd/user.service.j2",
        dest=unit_path, mode="0644", **user_args,
    )
    stop_system_for_desktop(username, control)

    def needs_reload():
        if any_changed(unit)():
            return True
        value = checked_read(f"{control} show -p NeedDaemonReload --value {USER_UNIT}",
                             "Cannot inspect desktop MPD user unit")
        if value not in ("yes", "no"):
            raise ValueError("Unexpected desktop MPD daemon-reload status")
        return value == "yes"

    def unit_status(property_name, desired, allowed):
        fragment = checked_read(f"{control} show -p FragmentPath --value {USER_UNIT}",
                                "Cannot locate desktop MPD user unit")
        if fragment != unit_path:
            raise ValueError("Desktop MPD service is not loaded from the managed user unit")
        value = checked_read(f"{control} show -p {property_name} --value {USER_UNIT}",
                             "Cannot inspect desktop MPD service")
        if value not in allowed:
            raise ValueError(f"Unexpected desktop MPD {property_name}: {value}")
        return value != desired

    server.shell(name="Reload desktop MPD user unit", commands=[f"{control} daemon-reload"],
                 _sudo=True, _if=needs_reload)
    server.shell(
        name="Enable desktop MPD", commands=[f"{control} enable {USER_UNIT}"], _sudo=True,
        _if=lambda: unit_status("UnitFileState", "enabled", ("enabled", "disabled", "enabled-runtime")),
    )
    schedule_user_restart(uid, gid, state, config_path, unit_path)
    server.shell(
        name="Start desktop MPD", commands=[f"{control} start {USER_UNIT}"], _sudo=True,
        _if=lambda: unit_status("ActiveState", "active", ("active", "inactive", "failed")),
    )
    schedule_user_rescan(settings, uid, gid, state)


def schedule_user_restart(uid, gid, state, config_path, unit_path):
    """Retry a failed config activation without restarting an unchanged daemon."""
    digest = f"digest=$(sha256sum -- {shlex.quote(config_path)} {shlex.quote(unit_path)}) || exit 1; "
    marker = shlex.quote(f"{state}/service.config.sha256")
    check = user_command(
        uid, gid, "sh", "-c",
        digest + f"if test -f {marker} && test \"$(cat {marker})\" = \"$digest\"; "
        "then echo current; else echo needed; fi",
    )
    activate = user_command(
        uid, gid, "sh", "-c",
        digest + f"umask 077; systemctl --user restart {USER_UNIT} "
        f"&& printf '%s\\n' \"$digest\" > {marker}",
    )
    server.shell(
        name="Restart desktop MPD after changes", commands=[activate], _sudo=True,
        _if=lambda: status_needs_change(check, "Cannot inspect applied desktop MPD configuration"),
    )


def schedule_user_rescan(settings, uid, gid, state):
    """Index the private user database once per music path or missing scan state."""
    key = hashlib.sha256(settings["music_directory"].encode("utf-8")).hexdigest()
    marker = shlex.quote(f"{state}/library.scan")
    database = shlex.quote(f"{state}/tag_cache")
    check = user_command(
        uid, gid, "sh", "-c",
        f"if test -s {database} && test -f {marker} && "
        f"test \"$(cat {marker})\" = {key}; then echo current; else echo needed; fi",
    )
    mpc = shlex.join(["mpc", "--host", settings["bind_address"], "--port",
                      str(settings["port"]), "rescan", "--wait"])
    scan = user_command(
        uid, gid, "sh", "-c",
        f"umask 077; rm -f -- {marker} && {mpc} && printf '%s\\n' {key} > {marker}",
    )
    server.shell(
        name="Rescan desktop MPD music library", commands=[scan], _sudo=True,
        _if=lambda: status_needs_change(check, "Cannot inspect desktop MPD scan state"),
    )


mpd_config = host.data.get("mpd", {})
if errors := mpd_mapping_errors(mpd_config):
    raise ValueError("; ".join(errors))
server_enabled = mpd_config.get("server", {}).get("enabled", False)
if server_enabled:
    selected_settings = server_settings(mpd_config["server"])
    if selected_settings["mode"] == "user":
        deploy_user_server(selected_settings)
    else:
        deploy_server(selected_settings)
if mpd_config.get("client", {}).get("enabled", False):
    apt.packages(
        name="Install MPD clients", packages=["ncmpcpp"] if server_enabled else ["mpc", "ncmpcpp"],
        no_recommends=True, _sudo=True,
    )
