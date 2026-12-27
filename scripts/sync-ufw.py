#!/usr/bin/env python3
"""Preview or import unmanaged UFW rules into inventory without changing the firewall."""

import argparse
import ast
import hashlib
import re
import shlex
import subprocess

from sync_common import add_sync_arguments, contains_secret, destination, finish, report_discovery, repository_root

APPLICATIONS = {"chromecast-dlna": "cast", "kdeconnect": "kdeconnect",
                "localsend": "localsend", "ssh": "22/tcp"}


def read_rules():
    """Read configured user commands even when UFW is inactive."""
    return subprocess.run(
        ["sudo", "--", "env", "LC_ALL=C", "ufw", "show", "added"],
        check=True, capture_output=True, text=True, timeout=60,
    ).stdout


def rule_identity(action, arguments):
    """Normalize direction, unrestricted source/destination and simple ports."""
    tokens = shlex.split(arguments)
    if len(tokens) >= 2 and tokens[-2] == "comment":
        tokens = tokens[:-2]
    if tokens and tokens[0] == "in":
        tokens.pop(0)
    if tokens[:2] == ["from", "any"]:
        tokens = tokens[2:]
    if tokens[:3] == ["to", "any", "port"]:
        tokens = tokens[3:]
    elif tokens[:3] == ["to", "any", "app"]:
        tokens = tokens[3:]
    if len(tokens) == 3 and tokens[1] == "proto" and tokens[2] in ("tcp", "udp"):
        tokens = [tokens[0] + "/" + tokens[2]]
    if len(tokens) == 1 and tokens[0].lower() in APPLICATIONS.values():
        tokens[0] = tokens[0].lower()
    return action.lower(), tuple(tokens)


def samba_port(spec, protocol):
    """Recognize Samba service names and numeric port lists or ranges."""
    ports, separator, suffix = spec.lower().partition("/")
    if separator:
        protocol = suffix
    if ports in {"samba", "smb", "microsoft-ds", "netbios-ssn", "netbios-ns", "netbios-dgm"}:
        return True
    targets = {"tcp": {139, 445}, "udp": {137, 138}}.get(protocol, {137, 138, 139, 445})
    for part in ports.split(","):
        if not re.fullmatch(r"[0-9]{1,5}(?::[0-9]{1,5})?", part):
            continue
        low, _, high = part.partition(":")
        if any(int(low) <= port <= int(high or low) for port in targets):
            return True
    return False


def samba_allowance(action, arguments):
    """Exclude incoming Samba allowances independently of configured networks."""
    if action.lower() != "allow":
        return False
    tokens = shlex.split(arguments)
    if len(tokens) >= 2 and tokens[-2] == "comment":
        tokens = tokens[:-2]
    if not tokens or tokens[0] == "out":
        return False
    protocol = tokens[tokens.index("proto") + 1] if "proto" in tokens[:-1] else ""
    if "to" in tokens or "from" in tokens:
        # Only destination ports or applications open a local SMB service.
        destination_tokens = tokens[tokens.index("to") + 1:] if "to" in tokens else []
        for index, token in enumerate(destination_tokens[:-1]):
            if token in {"port", "app"} and samba_port(destination_tokens[index + 1], protocol):
                return True
        return False
    if tokens[0] == "in":
        tokens = tokens[1:]
    if tokens[:1] == ["on"]:
        tokens = tokens[2:]
    return bool(tokens and samba_port(tokens[0], protocol))


def literal_config(source, name):
    """Reject ambiguous or computed managed mappings rather than execute inventory."""
    tree = ast.parse(source)
    nodes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == name:
            nodes.append(node)
    matches = [
        node for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
    ]
    if not nodes:
        return {}, None
    if len(nodes) != 1 or len(matches) != 1:
        raise ValueError(f"Cannot safely resolve {name} assignment")
    value = ast.literal_eval(matches[0].value)
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a literal dictionary")
    if any(isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
           and isinstance(node.value, ast.Name) and node.value.id == name
           for node in ast.walk(tree)):
        raise ValueError(f"Cannot safely resolve modified {name} mapping")
    if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
           and isinstance(node.func.value, ast.Name) and node.func.value.id == name
           for node in ast.walk(tree)):
        raise ValueError(f"Cannot safely resolve method calls on {name}")
    return value, matches[0].value


def _managed_rule(config, name):
    """Convert one supported UFW inventory declaration into a canonical rule."""
    if name == "enabled" and isinstance(config, bool):
        return None
    if isinstance(config, dict):
        return rule_identity(config["action"], config["rule"])
    if name in APPLICATIONS and config in ("Allow", "Deny"):
        return rule_identity(config, APPLICATIONS[name])
    raise ValueError("Unsupported configured UFW rule")


def _source_managed_rules(source, reserved):
    """Parse one literal UFW mapping and record all declared names."""
    rules, _ = literal_config(source, "ufw")
    if reserved is not None:
        reserved.update(rules)
    result = set()
    for name, config in rules.items():
        identity = _managed_rule(config, name)
        if identity is not None:
            result.add(identity)
    return result


def managed_rules(root, inventory, original, *, reserved=None):
    """Collect declared firewall rules conservatively."""
    paths = sorted((root / "group_data").glob("*.py"))
    sources = [original]
    sources.extend(path.read_text(encoding="utf-8") for path in paths
                   if path.resolve() != inventory.resolve())
    managed = set()
    for source in sources:
        managed.update(_source_managed_rules(source, reserved))
    return managed


def profile_names(root):
    """Discover repository-managed application profile names."""
    names = set()
    for path in (root / "files/ufw").iterdir():
        if path.is_file():
            names.update(match.lower() for match in
                         re.findall(r"^\[([^\]\n]+)\]\s*$", path.read_text(), re.MULTILINE))
    return names


def select_rules(source, managed, profiles):
    """Return unique supported unmanaged rules in CLI order and exclusion counts."""
    selected = {}
    counts = {"managed": 0, "unsupported": 0, "duplicate": 0}
    for line in source.splitlines():
        line = line.strip()
        if not line or line.startswith("Added user rules ("):
            continue
        try:
            tokens = shlex.split(line)
        except ValueError:
            counts["unsupported"] += 1
            continue
        if (len(tokens) < 3 or tokens[0] != "ufw" or tokens[1] not in ("allow", "deny")
                or any(token.startswith("-") or any(ord(char) < 32 for char in token)
                       for token in tokens[2:])):
            counts["unsupported"] += 1
            continue
        action, arguments = tokens[1], shlex.join(tokens[2:])
        identity = rule_identity(action, arguments)
        if samba_allowance(action, arguments):
            counts["managed"] += 1
        elif identity in managed or any(token.lower() in profiles for token in identity[1]):
            counts["managed"] += 1
        elif identity in selected:
            counts["duplicate"] += 1
        elif not identity[1]:
            counts["unsupported"] += 1
        else:
            selected[identity] = {"action": action.title(), "rule": arguments}
    return list(selected.values()), counts


def obsolete_rules(source, live):
    """Find absent selected-inventory rules only after a complete supported read."""
    lines = [line.strip() for line in live.splitlines() if line.strip()]
    if not lines or lines[0] != "Added user rules (see 'ufw status' for running firewall):":
        raise ValueError("Unrecognized UFW output; refusing removals")
    if lines[1:] == ["None"]:
        lines = lines[:1]
    identities = set()
    for line in lines[1:]:
        tokens = shlex.split(line)
        if (len(tokens) < 3 or tokens[0] != "ufw" or tokens[1] not in {"allow", "deny"}
                or any(token.startswith("-") for token in tokens[2:])):
            raise ValueError("Unsupported UFW output; refusing removals")
        identity = rule_identity(tokens[1], shlex.join(tokens[2:]))
        if not identity[1]:
            raise ValueError("Empty UFW rule; refusing removals")
        identities.add(identity)
    current, _ = literal_config(source, "ufw")
    obsolete = set()
    for name, config in current.items():
        if isinstance(config, dict):
            action, rule = config["action"], config["rule"]
        elif name in APPLICATIONS and config in ("Allow", "Deny"):
            action, rule = config, APPLICATIONS[name]
        else:
            continue
        if not samba_allowance(action, rule) and rule_identity(action, rule) not in identities:
            obsolete.add(name)
    return obsolete


def _mapping_removal_spans(source, node, names):
    """Find exact key/value source spans and adjacent commas for selected entries."""
    raw = source.encode("utf-8")
    lines = raw.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    spans = []
    for key, value in zip(node.keys, node.values):
        if ast.literal_eval(key) not in names:
            continue
        start = offsets[key.lineno - 1] + key.col_offset
        end = offsets[value.end_lineno - 1] + value.end_col_offset
        comma = re.match(rb"\s*,", raw[end:])
        if comma:
            end += comma.end()
        spans.append((start, end))
    return raw, spans


def _remove_spans(raw, spans):
    """Apply validated mapping removals from the end of source to the beginning."""
    for start, end in reversed(spans):
        raw = raw[:start] + raw[end:]
    return raw.decode("utf-8")


def remove_inventory_rules(source, names):
    """Remove only selected literal entries, retaining unrelated source and comments."""
    if not names:
        return source
    current, node = literal_config(source, "ufw")
    raw, spans = _mapping_removal_spans(source, node, names)
    updated = _remove_spans(raw, spans)
    expected = {key: value for key, value in current.items() if key not in names}
    if literal_config(updated, "ufw")[0] != expected:
        raise ValueError("Unable to safely remove UFW inventory entries")
    return updated


def _inventory_additions(additions, occupied):
    """Choose stable names and render only additions not already reserved."""
    entries = {}
    for config in additions:
        tokens = shlex.split(config["rule"])
        comment = tokens[-1] if len(tokens) >= 2 and tokens[-2] == "comment" else ""
        digest = hashlib.sha256(repr(rule_identity(config["action"], config["rule"])).encode())
        name = "manual-" + digest.hexdigest()[:16]
        if (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,79}", comment)
                and comment not in occupied and not contains_secret(comment)):
            name = comment
            config = {**config, "rule": shlex.join(tokens[:-2])}
        if name in occupied:
            raise ValueError("Generated UFW rule name conflicts with existing configuration")
        occupied.add(name)
        entries[name] = config
    return entries


def update_inventory(source, additions, *, reserved=()):
    """Append custom entries without rewriting existing inventory text or comments."""
    current, node = literal_config(source, "ufw")
    if not additions:
        return source
    occupied = set(current) | set(reserved) | set(APPLICATIONS) | {"enabled"}
    entries = _inventory_additions(additions, occupied)
    lines = [f"    {name!r}: {config!r},\n" for name, config in entries.items()]
    if node is None:
        return source.rstrip("\n") + "\n\nufw = {\n" + "".join(lines) + "}\n"
    # Insert after the opening brace; existing rule ordering and comments stay intact.
    raw = source.encode("utf-8")
    offset = sum(len(line) for line in raw.splitlines(keepends=True)[:node.lineno - 1])
    offset += node.col_offset + 1
    updated = raw[:offset] + ("\n" + "".join(lines)).encode() + raw[offset:]
    return updated.decode("utf-8")


def main(argv=None):
    """Preview by default; never apply UFW commands."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_sync_arguments(parser)
    parser.add_argument("--remove", action="store_true",
                        help="Also remove absent rules from the selected inventory; never change UFW")
    args = parser.parse_args(argv)
    try:
        root = repository_root()
        inventory = destination(args, root)
        original = inventory.read_bytes().decode("utf-8")
        reserved = set()
        managed = managed_rules(root, inventory, original, reserved=reserved)
        live = read_rules()
        try:
            obsolete = obsolete_rules(original, live)
        except ValueError:
            if args.remove:
                raise
            print("Warning: unable to determine obsolete UFW rules from firewall output; no removals proposed.")
            obsolete = set()
        if obsolete and not args.remove:
            print(f"Warning: {len(obsolete)} inventory UFW rule(s) absent from the firewall; "
                  "preserved. Use --remove to preview removal (add --write to apply).")
        removals = obsolete if args.remove else set()
        additions, counts = select_rules(live, managed, profile_names(root))
        updated = update_inventory(remove_inventory_rules(original, removals), additions, reserved=reserved)
        if args.remove:
            report_discovery(args, f"UFW rules: {len(removals)} obsolete to remove.")
        report_discovery(args, f"UFW rules: {len(additions)} to import, {counts['managed']} managed/excluded, "
              f"{counts['duplicate']} duplicates, {counts['unsupported']} unsupported/skipped.")
        if counts["unsupported"]:
            print("Warning: unsupported rules were left untouched; review them using ufw show added.")
        finish(inventory, original, updated, args.write, diff=args.diff, verbose=args.verbose, show_secrets=args.show_secrets)
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, subprocess.SubprocessError):
        parser.exit(1, "UFW sync failed; check inventory mappings, permissions and UFW availability.\n")


if __name__ == "__main__":
    main()
