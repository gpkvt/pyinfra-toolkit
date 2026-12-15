"""Manage selected local CUPS queues and private per-user printing preferences."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from urllib.parse import urlsplit

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,126}")
OPTIONS = {
    "sides": {"one-sided", "two-sided-long-edge", "two-sided-short-edge"},
    "media": {"A3", "A4", "A5", "Letter", "Legal", "Tabloid", "Executive", "ISOA4"},
    "print-color-mode": {"auto", "monochrome", "color"},
    "print-quality": {"3", "4", "5"},
    "orientation-requested": {"3", "4", "5", "6"},
    "number-up": {"1", "2", "4", "6", "9", "16"},
}


def valid_name(value):
    """Allow simple queue names, not printer instances or CLI flags."""
    return isinstance(value, str) and bool(NAME.fullmatch(value))


def valid_uri(value):
    """Accept reviewed direct IPP endpoints without credentials, query or fragments."""
    if not isinstance(value, str) or not re.fullmatch(r"ipps?://[A-Za-z0-9.:-]+/[A-Za-z0-9_./~+-]+", value):
        return False
    parsed = urlsplit(value)
    return bool(parsed.hostname and parsed.username is None and parsed.password is None)


def normalize(settings):
    """Validate all desired fields, excluding drivers, secrets and job state."""
    if not isinstance(settings, dict) or set(settings) - {"queues", "default", "options"}:
        raise ValueError("Invalid CUPS settings")
    queues = settings.get("queues", {})
    default = settings.get("default")
    options = settings.get("options", {})
    if not isinstance(queues, dict) or not all(valid_name(name) and valid_uri(uri) for name, uri in queues.items()):
        raise ValueError("CUPS queues require a name and a reviewed plain IPP/IPPS endpoint")
    if default is not None and not valid_name(default):
        raise ValueError("Invalid default printer name")
    if not isinstance(options, dict) or not all(
        valid_name(name) and isinstance(values, dict) and all(
            key in OPTIONS and isinstance(value, str) and value in OPTIONS[key] for key, value in values.items()
        ) for name, values in options.items()
    ):
        raise ValueError("Unsupported CUPS user option")
    return {"queues": queues, "default": default, "options": options}


def read_command(*args):
    """Use a local CUPS connection, no input, and keep potentially sensitive output private."""
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True, timeout=30,
                              stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"}).stdout
    except subprocess.CalledProcessError as error:
        # CUPS 2.4 returns IPP_NOT_FOUND for an empty local queue listing.
        if (args == ("lpstat", "-h", "localhost", "-v") and error.returncode == 1
                and error.stderr.strip() == "lpstat: No destinations added." and not error.stdout.strip()):
            return ""
        raise


def queue_rows(output):
    """Parse queue identities without disclosing potentially sensitive existing URI values."""
    result = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"device for ([^:]+): (.*)", line)
        if not match or not valid_name(match[1]) or match[1] in result:
            raise ValueError("Unexpected CUPS queue listing")
        result[match[1]] = match[2]
    return result


def queue_changes(actual, desired):
    """Create missing queues only; never repoint or delete any existing queue."""
    additions = {}
    for name, uri in desired.items():
        if name not in actual:
            additions[name] = uri
        elif actual[name] != uri:
            raise ValueError("Existing CUPS queue endpoint conflicts; review manually")
    return additions


def user_rows(lines):
    """Read only explicit persistent user default and selected portable options."""
    result = {"default": None, "options": {}}
    seen = set()
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        words = shlex.split(line)
        if len(words) < 2 or words[0] not in {"Dest", "Default"}:
            raise ValueError("Unexpected CUPS user preferences")
        name = words[1]
        if not valid_name(name):
            continue  # Printer instances are not managed.
        if name in seen:
            raise ValueError("Duplicate CUPS user printer")
        seen.add(name)
        if words[0] == "Default":
            if result["default"] is not None:
                raise ValueError("Multiple CUPS user defaults")
            result["default"] = name
        selected = {}
        for word in words[2:]:
            key, separator, value = word.partition("=")
            if separator and key in OPTIONS:
                if key in selected:
                    raise ValueError("Duplicate CUPS user option")
                selected[key] = value
        result["options"][name] = selected
    return result


def user_config(path):
    """Never follow a user preference symlink or mistake an unreadable file for empty."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("CUPS user preferences must be a regular file")
    return user_rows(path.read_text(encoding="utf-8").splitlines() if path.exists() else [])


def user_changes(actual, desired):
    """Return argument vectors only for explicitly differing user settings."""
    changes = []
    for name, options in sorted(desired["options"].items()):
        args = [item for key, value in sorted(options.items()) if actual["options"].get(name, {}).get(key) != value
                for item in ("-o", f"{key}={value}")]
        if args:
            changes.append(["lpoptions", "-h", "localhost", "-p", name, *args])
    if desired["default"] is not None and actual["default"] != desired["default"]:
        changes.append(["lpoptions", "-h", "localhost", "-d", desired["default"]])
    return changes


def reconcile(settings, mode, path, apply=False, run=read_command):
    """Return change status, optionally applying only explicitly selected changes."""
    desired = normalize(settings)
    if mode == "queues":
        if not desired["queues"]:
            return False
        actual = queue_rows(run("lpstat", "-h", "localhost", "-v"))
        changes = queue_changes(actual, desired["queues"])
        if apply:
            for name, uri in sorted(changes.items()):
                run("lpadmin", "-h", "localhost", "-p", name, "-v", uri, "-m", "everywhere", "-E")
        return bool(changes)
    if mode != "user":
        raise ValueError("Invalid CUPS mode")
    if not desired["options"] and desired["default"] is None:
        return False
    actual = user_config(path)
    changes = user_changes(actual, desired)
    if apply and changes:
        known = queue_rows(run("lpstat", "-h", "localhost", "-v"))
        requested = set(desired["options"]) | ({desired["default"]} if desired["default"] else set())
        if not requested <= known.keys():
            raise ValueError("Selected CUPS queue is unavailable")
        for args in changes:
            run(*args)
    return bool(changes)


def main():
    """Private remote status/apply protocol; never print command output or exceptions."""
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status", "apply"))
    parser.add_argument("mode", choices=("queues", "user"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        changed = reconcile(json.load(sys.stdin), args.mode, args.path, args.action == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print("invalid")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
