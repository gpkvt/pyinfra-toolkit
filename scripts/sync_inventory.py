"""Shared additive inventory imports for system synchronization utilities."""

import argparse
import ast
import os
import pprint
import stat
import subprocess

from sync_common import add_sync_arguments, destination, finish, repository_root


def read_command(*args):
    """Run a read-only discovery command."""
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=60).stdout


def read_selected_text(path):
    """Read a bounded explicitly selected ordinary file without following symlinks."""
    path = path.absolute()
    if ".." in path.parts or path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Select a regular nonsymlinked configuration file")
    info = path.lstat()
    limit = 65536
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise ValueError("Invalid selected configuration file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        before = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino) != (before.st_dev, before.st_ino) or not stat.S_ISREG(before.st_mode):
            raise ValueError("Selected configuration changed")
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    if len(raw) > limit or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("Selected configuration changed or is too large")
    return raw.decode("utf-8")


def selected_mapping(root, inventory, source, name):
    """Require the selected destination to own a unique literal mapping."""
    current, node = assignment(source, name)
    for path in sorted((root / "group_data").glob("*.py")):
        if path.resolve() != inventory.resolve():
            _, other = assignment(path.read_text(encoding="utf-8"), name)
            if other is not None:
                raise ValueError("Select the inventory declaring " + name)
    if node is None:
        return {}
    if not isinstance(current, dict):
        raise ValueError("Invalid inventory mapping: " + name)
    for mapping in (item for item in ast.walk(node) if isinstance(item, ast.Dict)):
        keys = [ast.literal_eval(key) for key in mapping.keys]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate nested keys in inventory mapping: " + name)
    return current


def assignment(source, name):
    """Locate a unique literal assignment; refuse computed or mutated settings."""
    tree = ast.parse(source)
    matches = [node for node in tree.body if isinstance(node, ast.Assign)
               and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
               and node.targets[0].id == name]
    references = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == name]
    if not matches and not references:
        return None, None
    if len(matches) != 1 or len(references) != 1:
        raise ValueError(f"Ambiguous inventory setting: {name}")
    return ast.literal_eval(matches[0].value), matches[0].value


def configured(root, inventory, source, name):
    """Read relevant local inventory declarations without executing Python."""
    values = []
    for path in sorted((root / "group_data").glob("*.py")):
        if path.resolve() != inventory.resolve():
            value, _ = assignment(path.read_text(encoding="utf-8"), name)
            if value is not None:
                values.append(value)
    value, _ = assignment(source, name)
    if value is not None:
        values.append(value)
    return values


def replace_value(source, name, value):
    """Replace only the selected expression, retaining unrelated source text."""
    old, node = assignment(source, name)
    if old == value:
        return source
    rendered = pprint.pformat(value, sort_dicts=False)
    if node is None:
        return source.rstrip("\n") + f"\n\n{name} = {rendered}\n"
    raw = source.encode("utf-8")
    lines = raw.splitlines(keepends=True)
    start = sum(map(len, lines[:node.lineno - 1])) + node.col_offset
    end = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    return (raw[:start] + rendered.encode("utf-8") + raw[end:]).decode("utf-8")


def merge_additions(source, name, additions):
    """Append missing list items or mapping keys; do not overwrite existing entries."""
    if not additions:
        return source
    old, _ = assignment(source, name)
    if old is None:
        old = type(additions)()
    if type(old) is not type(additions):
        raise ValueError(f"Incompatible inventory setting: {name}")
    if isinstance(old, dict):
        updated = {**old, **{key: val for key, val in additions.items() if key not in old}}
    elif isinstance(old, list):
        updated = list(old)
        for item in additions:
            if item not in updated:
                updated.append(item)
    else:
        raise ValueError("Expected additive list or mapping")
    return replace_value(source, name, updated)


def run_sync(collector, argv=None, options=None):
    """Run a collector with shared preview, destination and atomic-write behavior."""
    parser = argparse.ArgumentParser(
        description=collector.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Preview is the default. Review the proposed changes before using --write. "
               "The running system is not modified.",
    )
    add_sync_arguments(parser)
    if options:
        options(parser)
    args = parser.parse_args(argv)
    try:
        root = repository_root()
        inventory = destination(args, root)
        original = inventory.read_bytes().decode("utf-8")
        args.withheld = {}
        updated = collector(root, inventory, original, args)
        finish(inventory, original, updated, args.write, diff=args.diff, verbose=args.verbose, show_secrets=args.show_secrets,
               withheld=getattr(args, 'withheld', None))
    except (OSError, ValueError, TypeError, KeyError, SyntaxError, subprocess.SubprocessError):
        parser.exit(1, "Synchronization failed; check source availability and literal inventory configuration.\n")
