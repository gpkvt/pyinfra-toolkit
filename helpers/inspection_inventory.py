"""Read literal inventory only for explicit operational health and freshness reports."""

import ast
from collections import Counter
from copy import deepcopy
import os
import subprocess

from helpers import borgmatic_config

UNKNOWN = object()
REPORT_FIELDS = {
    "username", "homedir", "hostname", "backup", "storage", "limusic", "proton",
    "caddy_versions", "caddy_config", "caddy_enabled", "docker", "docker_sablier",
    "zsh", "zplug_plugins", "tmux",
} | set(borgmatic_config.CONTEXT)


def checked_literal(node):
    """Refuse duplicate literal dictionary keys at every nesting level."""
    for mapping in (child for child in ast.walk(node) if isinstance(child, ast.Dict)):
        seen = set()
        for key in mapping.keys:
            if key is None:
                raise ValueError("Computed mapping")
            value = ast.literal_eval(key)
            if value in seen:
                raise ValueError("Ambiguous duplicate dictionary key")
            seen.add(value)
    return ast.literal_eval(node)


class IdentityExpressions(ast.NodeTransformer):
    """Substitute only previously resolved, immutable account strings."""

    def __init__(self, identities):
        self.identities = identities

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in self.identities:
            return ast.Constant(self.identities[node.id])
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Add) and all(
            isinstance(part, ast.Constant) and isinstance(part.value, str)
            for part in (node.left, node.right)
        ):
            return ast.Constant(node.left.value + node.right.value)
        return node

    def visit_JoinedStr(self, node):
        parts = []
        for part in node.values:
            if isinstance(part, ast.FormattedValue) and part.conversion == -1 and part.format_spec is None:
                part = self.visit(part.value)
            if not isinstance(part, ast.Constant) or not isinstance(part.value, str):
                raise ValueError("Unsupported string interpolation")
            parts.append(part.value)
        return ast.Constant("".join(parts))


def _identity_store_counts(trees, identity_fields):
    """Count account identity stores/deletes across the selected inventory files."""
    return Counter(
        node.id for syntax in trees for node in ast.walk(syntax)
        if isinstance(node, ast.Name) and node.id in identity_fields
        and isinstance(node.ctx, (ast.Store, ast.Del))
    )


def _scan_inventory_file(syntax, selected, identity_fields, identity_stores, result):
    """Resolve literal declarations and simple references within one file scope."""
    identities = {}
    references = {key: [] for key in selected}
    for node in ast.walk(syntax):
        if isinstance(node, ast.Name) and node.id in references:
            references[node.id].append(node)
    assignments = {
        node.targets[0].id: node for node in syntax.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
    }
    ordered = sorted((assignments[key].lineno if key in assignments else 0, key) for key in selected)
    for _, key in ordered:
        nodes = references[key]
        if not any(isinstance(node.ctx, (ast.Store, ast.Del)) for node in nodes):
            continue
        unambiguous = identity_stores[key] == 1 if key in identity_fields else len(nodes) == 1
        if key in result or key not in assignments or not unambiguous:
            result[key] = UNKNOWN
            continue
        try:
            expression = IdentityExpressions(identities).visit(deepcopy(assignments[key].value))
            value = checked_literal(expression)
            if key in identity_fields:
                if not isinstance(value, str):
                    raise ValueError("Invalid account identity")
                identities[key] = value
            result[key] = value
        except (ValueError, TypeError, SyntaxError):
            result[key] = UNKNOWN


def declarations(paths):
    """Resolve literal declarations and simple account references without executing inventory."""
    result = {}
    identity_fields = {"username", "homedir"}
    selected = REPORT_FIELDS
    trees = []
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Inventory must be a regular file")
        trees.append(ast.parse(path.read_text(encoding="utf-8")))
    identity_stores = _identity_store_counts(trees, identity_fields)
    for syntax in trees:
        _scan_inventory_file(syntax, selected, identity_fields, identity_stores, result)
    return result


def query(*args):
    """Run only read-only argument-vector queries, with no input or printed output."""
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=15,
                          stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"}).stdout
