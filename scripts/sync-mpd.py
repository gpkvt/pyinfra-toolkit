#!/usr/bin/env python3
"""Import reviewed toolkit-managed MPD server settings without contacting MPD."""

from pathlib import Path
import posixpath
import re

from sync_common import report_discovery
from sync_inventory import configured, read_selected_text, replace_value, run_sync, selected_mapping
from helpers.media_config import mpd_settings


FIELDS = ("music_directory", "bind_address", "port", "alsa_device")


def discover(root, text, home):
    """Accept only the complete supported generated ALSA or PipeWire configuration."""
    mode = "system" if '\nuser "mpd"\n' in text else "user"
    filename = "mpd.conf.j2" if mode == "system" else "user-mpd.conf.j2"
    template = (root / "templates/mpd" / filename).read_text(encoding="utf-8").rstrip("\n")
    pattern = re.escape(template)
    if mode == "user":
        # The state directory is generated from the destination account, not imported.
        if not isinstance(home, str) or not posixpath.isabs(home) or posixpath.normpath(home) == "/":
            raise ValueError("Desktop MPD import requires an unambiguous inventory homedir")
        state = posixpath.join(posixpath.normpath(home), ".local/state/pyinfra-mpd")
        pattern = pattern.replace(re.escape("{{ state_directory }}"), re.escape(state))
    for field in FIELDS:
        pattern = pattern.replace(re.escape("{{ " + field + " }}"), '(?P<' + field + '>[^"\r\n]+)')
    match = re.fullmatch(pattern, text.rstrip("\n"))
    if not match:
        raise ValueError("Select a complete supported managed MPD configuration")
    found = {"mode": mode, **match.groupdict()}
    if not re.fullmatch(r"[1-9][0-9]{0,4}", found["port"]):
        raise ValueError("Invalid MPD port")
    found["port"] = int(found["port"])
    validated = mpd_settings(found, home)
    if any(validated[key] != value for key, value in found.items()):
        raise ValueError("MPD settings are not in supported generated form")
    return found


def collect(root, inventory, source, args):
    """Add saved public settings while preserving declared roles and ACL policy."""
    if not args.mpd_config:
        report_discovery(args, "MPD: select a reviewed managed configuration with --mpd-config.")
        return source
    current = selected_mapping(root, inventory, source, "mpd")
    server = current.get("server", {})
    client = current.get("client", {})
    if not isinstance(server, dict) or not isinstance(client, dict):
        raise ValueError("Invalid MPD role mapping")
    if (any(key in server and not isinstance(server[key], bool) for key in ("enabled", "manage_acl"))
            or not isinstance(client.get("enabled", False), bool)):
        raise ValueError("Invalid MPD role policy")
    text = read_selected_text(args.mpd_config)
    homes = configured(root, inventory, source, "homedir") if '\nuser "mpd"\n' not in text else []
    home = homes[0] if len(homes) == 1 else None
    found = discover(root, text, home)
    if ("mode" in server or server.get("enabled", False)) and server.get("mode", "system") != found["mode"]:
        raise ValueError("Refusing to switch the configured MPD mode")
    desired = {**found, **server} if server else {"enabled": False, **found}
    mpd_settings(desired, home)
    retained = sum(key in server and server[key] != value for key, value in found.items())
    report_discovery(args, f"MPD: {len(found)} saved settings discovered; {retained} differing declared values retained; no lifecycle or ACL import.")
    return replace_value(source, "mpd", {**current, "server": desired})


def options(parser):
    """Require explicit file selection."""
    parser.add_argument("--mpd-config", type=Path, metavar="PATH")


if __name__ == "__main__":
    run_sync(collect, options=options)
