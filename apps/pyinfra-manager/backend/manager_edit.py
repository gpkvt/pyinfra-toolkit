"""Source-preserving edits of validated literal settings."""
import ast
import io
import json
import math
import re
import tokenize

from manager_support import assignment_index, single_assignment_value
from manager_literals import (
    literal_kind, has_source_comments, safe_json_literal, simple_mapping, valid_dynamic_mapping,
)


class ManagerError(Exception):
    """An expected, user-displayable manager error."""


def setting_node(tree, path):
    """Locate a unique assignment and literal dictionary path without evaluating code."""
    name, *keys = path.split(".")
    matches = assignment_index(tree).get(name, [])
    if not matches:
        return None
    try:
        node = single_assignment_value(matches)
    except ValueError as error:
        raise ManagerError(f"{error}; use the external editor") from error
    for key in keys:
        if not isinstance(node, ast.Dict) or any(
            not isinstance(item, ast.Constant) or not isinstance(item.value, str)
            for item in node.keys
        ):
            raise ManagerError("Computed mapping; use the external editor")
        matches = [value for item, value in zip(node.keys, node.values) if item.value == key]
        if len(matches) > 1:
            raise ManagerError("Duplicate mapping key; use the external editor")
        if not matches:
            return None
        node = matches[0]
    return node


def setting_value(spec, value):
    """Validate a typed, non-secret setting without coercing arbitrary input."""
    kind = spec["kind"]
    if value is None and spec["default"] is None:
        return value
    valid = (
        (kind == "boolean" and isinstance(value, bool))
        or (kind == "integer" and isinstance(value, int) and not isinstance(value, bool) and (spec.get("signed", False) or value >= 0))
        or (kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value))
        or (kind == "text" and literal_kind(value) == "text")
        or (kind == "choice" and value in spec["choices"])
        or (kind == "list" and literal_kind(value) == "list")
        or (kind == "mapping" and simple_mapping(value)
            and valid_dynamic_mapping(spec.get("path", ""), value))
        or (kind == "json" and type(value) is type(spec["default"])
            and isinstance(value, (dict, list)) and safe_json_literal(value))
    )
    if not valid:
        raise ManagerError(f"Invalid value for {spec['label']}")
    return value


def unique_json_object(pairs):
    """Reject duplicate JSON object keys rather than silently dropping data."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def requested_setting_value(spec, value):
    """Accept the editor's raw JSON so duplicate keys are detected before saving."""
    if spec["kind"] in {"mapping", "json"} and isinstance(value, str):
        try:
            value = json.loads(value, object_pairs_hook=unique_json_object)
        except (ValueError, RecursionError) as error:
            raise ManagerError(f"Invalid JSON for {spec['label']}") from error
    return setting_value(spec, value)


def same_setting_value(spec, left, right):
    """Distinguish JSON booleans, integers and floats, including nested values."""
    if spec["kind"] in {"mapping", "json"}:
        return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)
    return left == right


def mapping_entry(node, key):
    """Find a validated mapping entry and its source without interpreting Python."""
    for key_node, value_node in zip(node.keys, node.values):
        if key_node.value == key:
            return key_node, value_node
    raise ManagerError("Mapping entry changed; reload settings")


def remove_mapping_entry(source, node, key_node, value_node):
    """Remove only one key/value and its following comma, leaving other comments."""
    encoded = source.encode("utf-8")
    lines = encoded.splitlines(keepends=True)
    start = sum(map(len, lines[:key_node.lineno - 1])) + key_node.col_offset
    end = sum(map(len, lines[:value_node.end_lineno - 1])) + value_node.end_col_offset
    limit = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    if has_source_comments("{" + encoded[start:end].decode("utf-8") + "}"):
        raise ManagerError("Mapping entry contains comments; use the external editor")
    comma = re.match(rb"[ \t\r\n]*,", encoded[end:limit])
    if comma:
        comma_position = end + comma.end() - 1
        encoded = encoded[:comma_position] + encoded[comma_position + 1:]
    elif key_node is not node.keys[-1]:
        raise ManagerError("Cannot remove mapping entry without changing comments")
    return (encoded[:start] + encoded[end:]).decode("utf-8")


def _replace_mapping_entries(source, spec, old, value):
    """Update or remove existing keys without rewriting unrelated entries."""
    for key in old:
        if key in value and same_setting_value(spec, old[key], value[key]):
            continue
        node = setting_node(ast.parse(source), spec["path"])
        key_node, value_node = mapping_entry(node, key)
        if key not in value:
            source = remove_mapping_entry(source, node, key_node, value_node)
        elif not same_setting_value(spec, old[key], value[key]):
            if has_source_comments(ast.get_source_segment(source, value_node)):
                raise ManagerError("Mapping value contains comments; use the external editor")
            source = replace_node(source, value_node, repr(value[key]))
    return source


def _ensure_mapping_trailing_comma(source, spec, node):
    """Add a comma after the last mapping value only when syntax requires it."""
    if not node.keys:
        return source, node
    last = node.values[-1]
    encoded = source.encode("utf-8")
    lines = encoded.splitlines(keepends=True)
    end = sum(map(len, lines[:last.end_lineno - 1])) + last.end_col_offset
    limit = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    tail = encoded[end:limit].decode("utf-8")
    tokens = [token for token in tokenize.generate_tokens(io.StringIO("{" + tail).readline)
              if token.type == tokenize.OP]
    if any(token.string == "," for token in tokens):
        return source, node
    source = insert_at(source, last.end_lineno, last.end_col_offset, ",")
    return source, setting_node(ast.parse(source), spec["path"])


def _mapping_addition_text(source, node, additions):
    """Render insertion indentation for multiline and inline mapping literals."""
    closing = source.split("\n")[node.end_lineno - 1]
    prefix = closing.encode("utf-8")[:node.end_col_offset - 1].decode("utf-8")
    if not prefix.strip():
        indent = prefix + "    "
        if node.keys:
            last_key = node.keys[-1]
            line = source.split("\n")[last_key.lineno - 1]
            candidate = line.encode("utf-8")[:last_key.col_offset].decode("utf-8")
            if not candidate.strip():
                indent = candidate
        return insert_at(source, node.end_lineno, 0,
                         indent + (",\n" + indent).join(additions) + ",\n")
    insertion = (" " if node.keys else "") + ", ".join(additions)
    return insert_at(source, node.end_lineno, node.end_col_offset - 1, insertion)


def _append_mapping_entries(source, spec, additions):
    """Append new keys while preserving original mapping formatting."""
    node = setting_node(ast.parse(source), spec["path"])
    source, node = _ensure_mapping_trailing_comma(source, spec, node)
    return _mapping_addition_text(source, node, additions)


def replace_mapping(source, spec, old, value):
    """Edit dictionary entries individually, preserving unchanged source and comments."""
    source = _replace_mapping_entries(source, spec, old, value)
    additions = [f"{key!r}: {item!r}" for key, item in value.items() if key not in old]
    return _append_mapping_entries(source, spec, additions) if additions else source


def insert_at(source, line, column, value):
    encoded = source.encode("utf-8")
    offset = sum(map(len, encoded.splitlines(keepends=True)[:line - 1])) + column
    return (encoded[:offset] + value.encode("utf-8") + encoded[offset:]).decode("utf-8")


def replace_node(source, node, replacement):
    encoded = source.encode("utf-8")
    lines = encoded.splitlines(keepends=True)
    start = sum(map(len, lines[:node.lineno - 1])) + node.col_offset
    end = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    return (encoded[:start] + replacement.encode("utf-8") + encoded[end:]).decode("utf-8")
