# Managed by pyinfra-toolkit
"""Provision and deliver generic failure notifications without exposing credentials."""

from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import tempfile
from urllib import request
from urllib.parse import urlsplit

MARKER = "# Managed by pyinfra-toolkit"
CONFIG = "pyinfra-notifications.json"
SCRIPT = "pyinfra-notify.py"
UNIT = "pyinfra-notify@.service"
UNIT_CONTENT = """[Unit]
Description=Deliver pyinfra failure notification %i
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /etc/pyinfra-notify.py notify %i
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
PrivateDevices=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
TimeoutStartSec=45
"""


def channel_name(name):
    """Allow explicit safe systemd instance names."""
    return isinstance(name, str) and bool(re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name))


def validated(channels):
    """Validate all stored endpoint data without echoing any of it."""
    if not isinstance(channels, dict):
        raise ValueError("Invalid notification channels")
    for name, entry in channels.items():
        if not channel_name(name) or not isinstance(entry, dict) or set(entry) - {"backend", "url", "token"}:
            raise ValueError("Invalid notification channel")
        if entry.get("backend") not in ("ntfy", "webhook"):
            raise ValueError("Unsupported notification backend")
        url = entry.get("url")
        if not isinstance(url, str) or not url or any(not char.isascii() or char.isspace() or ord(char) < 32 or ord(char) == 127 or char == "\\" for char in url):
            raise ValueError("Invalid notification URL")
        try:
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
                raise ValueError("Invalid notification URL")
            if parsed.port is not None and not 1 <= parsed.port <= 65535:
                raise ValueError("Invalid notification port")
        except ValueError:
            raise ValueError("Notification endpoint must be HTTPS without userinfo or fragments") from None
        token = entry.get("token")
        if token is not None and (not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]{1,4096}", token)):
            raise ValueError("Invalid notification authorization token")
    return channels


def configuration(settings, secrets):
    """Read destinations and authorization exclusively from encrypted vault data."""
    if not isinstance(settings, dict) or not isinstance(secrets, dict):
        raise ValueError("Invalid failure notification configuration")
    channels = {}
    for name, entry in settings.items():
        if not channel_name(name) or not isinstance(entry, dict) or set(entry) != {"backend"}:
            raise ValueError("Notification inventory accepts a channel and backend only")
        secret = secrets.get(name)
        if not isinstance(secret, dict) or set(secret) - {"url", "token"} or "url" not in secret:
            raise ValueError("Notification URL is required in notification_secrets")
        channels[name] = {**entry, **secret}
    return validated(channels)


def read_owned(path):
    """Refuse foreign, linked or nonregular files; read contents privately."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise ValueError("Unsafe notification file")
    return info, path.read_bytes()


def decode_config(content):
    """Only accept the toolkit's owned config format."""
    data = json.loads(content)
    if not isinstance(data, dict) or set(data) != {"managed_by", "channels"} or data["managed_by"] != MARKER:
        raise ValueError("Unmanaged notification configuration")
    return validated(data["channels"])


def write_owned(path, info, previous, desired, mode):
    """Write atomically, repairing mode only for verified files."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".notify-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), mode)
            handle.write(desired)
            handle.flush()
            os.fsync(handle.fileno())
            if info is None:
                os.link(temporary, path)
            else:
                current, content = read_owned(path)
                if current is None or current.st_ino != info.st_ino or content != previous:
                    raise ValueError("Notification configuration changed concurrently")
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _notification_file_plans(root, channels, script):
    """Build desired state for both owned files without applying mutations."""
    config_path, script_path = root / CONFIG, root / SCRIPT
    config_info, config_old = read_owned(config_path)
    script_info, script_old = read_owned(script_path)
    previous = decode_config(config_old) if config_old is not None else {}
    if script_old is not None and not script_old.startswith((MARKER + "\n").encode()):
        raise ValueError("Unmanaged notification helper")
    merged = {**previous, **channels}
    content = (json.dumps({"managed_by": MARKER, "channels": merged}, sort_keys=True, indent=2) + "\n").encode()
    return [(config_path, config_info, config_old, content, 0o600),
            (script_path, script_info, script_old, script.encode(), 0o644)]


def reconcile(root, payload, apply=False):
    """Compare both reserved files, retain omitted channels, never send a notification."""
    if any(parent.is_symlink() for parent in (root, *root.parents)):
        raise ValueError("Unsafe notification directory")
    folder = root.stat()
    if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o022:
        raise ValueError("Unsafe notification directory")
    if not isinstance(payload, dict) or set(payload) != {"channels", "script"}:
        raise ValueError("Invalid notification request")
    channels = validated(payload["channels"])
    script = payload["script"]
    if not isinstance(script, str) or not script.startswith(MARKER + "\n"):
        raise ValueError("Invalid notification helper")
    plans = _notification_file_plans(root, channels, script)
    changes = [plan for plan in plans if plan[1] is None or plan[2] != plan[3] or stat.S_IMODE(plan[1].st_mode) != plan[4]]
    if apply:
        for plan in changes:
            write_owned(*plan)
    return bool(changes)


class NoRedirect(request.HTTPRedirectHandler):
    """Do not forward private endpoint authorization to a redirect."""
    # urllib's handler protocol requires this positional signature.
    # pylint: disable=too-many-arguments,too-many-positional-arguments
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def deliver(root, name, opener=None):
    """Send only generic channel/host metadata; never attach logs or file contents."""
    if not channel_name(name):
        raise ValueError("Invalid notification channel")
    info, content = read_owned(root / CONFIG)
    if info is None or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Private notification configuration required")
    entry = decode_config(content).get(name)
    if entry is None:
        raise ValueError("Unknown notification channel")
    hostname = socket.gethostname()
    if entry["backend"] == "ntfy":
        body = f"pyinfra-toolkit: {name} failure on {hostname}".encode()
        headers = {"Content-Type": "text/plain; charset=utf-8", "Title": "pyinfra-toolkit failure"}
    else:
        body = json.dumps({"source": "pyinfra-toolkit", "channel": name, "host": hostname, "status": "failed"}).encode()
        headers = {"Content-Type": "application/json"}
    if entry.get("token"):
        headers["Authorization"] = "Bearer " + entry["token"]
    message = request.Request(entry["url"], data=body, headers=headers, method="POST")
    # Default HTTPS verification is retained. Ignore ambient proxy variables and redirects.
    sender = opener if opener is not None else request.build_opener(request.ProxyHandler({}), NoRedirect())
    with sender.open(message, timeout=30) as response:
        if not 200 <= response.status < 300:
            raise ValueError("Notification delivery failed")


def main():
    """Private protocol: print fixed status only, even when HTTPS fails."""
    try:
        mode = sys.argv[1]
        if mode in {"status", "apply"} and len(sys.argv) == 2:
            changed = reconcile(Path("/etc"), json.load(sys.stdin), apply=mode == "apply")
            print("needed" if changed else "current")
        elif mode == "notify" and len(sys.argv) == 3:
            deliver(Path("/etc"), sys.argv[2])
            print("Failure notification delivered.")
        else:
            raise ValueError("Invalid notification operation")
    except (OSError, ValueError, TypeError, KeyError, IndexError, HTTPException):
        print("Notification operation failed; review configuration privately.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
