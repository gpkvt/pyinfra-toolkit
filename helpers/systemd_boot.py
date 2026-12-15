"""Stage selected systemd-boot presentation policy without modifying firmware or binaries."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ENTRY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.conf")
TITLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.,()+-]{0,120}")
LOADER_KEYS = {"timeout", "console-mode", "editor"}


def normalize(settings):
    """Allow only presentation changes; never manage boot order or kernel arguments."""
    if not isinstance(settings, dict) or set(settings) - {"loader", "entries"}:
        raise ValueError("Invalid systemd-boot policy")
    loader, entries = settings.get("loader", {}), settings.get("entries", {})
    if not isinstance(loader, dict) or set(loader) - LOADER_KEYS or not isinstance(entries, dict):
        raise ValueError("Unsupported systemd-boot directive")
    if "timeout" in loader and (not isinstance(loader["timeout"], int) or isinstance(loader["timeout"], bool) or not 1 <= loader["timeout"] <= 120):
        raise ValueError("Keep the boot menu accessible with a positive timeout")
    if "console-mode" in loader and loader["console-mode"] not in ("auto", "max", "keep", "0", "1", "2"):
        raise ValueError("Unsupported boot console mode")
    if "editor" in loader and loader["editor"] is not False:
        raise ValueError("Only disabling the boot editor is supported")
    for filename, entry in entries.items():
        if (not isinstance(filename, str) or not ENTRY.fullmatch(filename) or re.search(r"[a-fA-F0-9]{32}", filename)):
            raise ValueError("Select a stable existing Type 1 entry")
        if (not isinstance(entry, dict) or set(entry) != {"title"}
                or not isinstance(entry["title"], str) or not TITLE.fullmatch(entry["title"])):
            raise ValueError("Select a stable existing Type 1 entry and simple title")
    return settings


def selected_lines(text, keys):
    """Index selected directives; preserve other directives and reject ambiguous selected keys."""
    lines = text.splitlines(keepends=True)
    found = {}
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split(None, 1)
        key = parts[0]
        if key not in keys:
            continue
        if key in found or len(parts) != 2 or "#" in parts[1] or "\\" in parts[1]:
            raise ValueError("Ambiguous selected boot directive")
        found[key] = (index, parts[1])
    return lines, found


def discover_loader(text):
    """Import selected portable options, never EFI state or boot entry identifiers."""
    _, found = selected_lines(text, LOADER_KEYS)
    result = {}
    for key, (_, value) in found.items():
        if key == "timeout" and re.fullmatch(r"[0-9]{1,3}", value) and 1 <= int(value) <= 120:
            result[key] = int(value)
        elif key == "console-mode" and value in {"auto", "max", "keep", "0", "1", "2"}:
            result[key] = value
        elif key == "editor" and value in {"no", "false", "0", "off"}:
            result[key] = False
    normalize({"loader": result})
    return result


def merge(text, options):
    """Replace only selected directives with deterministic values."""
    lines, found = selected_lines(text, options)
    for key, value in sorted(options.items()):
        rendered = "no" if value is False else str(value)
        if key in found:
            index, current = found[key]
            if current == rendered or value is False and current in {"false", "0", "off"}:
                continue
            ending = "\r\n" if lines[index].endswith("\r\n") else "\n" if lines[index].endswith("\n") else ""
            lines[index] = f"{key} {rendered}{ending}"
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"{key} {rendered}\n")
    return "".join(lines)


def query(*args):
    """Use read-only bootctl commands with no relaxed ESP validation."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("SYSTEMD_")}
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=20,
                          stdin=subprocess.DEVNULL, env={**env, "LC_ALL": "C"}).stdout


def safe_info(path, directory=False):
    """Refuse unsafe paths; allow normal root-owned FAT permissions from the mount."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe boot configuration ancestor")
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022 or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe boot configuration path")
    return info


def boot_paths():
    """Require UEFI and an existing installed systemd-boot on a validated mounted ESP."""
    if not Path("/sys/firmware/efi").is_dir():
        raise ValueError("systemd-boot requires an existing UEFI installation")
    query("bootctl", "--quiet", "is-installed")
    paths = []
    for option in ("--print-esp-path", "--print-boot-path"):
        raw = query("bootctl", option).strip()
        path = Path(raw)
        if not path.is_absolute() or path == Path("/") or str(path) != raw or ".." in path.parts:
            raise ValueError("Ambiguous boot partition path")
        safe_info(path, directory=True)
        # Check the visible mount, not potentially stacked findmnt records.
        # bootctl has already validated its partition type and layout.
        if not path.is_mount():
            raise ValueError("Boot partition is not independently mounted")
        paths.append(path)
    return paths[0], paths[1]


def read(path):
    """Read an existing regular file on the selected mounted partition."""
    safe_info(path.parent, directory=True)
    info = safe_info(path)
    original = path.read_bytes()
    if len(original) > 65536:
        raise ValueError("Unexpected boot configuration file size")
    return info, original


def plan(esp, boot, settings):
    """Preflight all selected files, including entries on both ESP and XBOOTLDR."""
    changes = []
    selected = settings.get("loader", {})
    if selected:
        path = esp / "loader/loader.conf"
        info, original = read(path)
        updated = merge(original.decode("utf-8"), selected).encode("utf-8")
        if updated != original:
            changes.append((path, info, original, updated))
    for filename, options in settings.get("entries", {}).items():
        candidates = [root / "loader/entries" / filename for root in dict.fromkeys((esp, boot))]
        existing = [path for path in candidates if path.exists() or path.is_symlink()]
        if not existing:
            raise FileNotFoundError("Selected boot entry is absent")
        if len(existing) != 1:
            raise ValueError("Missing or ambiguous selected boot entry")
        path = existing[0]
        info, original = read(path)
        text = original.decode("utf-8")
        if not re.search(r"(?m)^\s*(linux|efi)\s+/\S+", text):
            raise ValueError("Selected file is not a supported existing boot entry")
        updated = merge(text, options).encode("utf-8")
        if updated != original:
            changes.append((path, info, original, updated))
    return changes


def write_change(path, info, original, updated):
    """Atomically stage a changed file, preserving permissions and checking for races."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-boot-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            if os.fstat(handle.fileno()).st_gid != info.st_gid:
                os.fchown(handle.fileno(), -1, info.st_gid)
            if stat.S_IMODE(os.fstat(handle.fileno()).st_mode) != stat.S_IMODE(info.st_mode):
                os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
            current = safe_info(path)
            if current.st_dev != info.st_dev or current.st_ino != info.st_ino or path.read_bytes() != original:
                raise ValueError("Boot configuration changed during deployment")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def reconcile(settings, apply=False, probe=boot_paths):
    """Only stage explicit changes; no bootctl mutator, restart or live activation."""
    normalize(settings)
    if not any(settings.values()):
        return False
    esp, boot = probe()
    changes = plan(esp, boot, settings)
    if apply:
        for change in changes:
            if probe() != (esp, boot):
                raise ValueError("Boot partition changed during deployment")
            write_change(*change)
    return bool(changes)


def main():
    """Private status/apply entry point."""
    try:
        mode, = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Unsupported boot policy mode")
        changed = reconcile(json.load(sys.stdin), apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print("invalid")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
