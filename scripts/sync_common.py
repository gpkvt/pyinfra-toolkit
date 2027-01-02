"""Shared safe inventory synchronization primitives."""

from argparse import BooleanOptionalAction
import ast
import difflib
from hashlib import sha256
import json
import os
import re
import sys
import tempfile
from pathlib import Path

# Direct script execution places scripts/, not the checkout, on sys.path.
# Shared deployment helpers live in helpers/ to avoid collision with tasks/scripts.py.
if "__file__" in globals():
    _checkout = str(Path(__file__).resolve().parents[1])
    if _checkout not in sys.path:
        sys.path.insert(0, _checkout)


def source_lines(source):
    """Split text at the line breaks the Python parser counts.

    str.splitlines() also breaks at characters such as form feed and U+2028,
    which would shift every later AST line number.
    """
    return [line.decode("utf-8") for line in source.encode("utf-8").splitlines(keepends=True)]


def repository_root():
    """Find a checkout from the current directory or installed script."""
    for root in (Path.cwd(), *Path.cwd().parents, *Path(__file__).resolve().parents,
                 Path.home() / "pyinfra"):
        if (root / "group_data").is_dir() and (root / "deploy.py").is_file():
            return root
    return Path.cwd()


def atomic_write(path, original, updated):
    """Replace only changed regular files, preserving mode and ownership."""
    if original == updated:
        return
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Refusing nonregular destination")
    current = path.read_bytes() if path.exists() else None
    if current != original:
        raise ValueError("Destination changed during synchronization")
    metadata = path.stat() if current is not None else None
    if metadata and metadata.st_uid != os.getuid():
        raise ValueError("Destination must belong to the current user")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".pyinfra-vscodium-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if metadata:
                if os.fstat(stream.fileno()).st_gid != metadata.st_gid:
                    os.fchown(stream.fileno(), -1, metadata.st_gid)
                os.fchmod(stream.fileno(), metadata.st_mode & 0o777)
            stream.write(updated)
        if path.is_symlink() or (path.read_bytes() if path.exists() else None) != original:
            raise ValueError("Destination changed during synchronization")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def add_sync_arguments(parser, default="local", *, aliases=()):
    """Configure common preview and destination options."""
    parser.add_argument("--target", choices=("local", "workstation"), default=default,
                        help="Inventory destination: local = group_data/@local.py; workstation = "
                             "group_data/workstation.py (default: %(default)s)")
    parser.add_argument("--inventory", *aliases, type=Path, metavar="PATH",
                        help="Override --target with an existing regular inventory file")
    parser.add_argument("--diff", action=BooleanOptionalAction, default=True,
                        help="Show grouped, sanitized changes instead of counts (enabled by default)")
    parser.add_argument("--verbose", action=BooleanOptionalAction, default=True,
                        help="Show discovery and exclusion diagnostics (enabled by default)")
    parser.add_argument("--show-secrets", action="store_true",
                        help="Explicitly allow printing detected sensitive values; never import them or edit vaults")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--write", action="store_true", help="Write proposed changes to inventory only; never deploy")
    modes.add_argument("--dry-run", action="store_true", help="Preview without writing (default when neither mode is specified)")


def report_discovery(args, message):
    """Show routine discovery summaries except in diff-only mode."""
    if getattr(args, "verbose", False) or not getattr(args, "diff", False):
        print(message)


def report_detail(args, message):
    """Show routine per-item diagnostics when verbose reporting is enabled."""
    if getattr(args, "verbose", False):
        print(message)


def destination(args, root):
    """Select an existing, nonsymlinked inventory."""
    path = args.inventory or root / "group_data" / (
        "@local.py" if args.target == "local" else "workstation.py"
    )
    if path.is_symlink() or not path.is_file():
        raise ValueError("Inventory must be an existing regular file")
    return path


def finish(path, original, updated, write, **report_options):
    """Report a privacy-safe preview or atomically apply changed inventory."""
    blocked = sensitive_changes(original, updated)
    report_sensitive({**(report_options.get('withheld') or {}), **blocked},
                     show_secrets=report_options.get('show_secrets', False))
    if blocked:
        print("Synchronization blocked: proposed inventory contains sensitive data; no file written.")
        raise ValueError("Sensitive inventory changes refused")
    diff_only = report_options.get("diff", False) and not report_options.get("verbose", False)
    if not diff_only or original != updated or write:
        print(f"Inventory: {path.resolve()}")
    if original == updated:
        print("No proposed inventory changes." if diff_only and not write else "No changes.")
    else:
        report_inventory_changes(original, updated, diff=report_options.get('diff', False))
        if write:
            atomic_write(path, original.encode("utf-8"), updated.encode("utf-8"))
            print(f"Updated {path}")
        else:
            print(f"Changes proposed for {path}. Preview only; pass --write to apply.")


def inventory_mapping(source, name):
    """Read only the requested literal assignment, never execute inventory."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and target.id == name:
            return ast.literal_eval(node.value)
    return {}


def report_mapping(label, before, after, *, show_keys=False):
    """Report mapping change counts without exposing arbitrary keys or values."""
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    changed = {key for key in before.keys() & after.keys()
               if before[key] != after[key]}
    print(f"{label}: {len(added)} added, {len(removed)} removed, "
          f"{len(changed)} changed, {len(after) - len(added) - len(changed)} unchanged.")
    if show_keys:
        for action, keys in (("Add", added), ("Remove", removed), ("Update", changed)):
            for key in sorted(keys):
                if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9._-]+", key):
                    print(f"  {action}: {key}")
                else:
                    print(f"  {action}: [key redacted]")


def report_extensions(before, after, *, installed=None, normalize=False):
    """Report extension IDs, never URLs, version pins or arbitrary strings."""
    old = {item.split("@", 1)[0].lower() if normalize else item for item in before}
    new = {item.split("@", 1)[0].lower() if normalize else item for item in after}
    discovered = f"{installed} installed, " if installed is not None else ""
    print(f"Extensions: {discovered}{len(old)} configured, {len(new)} proposed, "
          f"{len(new - old)} added, {len(old - new)} removed.")
    for action, identifiers in (("Add", new - old), ("Remove", old - new)):
        for identifier in sorted(identifiers):
            if re.fullmatch(r"[A-Za-z0-9._@+-]+|\\{[0-9A-Fa-f-]{36}\\}", identifier):
                print(f"  {action}: {identifier}")
    if normalize:
        normalized = sum(item != item.lower() for item in before
                         if item.split("@", 1)[0].lower() in new)
        if normalized:
            print(f"  Normalize capitalization: {normalized}")


def repository_extension_ids(root):
    """Discover locally maintained editor extensions from repository manifests."""
    identifiers = set()
    for manifest in sorted((root / "vscode").glob("*/package.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if "vscode" not in data.get("engines", {}):
            continue
        publisher, name = data.get("publisher"), data.get("name")
        if not all(isinstance(part, str) and re.fullmatch(r"[A-Za-z0-9_-]+", part)
                   for part in (publisher, name)):
            raise ValueError(f"Invalid extension identity in {manifest}")
        identifiers.add(f"{publisher}.{name}".lower())
    return identifiers


# Only explicit configuration families are inspected; unrelated inventory is never printed.
SYNC_FIELDS = frozenset({
    "apt_packages", "apt_sources", "flatpak_packages", "flatpak_overrides", "flatpak_remotes", "hostname", "timezone", "locale",
    "editor", "visual_editor", "keyboard", "sysctl", "hostnames", "udev",
    "cron_jobs", "ssh_config", "cosmic", "usbguard", "ufw", "supplementary_groups", "systemd_settings", "systemd_units", "systemd_boot", "desktop", "git_settings", "mounts", "crypttab", "network_profiles", "portable_preferences", "peripherals", "syncthing",
    "vscodium", "mullvad_extensions", "mullvad_browser_prefs", "mullvad_resources", "shell_preferences", "power", "maintenance", "tmux_settings", "mpd", "storage",
})
def safe_label(key):
    """Render literal keys while escaping terminal controls and credential values."""
    if contains_secret(key):
        return "[key redacted]"
    return ascii(key)[1:-1] if isinstance(key, str) else ascii(key)


def is_password_sharing_policy(path, value):
    """Distinguish a typed KDE Connect privacy switch from a password value."""
    return (len(path) == 5 and tuple(path[:2]) == ("portable_preferences", "kdeconnect_plugin_settings")
            and re.fullmatch(r"[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", path[2])
            and tuple(path[3:]) == ("kdeconnect_clipboard", "sendPassword") and isinstance(value, bool))


def display_value(path, value):
    """Render configuration without value allowlists; protect detected credentials."""
    if is_password_sharing_policy(path, value):
        return ascii(value)
    if contains_secret(value) or any(SECRET_KEY.search(part) or part == "[key redacted]" for part in path):
        return "[redacted]"
    if path[0] == "apt_sources" and isinstance(value, str):
        if path[-1] == "public_data" and re.fullmatch(r"(?:[A-Fa-f0-9]{2})+", value):
            data = bytes.fromhex(value)
            return f"[public key data: {len(data)} bytes, SHA-256 {sha256(data).hexdigest()}]"
        if path[-1] == "inline_key" and value.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----"):
            data = value.encode("utf-8")
            return f"[inline public key: {len(data)} bytes, SHA-256 {sha256(data).hexdigest()}]"
    if path[0] == "ufw" and isinstance(value, dict) and set(value) == {"action", "rule"}:
        action, rule = value["action"], value["rule"]
        if isinstance(action, str) and isinstance(rule, str):
            return f"{ascii(action)[1:-1]} {ascii(rule)[1:-1]}"
    return ascii(value)


def sync_expressions(source):
    """Collect AST expressions for supported top-level assignments, without evaluating others."""
    result = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and target.id in SYNC_FIELDS:
            result[target.id] = node.value
    return result


def sequence_changes(before, after, path):
    """Report ordered list edits without comparing redacted representations."""
    # Match by exact type/value representation, not by sanitized text.
    matcher = difflib.SequenceMatcher(a=[repr(item) for item in before],
                                      b=[repr(item) for item in after], autojunk=False)
    for tag, i, j, k, end in matcher.get_opcodes():
        if tag == "equal":
            continue
        for index in range(i, j):
            yield from changed_entries(before[index], MISSING, (*path, f"[{index + 1}]"))
        for index in range(k, end):
            yield from changed_entries(MISSING, after[index], (*path, f"[{index + 1}]"))


def _ufw_entry_changes(before, after, path):
    """Report one canonical UFW rule identity change."""
    action = "Add" if before is MISSING else "Remove" if after is MISSING else "Update"
    yield (action, ".".join(path),
           "" if before is MISSING else display_value(path, before),
           "" if after is MISSING else display_value(path, after))


def _mapping_changes(before, after, path):
    """Recursively report selected dictionary entry changes."""
    for key in before.keys() | after.keys():
        yield from changed_entries(before.get(key, MISSING), after.get(key, MISSING),
                                   (*path, safe_label(key)))


def _sequence_changes(before, after, path):
    """Report package/extension set changes or ordered sequence edits."""
    if path in {("apt_packages",), ("flatpak_packages",), ("vscodium", "extensions")} and all(
        isinstance(item, str) for item in before + after
    ):
        for item in sorted(set(before) - set(after)):
            yield "Remove", ".".join(path), display_value(path, item), ""
        for item in sorted(set(after) - set(before)):
            yield "Add", ".".join(path), "", display_value(path, item)
    else:
        yield from sequence_changes(before, after, path)


def _empty_container_changes(before, after, path):
    """Expand container creation/removal into meaningful leaf changes."""
    if before is MISSING:
        yield from changed_entries(type(after)(), after, path)
        if not after:
            yield "Add", ".".join(path), "", "[empty]"
    else:
        yield from changed_entries(before, type(before)(), path)
        if not before:
            yield "Remove", ".".join(path), "[empty]", ""


def _scalar_change(before, after, path):
    """Render one scalar addition, removal or update with safe value formatting."""
    action = "Add" if before is MISSING else "Remove" if after is MISSING else "Update"
    yield (action, ".".join(path),
           "" if before is MISSING else display_value(path, before),
           "" if after is MISSING else display_value(path, after))


def changed_entries(before, after, path):
    """Yield semantic changes, including ordered sequence edits and redacted values."""
    if type(before) is type(after) and before == after:
        return
    if path[0] == "ufw" and len(path) == 2 and (
        isinstance(before, dict) or isinstance(after, dict)
    ):
        yield from _ufw_entry_changes(before, after, path)
    elif isinstance(before, dict) and isinstance(after, dict):
        yield from _mapping_changes(before, after, path)
    elif isinstance(before, list) and isinstance(after, list):
        yield from _sequence_changes(before, after, path)
    elif before is MISSING and isinstance(after, (dict, list)):
        yield from _empty_container_changes(before, after, path)
    elif after is MISSING and isinstance(before, (dict, list)):
        yield from _empty_container_changes(before, after, path)
    else:
        yield from _scalar_change(before, after, path)
MISSING = object()


def render_changes(name, entries, *, diff):
    """Render a section once, with counts or meaningful sanitized details."""
    if not entries:
        return
    if not diff:
        counts = ", ".join(
            f"{count} {label}" for action, label in (
                ("Add", "added"), ("Remove", "removed"), ("Update", "changed")
            ) if (count := sum(entry[0] == action for entry in entries))
        )
        print(f"{name}: {counts}")
        return
    print(f"{name}:")
    for action, path, previous, current in entries:
        label = path.removeprefix(name + ".")
        if action == "Update":
            detail = "changed (value hidden)" if previous == current == "[redacted]" else f"{previous} -> {current}"
            print(f"  {label}: {detail}")
        else:
            sign = "+" if action == "Add" else "-"
            value = current if action == "Add" else previous
            if path == name or (name == "ufw" and re.fullmatch(r"manual-[a-f0-9]{16}", label)
                                and value != "[redacted]"):
                print(f"  {sign} {value}")
            elif value == "[redacted]":
                print(f"  {sign} {label} (value hidden)")
            else:
                print(f"  {sign} {label}: {value}")


def report_inventory_changes(original, updated, *, diff=False):
    """Compare changed literal fields only, never emit a raw source diff."""
    old, new = sync_expressions(original), sync_expressions(updated)
    count = 0
    for name in sorted(old.keys() | new.keys()):
        if name in old and name in new and ast.dump(old[name]) == ast.dump(new[name]):
            continue
        try:
            before = ast.literal_eval(old[name]) if name in old else MISSING
            after = ast.literal_eval(new[name]) if name in new else MISSING
        except (ValueError, TypeError, SyntaxError):
            print(f"{name}: changed (nonliteral value hidden)")
            count += 1
            continue
        entries = sorted(changed_entries(before, after, (name,)))
        count += len(entries)
        render_changes(name, entries, diff=diff)
    if not count:
        print("No supported semantic changes (formatting, ordering or comments only).")


# Credentials are distinct from values redacted merely for privacy in ordinary reports.
SECRET_KEY = re.compile(
    r"password|passwd|passphrase|secret|token|credential|api[._-]?key|"
    r"private[._-]?key|preshared[._-]?key|access[._-]?key|client[._-]?secret", re.I
)
SECRET_VALUE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----|"
    r"(?:https?|ssh|ftp)://[^/\s@]+:[^/\s@]+@|"
    r"\bBearer\s+[A-Za-z0-9._~+/-]+|"
    r"\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}|"
    r"(?:password|passwd|passphrase|secret|token|credential|api[._-]?key)"
    r"\s*[:=]\s*[^\s,;]+", re.I
)


def contains_secret(value):
    """Recognize common credential markers recursively; never print them."""
    if isinstance(value, dict):
        return any(SECRET_KEY.search(str(key)) or contains_secret(key) or contains_secret(item)
                   for key, item in value.items())
    if isinstance(value, (tuple, list, set)):
        return any(contains_secret(item) for item in value)
    return isinstance(value, str) and bool(SECRET_VALUE.search(value))


def sensitive_changes(original, updated):
    """Find newly introduced or modified suspicious values, not unrelated existing data."""
    old, new = sync_expressions(original), sync_expressions(updated)
    blocked = {}
    for name in sorted(new):
        if name in old and ast.dump(old[name]) == ast.dump(new[name]):
            continue
        try:
            before = ast.literal_eval(old[name]) if name in old else MISSING
            after = ast.literal_eval(new[name])
        except (ValueError, SyntaxError, TypeError):
            continue
        blocked.update(find_sensitive(before, after, (name,)))
    return blocked


def find_sensitive(before, after, path):
    """Traverse changed values, retaining suspicious data only in process memory."""
    if type(before) is type(after) and before == after:
        return
    if isinstance(after, dict):
        previous = before if isinstance(before, dict) else {}
        for key, value in after.items():
            label = (*path, safe_label(key))
            if key in previous and previous[key] == value:
                continue
            if is_password_sharing_policy(label, value):
                continue
            if SECRET_KEY.search(str(key)) or contains_secret(key):
                yield ".".join(label), value
            else:
                yield from find_sensitive(previous.get(key, MISSING), value, label)
    elif isinstance(after, (list, tuple)):
        previous = before if isinstance(before, (list, tuple)) else ()
        for index, value in enumerate(after, 1):
            if value not in previous:
                yield from find_sensitive(MISSING, value, (*path, f"[{index}]"))
    elif contains_secret(after):
        yield ".".join(path), after


def report_sensitive(values, *, show_secrets=False):
    """Ask before displaying withheld values; never write a vault or plaintext export."""
    if not values:
        return
    print(f"Sensitive settings withheld: {len(values)}")
    for key in sorted(values):
        print(f"  Withheld: {key}")
    print("Sensitive values are not imported into plaintext inventory.")
    print("To store manually: from the repository root run gpg-vault edit "
          "(or gpg-vault create if no vault exists). See docs/secrets.md.")
    print("The following settings have no automatic encrypted deployment mapping; "
          "do not add them as active deployment secrets without a supported consumer.")
    print("WARNING: displaying values exposes them to terminal scrollback and captured logs.")
    if not show_secrets and sys.stdin.isatty() and sys.stdout.isatty():
        try:
            show_secrets = input("Display withheld values for manual vault storage? [y/N]: ").strip().lower() in {"y", "yes"}
        except (EOFError, KeyboardInterrupt):
            show_secrets = False
    if show_secrets:
        print("Manual encrypted archive data (not an active deployment configuration):")
        print(json.dumps(values, ensure_ascii=True, indent=2, default=repr))
    else:
        print("Values hidden. Use --show-secrets only in a secure terminal.")
