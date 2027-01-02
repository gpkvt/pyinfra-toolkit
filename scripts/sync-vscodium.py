#!/usr/bin/env python3
"""Preview or import portable VSCodium user settings and extensions."""

import argparse
import ast
import json
import os
import pprint
import re
import subprocess
import time
from pathlib import Path

from sync_common import add_sync_arguments, atomic_write, destination, finish, contains_secret, SECRET_KEY, inventory_mapping, repository_extension_ids, repository_root, report_discovery, report_detail, source_lines

# Match strings before comments so URLs and escaped quotes remain intact.
JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/')
TRAILING_COMMA = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])')
EXTENSION = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+")
PORTABLE = (
    "editor.", "workbench.", "window.", "files.", "search.", "diffEditor.",
    "explorer.", "breadcrumbs.", "outline.", "problems.", "scm.", "git.",
    "terminal.integrated.", "telemetry.", "extensions.", "update.",
    "accessibility.", "debug.", "notebook.", "chat.",
)
PRIVATE = re.compile(
    r"password|secret|token|credential|api.?key|auth|proxy|account|"
    r"machine.?id|session.?id|history|recent|last.?used|timestamp|"
    r"migration|experiment|storage|environment|(?:^|[.])env(?:[.]|$)|"
    r"path|directory|executable|command|shell|profile|endpoint|url|uri",
    re.IGNORECASE,
)
PRIVATE_VALUE = re.compile(
    r"https?://|ssh://|file:|/home/|/Users/|/tmp/|/mnt/|/run/|"
    r"^[/~]|[A-Za-z]:[\\/]|BEGIN .*PRIVATE KEY|"
    r"(?:Bearer\s+|sk-[A-Za-z0-9]|gh[pousr]_[A-Za-z0-9])",
    re.IGNORECASE,
)


def parse_settings(source):
    """Read JSONC without accepting duplicate keys or nonfinite numbers."""
    cleaned = JSONC_TOKEN.sub(
        lambda match: match.group() if match.group().startswith('"') else " ",
        source.lstrip("\ufeff"),
    )
    cleaned = TRAILING_COMMA.sub(
        lambda match: "" if match.group() == "," else match.group(), cleaned
    )
    result = json.loads(cleaned, object_pairs_hook=unique_object)
    if not isinstance(result, dict):
        raise ValueError("VSCodium settings must be a JSON object")
    json.dumps(result, allow_nan=False)
    return result


def unique_object(pairs):
    """Reject ambiguous JSON object keys."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON setting key")
        result[key] = value
    return result


def portable_value(value):
    """Conservatively reject sensitive nested keys and nonportable strings."""
    if isinstance(value, dict):
        return all(not PRIVATE.search(key) and portable_value(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return all(portable_value(item) for item in value)
    return not isinstance(value, str) or not PRIVATE_VALUE.search(value)


def portable_settings(settings):
    """Select known user preference families and language overrides."""
    return {
        key: value for key, value in settings.items()
        if (key.startswith(PORTABLE) or re.fullmatch(r"(?:\[[\w+-]+\])+", key))
        and not PRIVATE.search(key) and portable_value(value)
        and not SECRET_KEY.search(key) and not contains_secret(value)
    }


def installed_extensions():
    """Read the default VSCodium profile's installed extension IDs."""
    output = subprocess.run(
        ["codium", "--list-extensions"], check=True, capture_output=True,
        text=True, timeout=60,
    ).stdout
    extensions = {line.strip().lower() for line in output.splitlines() if line.strip()}
    if not all(EXTENSION.fullmatch(item) for item in extensions):
        raise ValueError("Unexpected VSCodium extension listing")
    return sorted(extensions)


def update_inventory(source, extensions, settings):
    """Update a literal mapping without executing inventory or other assignments."""
    tree = ast.parse(source)
    matches = [
        node for node in tree.body if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "vscodium"
                for target in node.targets)
    ]
    if len(matches) > 1:
        raise ValueError("Duplicate vscodium assignment")
    current = {}
    if matches:
        node = matches[0]
        if len(node.targets) != 1:
            raise ValueError("vscodium must be a standalone literal assignment")
        current = ast.literal_eval(node.value)
        if not isinstance(current, dict):
            raise ValueError("vscodium must be a literal dictionary")
    previous = current.get("settings", {})
    if not isinstance(previous, dict):
        raise ValueError("vscodium.settings must be a dictionary")
    # Keep explicitly configured values not safe to import automatically.
    updated = {**current, "extensions": extensions,
               "settings": {**previous, **settings}}
    if matches and updated == current:
        return source
    assignment = "vscodium = " + pprint.pformat(updated, sort_dicts=False)
    if not matches:
        return source.rstrip("\n") + "\n\n" + assignment + "\n"
    lines = source_lines(source)
    # Preserve any trailing inline comment and refuse other same-line statements.
    last = lines[node.end_lineno - 1]
    suffix = last.encode("utf-8")[node.end_col_offset:].decode("utf-8")
    if suffix.strip() and not suffix.lstrip().startswith("#"):
        raise ValueError("Unexpected statement following vscodium assignment")
    lines[node.lineno - 1:node.end_lineno] = [assignment + (suffix or "\n")]
    return "".join(lines)


def reconcile(path, desired, apply=False):
    """Merge managed keys; compare semantically before writing anything."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Refusing nonregular VSCodium settings file")
    original = path.read_bytes() if path.exists() else None
    current = parse_settings(original.decode("utf-8")) if original is not None else {}
    merged = {**current, **desired}
    if merged == current:
        return False
    if apply:
        updated = (json.dumps(merged, ensure_ascii=False, indent=4, allow_nan=False)
                   + "\n").encode("utf-8")
        atomic_write(path, original, updated)
    return True


def read_saved_settings(path):
    """Read a stable saved JSONC snapshot, retrying concurrent saves."""
    for attempt in range(4):
        try:
            before = path.stat()
            source = path.read_bytes()
            after = path.stat()
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
                before.st_ctime_ns) == (
                    after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
                    after.st_ctime_ns
                ) and len(source) == after.st_size:
                return parse_settings(source.decode("utf-8"))
        except (FileNotFoundError, UnicodeError, ValueError):
            # A save may briefly replace the file or leave incomplete JSONC.
            pass
        if attempt < 3:
            time.sleep(0.05)
    raise ValueError("Could not read stable saved VSCodium settings")


def main(argv=None):  # pylint: disable=too-many-locals
    """Preview by default; internal reconcile mode is used by deployment."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_sync_arguments(parser)
    parser.add_argument("--settings-file", type=Path)
    parser.add_argument("--reconcile", choices=("check", "apply"), help=argparse.SUPPRESS)
    parser.add_argument("--desired", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        settings_file = args.settings_file or (
            Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            / "VSCodium/User/settings.json"
        )
        if args.reconcile:
            desired = parse_settings(args.desired)
            changed = reconcile(settings_file, desired, apply=args.reconcile == "apply")
            print("drift" if changed else "unchanged")
            return
        if os.getuid() == 0:
            raise ValueError("Run synchronization as the desktop user, not root")
        inventory = destination(args, repository_root())
        original = inventory.read_bytes().decode("utf-8")
        settings = read_saved_settings(settings_file)
        selected = portable_settings(settings)
        withheld = {f'vscodium.settings.{key}': value for key, value in settings.items()
                    if SECRET_KEY.search(key) or contains_secret(value)}
        discovered = installed_extensions()
        local_ids = repository_extension_ids(Path(__file__).resolve().parents[1])
        extensions = [item for item in discovered if item not in local_ids]
        updated = update_inventory(original, extensions, selected)
        before = inventory_mapping(original, "vscodium")
        excluded = local_ids.intersection(discovered)
        excluded.update(item.split("@", 1)[0].lower()
                        for item in before.get("extensions", [])
                        if item.split("@", 1)[0].lower() in local_ids)
        report_discovery(args, f"Repository-owned extensions excluded: {len(excluded)}")
        for identifier in sorted(excluded):
            report_detail(args, f"  Local extension: {identifier}")
        report_discovery(args, f"Settings excluded by portability filter: {len(settings) - len(selected)}")
        finish(inventory, original, updated, args.write, diff=args.diff, verbose=args.verbose,
               show_secrets=args.show_secrets, withheld=withheld)
    except (OSError, ValueError, TypeError, SyntaxError, subprocess.SubprocessError):
        # Do not include raw settings, CLI output or command arguments in errors.
        parser.exit(1, "VSCodium sync failed; check files, permissions and CLI availability.\n")


if __name__ == "__main__":
    main()
