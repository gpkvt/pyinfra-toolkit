"""Shared settings and read-only Samba and MPD saved configuration comparisons."""

import configparser
import grp
import ipaddress
import json
import hashlib
import os
from pathlib import Path
import posixpath
import re
import stat

from helpers.storage_drift import regular_bytes
from helpers.samba_session import packages as samba_packages, settings as samba_network_settings


def samba_settings(config):
    """Validate the same public settings as the on-demand deployment."""
    upload_path = config.get("upload", {}).get("path", "/srv/samba/upload")
    download_path = config.get("download", {}).get("path", "/srv/samba/download")
    networks = config.get("allowed_networks", [])
    idle_timeout = config.get("idle_timeout", 1800)
    interface = config.get("interface", "lo")

    if (
        not isinstance(idle_timeout, int)
        or isinstance(idle_timeout, bool)
        or idle_timeout < 0
    ):
        raise ValueError("samba.idle_timeout must be a non-negative integer")
    if not isinstance(interface, str) or not interface or not all(
        character.isalnum() or character in "_.:-" for character in interface
    ):
        raise ValueError("samba.interface must be a valid Linux interface name")
    for label, path in (("upload", upload_path), ("download", download_path)):
        if not isinstance(path, str) or not os.path.isabs(path):
            raise ValueError(f"samba.{label}.path must be an absolute path")
    if upload_path == download_path:
        raise ValueError("Samba upload and download paths must be different")
    if not isinstance(networks, list) or not networks:
        raise ValueError("samba.allowed_networks must contain at least one LAN/VPN CIDR")
    try:
        networks = [str(ipaddress.ip_network(value, strict=False)) for value in networks]
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid samba.allowed_networks entry: {error}") from error

    samba_network_settings(config, networks, idle_timeout, interface)
    return upload_path, download_path, networks, idle_timeout, interface


def safe_value(value, key):
    """Reject values that could break MPD's quoted configuration syntax."""
    if (not isinstance(value, str) or not value or not value.isprintable()
            or '"' in value or "\\" in value):
        raise ValueError(f"mpd.server.{key} must be a non-empty, safe string")
    return value


def mpd_settings(config, home):
    """Validate settings before preparing any operations."""
    mode = config.get("mode", "system")
    if mode not in ("system", "user"):
        raise ValueError("mpd.server.mode must be system or user")
    default_music = "/var/lib/mpd/music"
    if mode == "user":
        home = safe_value(home, "homedir")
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


def samba_current(config, root):
    """Compare selected share security, network policy and idle timeout, not live service state."""
    if not isinstance(config, dict) or config.get("enabled") is not True:
        return None
    if not all(isinstance(config.get(role, {}), dict) for role in ("upload", "download")):
        return None
    if not all(isinstance(config.get(key, ""), str) for key in ("workgroup", "server_string")):
        return None
    upload, download, networks, timeout, interface = samba_settings(config)
    policy = samba_network_settings(config, networks, timeout, interface)
    expected = {
        "global": {"workgroup": config.get("workgroup", "WORKGROUP"),
                   "server string": config.get("server_string", "On-demand file exchange"),
                   "server role": "standalone server", "security": "user", "map to guest": "Bad User",
                   "server min protocol": "SMB2", "disable netbios": "yes", "smb ports": "445",
                   "load printers": "no", "printing": "bsd", "printcap name": "/dev/null",
                   "disable spoolss": "yes", "interfaces": f"lo {interface}", "bind interfaces only": "yes"},
        "Upload": {"path": upload, "browseable": "yes", "read only": "no", "guest ok": "yes",
                   "guest only": "yes", "force user": "nobody", "force group": "nogroup",
                   "inherit owner": "yes", "create mask": "0660", "directory mask": "0770",
                   "force directory mode": "1000", "comment": "Shared guest upload dropbox"},
        "Download": {"path": download, "browseable": "yes", "read only": "yes", "guest ok": "yes",
                     "guest only": "yes", "force user": "nobody", "force group": "nogroup",
                     "comment": "Read-only file downloads"},
    }
    if policy["network_mode"] == "auto":
        expected["global"]["interfaces"] = "lo"
        expected["global"]["include"] = "/run/samba/pyinfra-session.conf"
    raw = regular_bytes(root / "etc/samba/smb.conf")
    if raw is None:
        return False
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(raw.decode("utf-8"))
    except configparser.Error:
        return None
    if parser.defaults() or {section: dict(parser[section]) for section in parser.sections()} != expected:
        return False
    raw = regular_bytes(root / "etc/samba/allowed-networks")
    if raw is None or raw.decode("utf-8").split() != networks:
        return False
    raw = regular_bytes(root / "usr/local/sbin/samba-idle-check")
    if raw is None or [line for line in raw.decode("utf-8").splitlines() if line.startswith("TIMEOUT=")] != [f"TIMEOUT={timeout}"]:
        return False
    return True  # Other policy and lifecycle checks are aggregated separately.


def mpd_saved_current(settings, root, home, username, same_user):
    """Compare selected saved listener, library and audio backend without opening MPD."""
    desktop = settings["mode"] == "user"
    if desktop and not same_user:
        return None
    state = str(home / ".local/state/pyinfra-mpd") if desktop else "/var/lib/mpd"
    path = home / ".config/pyinfra-mpd/mpd.conf" if desktop else root / "etc/pyinfra-mpd.conf"
    wanted = [] if desktop else ['user "mpd"']
    wanted.extend([
        f'music_directory "{settings["music_directory"]}"',
        f'playlist_directory "{state}/playlists"', f'db_file "{state}/tag_cache"',
        f'state_file "{state}/state"', f'sticker_file "{state}/sticker.sql"', 'log_file "syslog"',
        f'bind_to_address "{settings["bind_address"]}"', f'port "{settings["port"]}"',
        'zeroconf_enabled "no"', 'auto_update "yes"', "audio_output {",
        'type "pipewire"' if desktop else 'type "alsa"',
        'name "PipeWire"' if desktop else 'name "ALSA"',
    ])
    if not desktop:
        wanted.append(f'device "{settings["alsa_device"]}"')
    wanted.extend(['mixer_type "software"', "}"])
    raw = regular_bytes(path)
    if raw is None or [line.strip() for line in raw.decode("utf-8").splitlines()
                       if line.strip() and not line.lstrip().startswith("#")] != wanted:
        return False
    marker = regular_bytes(root / "etc/pyinfra-mpd-user-mode")
    if desktop:
        if marker != (username + "\n").encode():
            return False
        for unit in ("mpd.socket", "mpd.service"):
            raw = regular_bytes(root / f"etc/systemd/system/{unit}.d/98-pyinfra-desktop.conf")
            if raw is None or b"ConditionPathExists=!/etc/pyinfra-mpd-user-mode" not in raw.splitlines():
                return False
        if regular_bytes(home / ".config/systemd/user/pyinfra-mpd.service") is None:
            return False
    else:
        if marker is not None:
            return False
        raw = regular_bytes(root / "etc/systemd/system/mpd.socket.d/99-pyinfra.conf")
        if raw is None or [line for line in raw.decode("utf-8").splitlines() if line.startswith("ListenStream=")] != [
            "ListenStream=", f'ListenStream={settings["socket_address"]}'
        ]:
            return False
        if regular_bytes(root / "etc/default/pyinfra-mpd") != b"MPDCONF=/etc/pyinfra-mpd.conf\n":
            return False
        raw = regular_bytes(root / "etc/systemd/system/mpd.service.d/99-pyinfra.conf")
        if raw is None or b"EnvironmentFile=/etc/default/pyinfra-mpd" not in raw.splitlines():
            return False
    return True


def mpd_current(config, root, home, username, same_user, packages_current):
    """Check selected packages and saved settings, separately from runtime evidence."""
    if not isinstance(config, dict):
        return None
    server, client = config.get("server", {}), config.get("client", {})
    if not all(isinstance(role, dict) and isinstance(role.get("enabled", False), bool) for role in (server, client)):
        return None
    if server.get("enabled"):
        if not isinstance(server.get("manage_acl", False), bool):
            return None
        settings = mpd_settings(server, str(home))
        saved = mpd_saved_current(settings, root, home, username, same_user)
        if saved is False:
            return False
        packages = ["mpd", "mpc"]
        if settings["manage_acl"]:
            packages.append("python3")
        if client.get("enabled"):
            packages.append("ncmpcpp")
        return saved if packages_current(packages) else False
    if client.get("enabled"):
        return packages_current(["mpc", "ncmpcpp"])
    return None


def samba_aux_current(config, root, repository, packages_current):
    """Check generated auxiliary configuration and share directory metadata."""
    upload, download, networks, timeout, interface = samba_settings(config)
    policy = samba_network_settings(config, networks, timeout, interface)
    if not packages_current(samba_packages(policy)):
        return False
    for directory, mode, group in ((upload, 0o1770, "nogroup"), (download, 0o755, "root")):
        path = root / directory.lstrip("/")
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            return None
        try:
            info = path.stat()
        except FileNotFoundError:
            return False
        if (not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != mode
                or info.st_uid != 0 or info.st_gid != grp.getgrnam(group).gr_gid):
            return False
    raw = regular_bytes(root / "etc/samba/pyinfra-network.json")
    if raw is None or json.loads(raw.decode("utf-8")) != policy:
        return False
    helper = regular_bytes(root / "usr/local/lib/pyinfra-samba/session.py")
    source = regular_bytes(repository / "helpers/samba_session.py") if repository is not None else None
    if helper is None or (source is not None and helper != source):
        return False
    unknown = source is None
    for relative, mode in (("etc/samba/smb.conf", 0o644), ("etc/samba/allowed-networks", 0o600),
                           ("etc/samba/pyinfra-network.json", 0o600), ("etc/samba/idle-nftables.conf", 0o600),
                           ("usr/local/lib/pyinfra-samba/session.py", 0o644)):
        info = (root / relative).lstat()
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode or info.st_uid != 0 or info.st_gid != 0:
            return False
    rules = ['table inet samba_idle {', 'counter smb_traffic { }', 'chain input {',
             'type filter hook input priority -10; policy accept;']
    for network in networks:
        family = "ip6" if ":" in network else "ip"
        rules.append(f'iifname "{interface}" {family} saddr {network} tcp dport 445 counter name smb_traffic')
    rules.extend(["}", "}"])
    raw = regular_bytes(root / "etc/samba/idle-nftables.conf")
    if raw is None or [line.strip() for line in raw.decode().splitlines() if line.strip()] != rules:
        return False
    for relative, name in (
        ("etc/systemd/system/samba-idle.service", "samba-idle.service"),
        ("etc/systemd/system/samba-idle.timer", "samba-idle.timer"),
        ("etc/systemd/system/pyinfra-samba-session.service", "pyinfra-samba-session.service"),
        ("usr/local/sbin/samba-start", "samba-start"),
        ("usr/local/sbin/samba-stop", "samba-stop"),
        ("usr/local/sbin/samba-idle-check", "samba-idle-check"),
    ):
        actual = regular_bytes(root / relative)
        if actual is None:
            return False
        info = (root / relative).lstat()
        mode = 0o750 if relative.startswith("usr/local/sbin/") else 0o644
        if stat.S_IMODE(info.st_mode) != mode or info.st_uid != 0 or info.st_gid != 0:
            return False
        source = regular_bytes(repository / "templates/samba" / (name + ".j2")) if repository is not None else None
        if source is None:
            unknown = True
        else:
            source = re.sub(rb"\{% if network_mode \| default\('fixed'\) == 'auto' %\}(.*?)\{% endif %\}",
                            lambda match: match[1] if policy["network_mode"] == "auto" else b"", source, flags=re.DOTALL)
            if actual.rstrip(b"\n") != source.replace(b"{{ idle_timeout }}", str(timeout).encode()).rstrip(b"\n"):
                return False
    return None if unknown else True


def samba_lifecycle_current(marker_present, service, timer):
    """An explicit on-demand start is not a request to stop the service."""
    if marker_present:
        return None
    if service.get("UnitFileState") in {"enabled", "enabled-runtime", "disabled"} or service.get("ActiveState") == "active":
        return False
    if timer.get("ActiveState") == "active":
        return False
    if service.get("UnitFileState") == "masked" and service.get("ActiveState") == "inactive" and timer.get("ActiveState") == "inactive":
        return True
    return None


def mpd_nonempty_database(path):
    """Check the deployment's database presence criterion without reading media data."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        return None
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size > 0


def mpd_activation_current(home):
    """Compare the exact two-file digest recorded after desktop MPD restarts."""
    paths = (home / ".config/pyinfra-mpd/mpd.conf",
             home / ".config/systemd/user/pyinfra-mpd.service")
    lines = []
    for path in paths:
        raw = regular_bytes(path)
        if raw is None:
            return False
        # GNU sha256sum escapes backslashes and newlines in filenames.
        filename = os.fsencode(path)
        escaped = b"\\" in filename or b"\n" in filename or b"\r" in filename
        if escaped:
            filename = filename.replace(b"\\", b"\\\\").replace(b"\n", b"\\n").replace(b"\r", b"\\r")
        prefix = b"\\" if escaped else b""
        lines.append(prefix + hashlib.sha256(raw).hexdigest().encode("ascii") + b"  " + filename)
    expected = b"\n".join(lines) + b"\n"
    return regular_bytes(home / ".local/state/pyinfra-mpd/service.config.sha256") == expected


def mpd_aux_current(settings, root, home, same_user, repository, lifecycle):
    """Compare scan/activation markers and explicit lifecycle without accessing music."""
    desktop = settings["mode"] == "user"
    if desktop and not same_user:
        return None
    unknown = False
    if desktop:
        source = regular_bytes(repository / "templates/mpd/user.service.j2") if repository is not None else None
        if source is None:
            unknown = True
        elif regular_bytes(home / ".config/systemd/user/pyinfra-mpd.service") != source:
            return False
    if settings["manage_acl"]:
        source = regular_bytes(repository / "helpers/mpd_acl.py") if repository is not None else None
        if source is None:
            unknown = True
        elif regular_bytes(root / "usr/local/lib/pyinfra-mpd/library-acl.py") != source:
            return False
    marker = (home / ".local/state/pyinfra-mpd/library.scan" if desktop
              else root / "var/lib/pyinfra-mpd/library.scan")
    expected = hashlib.sha256(settings["music_directory"].encode()).hexdigest().encode() + b"\n"
    if regular_bytes(marker) != expected:
        return False
    database = home / ".local/state/pyinfra-mpd/tag_cache" if desktop else root / "var/lib/mpd/tag_cache"
    current = mpd_nonempty_database(database)
    if current is False:
        return False
    unknown |= current is None
    if desktop and not mpd_activation_current(home):
        return False
    if lifecycle is None:
        return None
    policy = {"enabled": not desktop, "running": not desktop}
    for name in ("mpd.service", "mpd.socket"):
        current = lifecycle("system", name, policy, root)
        if current is False:
            return False
        unknown |= current is None
    if desktop:
        current = lifecycle("user", "pyinfra-mpd.service", {"enabled": True, "running": True}, root)
        if current is False:
            return False
        unknown |= current is None
    return None if unknown else True


LOCAL_FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs", "tmpfs"}


def local_tree_allowed(path, mountinfo):
    """Refuse remote, automounted, ambiguous and nested mount trees before traversal."""
    if not path.is_absolute() or path == Path("/") or ".." in path.parts:
        return False
    mounts = []
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) < 10 or "-" not in fields:
            return False
        separator = fields.index("-")
        if separator < 6 or separator + 1 >= len(fields):
            return False
        target = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), fields[4]))
        if not target.is_absolute():
            return False
        if target != path and target.is_relative_to(path):
            return False
        if path.is_relative_to(target):
            mounts.append((len(target.parts), fields[separator + 1]))
    if not mounts:
        return False
    # Ancestor automounts or network mounts must not be crossed, even when a
    # deeper local mount is visible in the namespace.
    return all(kind in LOCAL_FILESYSTEMS for _, kind in mounts)


def safe_local_tree(path):
    """Inspect only an explicitly selected local, nonsymlinked directory."""
    if not local_tree_allowed(path, Path("/proc/self/mountinfo").read_text(encoding="utf-8")):
        return False
    return not any(part.is_symlink() for part in reversed((path, *path.parents))) and path.is_dir()


def samba_upload_current(config, query, allowed=safe_local_tree):
    """Use the deployment's own recursive upload ownership/sticky-bit predicate."""
    upload, _, _, _, _ = samba_settings(config)
    path = Path(upload)
    if not allowed(path):
        return None
    result = query("/usr/bin/find", str(path), "-xdev", "(",
                   "!", "-user", "root", "-o", "!", "-group", "nogroup",
                   "-o", "(", "-type", "d", "!", "-perm", "-1000", ")",
                   ")", "-printf", "drift", "-quit")
    return {"": True, "drift": False}.get(result)


def mpd_acl_current(settings, repository, query, allowed=safe_local_tree):
    """Reuse the trusted repository's read-only ACL checker, never the installed script."""
    if not settings["manage_acl"] or repository is None:
        return None
    path = Path(settings["music_directory"])
    if not allowed(path):
        return None
    source = regular_bytes(repository / "helpers/mpd_acl.py")
    if source is None:
        return None
    result = query("/usr/bin/python3", "-I", "-c", source.decode("utf-8"), "check", str(path))
    return {"current": True, "needed": False}.get(result.strip())


def samba_apparmor_current(root):
    """Check the distribution hook requirement and saved systemd configuration."""
    updater = root / "usr/share/samba/update-apparmor-samba-profile"
    if updater.is_symlink() or any(parent.is_symlink() for parent in updater.parents):
        return None
    if not updater.is_file() or not updater.stat().st_mode & 0o111:
        return True
    profile = regular_bytes(root / "etc/apparmor.d/usr.sbin.smbd")
    if profile is None or b"include if exists <samba/smbd-shares>" not in profile:
        return True
    # The packaged service can be masked while idle. Inspect the same vendor
    # and drop-in files used by deployment rather than querying a masked unit.
    hook = b"ExecStartPre=/usr/share/samba/update-apparmor-samba-profile"
    candidates = [root / "usr/lib/systemd/system/smbd.service"]
    if not (root / "lib").is_symlink():
        candidates.append(root / "lib/systemd/system/smbd.service")
    directory = root / "etc/systemd/system/smbd.service.d"
    if directory.is_symlink() or any(parent.is_symlink() for parent in directory.parents):
        return None
    candidates.extend(sorted(directory.glob("*.conf")))
    for path in candidates:
        source = regular_bytes(path)
        if source is not None and hook in source.splitlines():
            return True
    return False


def samba_firewall_current(config, running, query):
    """Inspect only exact toolkit session rules; never change firewall or service state."""
    _, _, networks, timeout, interface = samba_settings(config)
    if samba_network_settings(config, networks, timeout, interface)["network_mode"] == "auto":
        tables = json.loads(query("nft", "-j", "list", "tables"))
        if not isinstance(tables, dict) or not isinstance(tables.get("nftables"), list):
            return None
        owned = [item["table"] for item in tables["nftables"] if isinstance(item, dict)
                 and isinstance(item.get("table"), dict) and item["table"].get("family") == "inet"
                 and re.fullmatch(r"pyinfra_samba_[a-f0-9]{32}", item["table"].get("name", ""))]
        if len(owned) != int(running):
            return False
        if running:
            # Presence is not proof of correct live bindings or packet reachability.
            return None
        return not any(isinstance(item, dict) and isinstance(item.get("table"), dict)
                       and item["table"].get("family") == "inet" and item["table"].get("name") == "samba_idle"
                       for item in tables["nftables"])
    added = query("ufw", "show", "added").splitlines()
    if not any(line.startswith("Added user rules") for line in added):
        return None
    expected = {f"ufw allow from {network} to any port 445 proto tcp" for network in networks}
    observed = expected.intersection(added)
    if (running and observed != expected) or (not running and observed):
        return False
    if timeout or not running:
        tables = json.loads(query("nft", "-j", "list", "tables"))
        if not isinstance(tables, dict) or not isinstance(tables.get("nftables"), list):
            return None
        present = any(isinstance(item, dict) and isinstance(item.get("table"), dict)
                      and item["table"].get("family") == "inet" and item["table"].get("name") == "samba_idle"
                      for item in tables["nftables"])
        if present != running:
            return False
    return True
