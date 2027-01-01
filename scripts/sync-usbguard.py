#!/usr/bin/env python3
"""Preview or import active USBGuard policy into group_data/@local.py."""

import argparse
import ast
import pprint
import re
import subprocess
from pathlib import Path


from sync_common import add_sync_arguments, atomic_write, destination, finish, repository_root as find_repository_root, source_lines


def read_policy_file(path):
    """Read policy without elevating the inventory-writing process."""
    try:
        return path.read_text(encoding="utf-8")
    except PermissionError:
        return subprocess.run(
            ["sudo", "--", "cat", "--", str(path)],
            check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout


def parse_daemon_config(source):
    """Extract supported daemon settings; rules come from the live CLI."""
    settings = {}
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError("Malformed USBGuard daemon setting")
        key, value = key.strip(), value.strip()
        if key in settings:
            raise ValueError(f"Duplicate USBGuard daemon setting: {key}")
        settings[key] = value
    implicit = settings.get("ImplicitPolicyTarget", "block")
    present = settings.get("PresentDevicePolicy", "apply-policy")
    if implicit not in ("allow", "block", "reject"):
        raise ValueError("Unsupported ImplicitPolicyTarget")
    if present not in ("allow", "block", "reject", "keep", "apply-policy"):
        raise ValueError("Unsupported PresentDevicePolicy")
    return {"implicit_policy": implicit, "present_device_policy": present}


def list_rules():
    """Read active rules via USBGuard IPC, using the root-authorized CLI."""
    return subprocess.run(
        ["sudo", "--", "usbguard", "list-rules"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout


def parse_rules(source):
    """Strip transient numeric IDs and preserve active rule order."""
    rules = []
    unsupported = []
    for line_number, raw in enumerate(source.splitlines(), start=1):
        rule = raw.strip()
        if not rule or rule.startswith("#"):
            continue
        match = re.fullmatch(r"[0-9]+:?\s+((?:allow|block|reject)(?:\s+.*)?)", rule)
        if not match or "\x00" in rule:
            unsupported.append(str(line_number))
            continue
        rules.append(match.group(1))
    if unsupported:
        raise ValueError("Unsupported USBGuard rule format on output line(s): "
                         + ", ".join(unsupported) + "; inventory unchanged")
    if not rules:
        raise ValueError("Refusing to import an empty USBGuard rule list")
    return rules


def update_inventory(source, settings):
    """Replace only the literal USBGuard assignment, never execute inventory."""
    tree = ast.parse(source)
    matches = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "usbguard"
                for target in node.targets)
    ]
    if len(matches) > 1:
        raise ValueError("Duplicate usbguard assignment")
    current = {"enabled": False}
    if matches:
        node = matches[0]
        if len(node.targets) != 1:
            raise ValueError("usbguard must be a standalone literal assignment")
        current = ast.literal_eval(node.value)
        if not isinstance(current, dict):
            raise ValueError("usbguard must be a literal dictionary")
    if not isinstance(current.get("enabled", False), bool):
        raise ValueError("usbguard.enabled must be a boolean")
    updated = {"enabled": False, **current, **settings}
    if matches and updated == current:
        return source
    assignment = "usbguard = " + pprint.pformat(updated, sort_dicts=False) + "\n"
    if not matches:
        return source.rstrip("\n") + "\n\n" + assignment
    lines = source_lines(source)
    lines[node.lineno - 1:node.end_lineno] = [assignment]
    return "".join(lines)


def write_inventory(path, original, updated):
    """Compatibility helper using shared atomic writing."""
    atomic_write(path, original.encode("utf-8"), updated.encode("utf-8"))


def main(argv=None):
    """Preview by default; apply only to inventory with --write."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_sync_arguments(parser)
    parser.add_argument("--daemon-config", type=Path,
                        default=Path("/etc/usbguard/usbguard-daemon.conf"))
    args = parser.parse_args(argv)
    try:
        inventory = destination(args, find_repository_root())
        original = inventory.read_bytes().decode("utf-8")
        settings = parse_daemon_config(read_policy_file(args.daemon_config))
        settings["rules"] = parse_rules(list_rules())
        updated = update_inventory(original, settings)
        finish(inventory, original, updated, args.write, diff=args.diff, verbose=args.verbose, show_secrets=args.show_secrets)
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"USBGuard sync error: {exc}\n")


if __name__ == "__main__":
    main()
