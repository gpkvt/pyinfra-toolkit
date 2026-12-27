"""Safe literal classification and structured configuration validation."""
import ast
import io
import ipaddress
import math
import re
import tokenize


def sensitive_setting(path):
    """Exclude obvious credentials and private settings from automatic editing."""
    return any(part.startswith("_") or re.search(
        r"password|passwd|passphrase|secret|token|credential|private.?key|api.?key|auth|cookie",
        part, re.IGNORECASE,
    ) for part in path.split("."))


def literal_kind(value):
    """Infer an editor type from a supported literal, never from executable code."""
    kind = None
    if isinstance(value, bool):
        kind = "boolean"
    elif isinstance(value, int):
        kind = "integer"
    elif isinstance(value, float) and math.isfinite(value):
        kind = "number"
    elif isinstance(value, str):
        if not re.search(r"-----BEGIN |://[^/\\s]+:[^/\\s]+@", value):
            if all(char.isprintable() for char in value) and not value.lstrip().startswith(("(", "{", "[")):
                kind = "text"
    elif isinstance(value, list):
        valid_items = all(
            isinstance(item, str) and item.strip() == item and item
            and literal_kind(item) == "text" for item in value
        )
        if valid_items and len(set(value)) == len(value):
            kind = "list"
    return kind

# Dynamic mappings retain their complete keys rather than treating dots as paths.
DYNAMIC_MAPPINGS = {"hostnames", "sysctl", "mullvad_browser_prefs"}


def safe_json_literal(value):
    """Accept only finite, JSON-round-trippable literals without detected secrets."""
    if value is None:
        return True
    if isinstance(value, int) and not isinstance(value, bool):
        return -(2**63) <= value < 2**64
    if isinstance(value, dict):
        return all(isinstance(key, str) and key and key.strip() == key
                   and literal_kind(key) == "text" and not sensitive_setting(key)
                   and safe_json_literal(item) for key, item in value.items())
    if isinstance(value, list):
        return all(safe_json_literal(item) for item in value)
    return literal_kind(value) in {"boolean", "integer", "number", "text"}


def simple_mapping(value):
    """A mapping whose entries fit a key and JSON scalar or flat list tag."""
    return isinstance(value, dict) and safe_json_literal(value) and all(
        re.fullmatch(r"[a-zA-Z0-9_@.:/+%-]+", key)
        and not isinstance(item, dict)
        and (not isinstance(item, list) or all(not isinstance(part, (dict, list)) for part in item))
        for key, item in value.items()
    )


def valid_dynamic_mapping(path, value):
    """Respect the known host and sysctl task value contracts."""
    if not isinstance(value, dict):
        return False
    if path == "hostnames":
        try:
            for key in value:
                ipaddress.ip_address(key)
        except ValueError:
            return False
        return all(isinstance(names, list)
                   and all(isinstance(name, str) and name.strip() for name in names)
                   for names in value.values())
    if path == "sysctl":
        return all(re.fullmatch(r"[a-zA-Z0-9_.-]+", key)
                   and (items := item if isinstance(item, list) else [item])
                   and all(isinstance(part, (str, int)) and not isinstance(part, bool) and str(part) for part in items)
                   for key, item in value.items())
    return True


def unique_literal_keys(node):
    """Reject duplicate or non-string dictionary keys at every nested level."""
    for child in ast.walk(node):
        if isinstance(child, ast.Dict):
            if not all(isinstance(key, ast.Constant) and isinstance(key.value, str) for key in child.keys):
                return False
            keys = [key.value for key in child.keys]
            if len(keys) != len(set(keys)):
                return False
    return True


def has_source_comments(source):
    """Distinguish actual Python comments from hash characters in strings."""
    return any(token.type == tokenize.COMMENT
               for token in tokenize.generate_tokens(io.StringIO(source).readline))


def structured_kind(path, node, value):
    """Choose tags for dynamic flat mappings and JSON for other safe collections."""
    if not isinstance(value, (dict, list)) or not unique_literal_keys(node) or not safe_json_literal(value):
        return None
    if isinstance(value, dict):
        if path in DYNAMIC_MAPPINGS:
            return "mapping" if simple_mapping(value) and valid_dynamic_mapping(path, value) else None
        if not value:
            return "json"
        if any(not re.fullmatch(r"[a-zA-Z0-9_@-]+", key) for key in value):
            return "mapping" if simple_mapping(value) else "json"
    elif literal_kind(value) is None:
        return "json"
    return None
