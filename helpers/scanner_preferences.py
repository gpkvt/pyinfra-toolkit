"""Manage selected SANE client configuration without contacting scanners."""

import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

BACKENDS = {"net", "airscan", "escl", "pixma", "epson2", "epsonds", "hpaio"}
TIMEOUT = re.compile(r"connect_timeout\s*=\s*([0-9]+)")
HOSTNAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def host_name(value):
    """Allow explicit hostnames and IPv4 addresses, never URLs or credentials."""
    if not isinstance(value, str) or not value or len(value) > 253:
        return False
    try:
        return ipaddress.ip_address(value).version == 4
    except ValueError:
        return not re.fullmatch(r"[0-9.]+", value) and all(HOSTNAME.fullmatch(part) for part in value.split("."))


def normalize(settings):
    """Validate opt-in additive backend and client network settings."""
    if not isinstance(settings, dict) or set(settings) - {"hosts", "backends", "connect_timeout"}:
        raise ValueError("Invalid scanner settings")
    for key, validator in (("hosts", host_name), ("backends", lambda value: isinstance(value, str) and value in BACKENDS)):
        values = settings.get(key, [])
        if not isinstance(values, list) or not all(validator(value) for value in values) or len(set(values)) != len(values):
            raise ValueError("Invalid scanner host or backend selection")
    timeout = settings.get("connect_timeout")
    if "connect_timeout" in settings and (not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 120):
        raise ValueError("Invalid SANE connection timeout")
    return settings


def active_lines(text):
    """Read uncommented values without changing unrelated lines."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def discover_net(text):
    """Import supported portable host names and a single reviewed timeout."""
    hosts, timeouts = [], []
    for line in active_lines(text):
        match = TIMEOUT.fullmatch(line)
        if match:
            timeouts.append(int(match[1]))
        elif line.startswith("connect_timeout"):
            raise ValueError("Unsupported SANE timeout directive")
        elif host_name(line) and line not in hosts:
            hosts.append(line)
    if len(timeouts) > 1:
        raise ValueError("Ambiguous SANE timeout")
    result = {"hosts": hosts} if hosts else {}
    if timeouts:
        result["connect_timeout"] = timeouts[0]
    return normalize(result)


def append_lines(text, values):
    """Append only missing values while preserving the original file verbatim."""
    missing = [value for value in values if value not in active_lines(text)]
    if not missing:
        return text
    return text + ("\n" if text and not text.endswith("\n") else "") + "\n".join(missing) + "\n"


def merge_net(text, settings):
    """Preserve unrelated directives; update only an explicitly selected timeout."""
    if "connect_timeout" in settings:
        actual = discover_net(text)
        timeout = settings["connect_timeout"]
        if actual.get("connect_timeout") != timeout:
            lines = text.splitlines(keepends=True)
            index = next((i for i, line in enumerate(lines) if TIMEOUT.fullmatch(line.strip())), None)
            if index is None:
                text = append_lines(text, [f"connect_timeout = {timeout}"])
            else:
                ending = "\n" if lines[index].endswith("\n") else ""
                lines[index] = f"connect_timeout = {timeout}{ending}"
                text = "".join(lines)
    return append_lines(text, settings.get("hosts", []))


def regular_info(path, directory=False):
    """Reject symlinks, foreign owners, writable-by-others paths and hardlinks."""
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022 or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe SANE configuration path")
    return info


def read_config(path):
    """Read only a regular safe configuration file beneath real directories."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe SANE configuration ancestor")
    regular_info(path.parent, directory=True)
    try:
        info = regular_info(path)
    except FileNotFoundError:
        return None, ""
    with path.open(encoding="utf-8", newline="") as handle:
        return info, handle.read()


def atomic_update(path, info, before, after):
    """Preserve metadata and recheck contents before atomic replacement."""
    current, text = read_config(path)
    if text != before or (current is None) != (info is None) or (info and current.st_ino != info.st_ino):
        raise ValueError("SANE configuration changed during deployment")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-sane-", delete=False) as handle:
        temp = Path(handle.name)
        try:
            if info:
                os.fchown(handle.fileno(), info.st_uid, info.st_gid)
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else 0o644)
            handle.write(after.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def reconcile(root, settings, apply=False):
    """Plan all client changes before writing; never modify saned server settings."""
    normalize(settings)
    backends = list(settings.get("backends", []))
    net = bool(settings.get("hosts")) or "connect_timeout" in settings
    if net and "net" not in backends:
        backends.append("net")
    if not backends:
        return False
    path = root / "dll.conf"
    info, before = read_config(path)
    changes = [(path, info, before, append_lines(before, backends))]
    if net:
        path = root / "net.conf"
        info, before = read_config(path)
        changes.append((path, info, before, merge_net(before, settings)))
    changes = [change for change in changes if change[2] != change[3]]
    if apply:
        for change in changes:
            atomic_update(*change)
    return bool(changes)


def discover_backends(text):
    """Read only reviewed backend names, not driver-specific device addresses."""
    return list(dict.fromkeys(line for line in active_lines(text) if line in BACKENDS))


def scan_count():
    """Probe as desktop user; return a count, never save runtime identifiers."""
    result = subprocess.run(["scanimage", "-L"], check=True, capture_output=True, text=True,
                            timeout=30, stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
    return sum(line.startswith("device ") for line in result.stdout.splitlines())


def main():
    """Run on a prepared target, output only a generic status."""
    try:
        mode, root = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Invalid mode")
        changed = reconcile(Path(root), json.load(sys.stdin), apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError):
        print("invalid")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
