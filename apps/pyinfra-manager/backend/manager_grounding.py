"""Static, value-free evidence for descriptions of project configuration."""
import ast
import copy
from pathlib import Path
import re

from manager_support import configuration_reference, literal_kind, sensitive_setting

MAX_EVIDENCE = 5
MAX_SNIPPET = 320


def optional_example_comments(path, tree):
    """Recognize optional single-line dictionary entries in example comments only.

    They provide documentation, never defaults, editable rows or configuration.
    """
    if tree is None or path.is_symlink():
        return {}
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeError):
        return {}
    result = {}

    def visit(prefix, node):
        if not isinstance(node, ast.Dict):
            return
        occupied = set()
        for key, value in zip(node.keys, node.values):
            if key is None:
                continue
            occupied.update(range(key.lineno, value.end_lineno + 1))
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                visit(f"{prefix}.{key.value}", value)
        indentation = {key.col_offset for key in node.keys if key is not None}
        candidates = [number for number in range(node.lineno + 1, node.end_lineno)
                      if number not in occupied and lines[number - 1].lstrip().startswith("#")]
        if not indentation and candidates:
            indentation = {min(len(lines[n - 1]) - len(lines[n - 1].lstrip()) for n in candidates)}
        for number in candidates:
            line = lines[number - 1]
            if len(line) - len(line.lstrip()) not in indentation:
                continue
            # Extra indentation after the comment marker belongs to a disabled
            # nested block, not to this active dictionary.
            match = re.fullmatch(r"\s*# ?(['\"].*?:.*?)\s+#\s*(\S.*)", line)
            if not match:
                continue
            try:
                entry = ast.literal_eval("{" + match[1] + "}")
            except (SyntaxError, ValueError, TypeError):
                continue
            if len(entry) != 1:
                continue
            key, value = next(iter(entry.items()))
            if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_@-]+", key):
                continue
            name = f"{prefix}.{key}"
            kind = literal_kind(value)
            if kind is not None and not sensitive_setting(name):
                if name in result:
                    result[name] = None  # ambiguous documentation
                else:
                    result[name] = (kind, match[2].strip())

    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name):
                visit(target.id, statement.value)
    return {key: value for key, value in result.items() if value is not None}


class Redact(ast.NodeTransformer):
    """Preserve structural identifiers, never literal strings or values."""

    def visit_Constant(self, node):  # pylint: disable=invalid-name
        return ast.copy_location(ast.Name(id="REDACTED", ctx=ast.Load()), node)

    def visit_JoinedStr(self, node):  # pylint: disable=invalid-name
        return self.visit_Constant(node)

    def visit_Name(self, node):  # pylint: disable=invalid-name
        if sensitive_setting(node.id):
            node.id = "REDACTED"
        return node

    def visit_Attribute(self, node):  # pylint: disable=invalid-name
        if sensitive_setting(node.attr):
            node.attr = "REDACTED"
        return self.generic_visit(node)


def snippet(node):
    """Provide compact, sanitized source structure, not an executable program."""
    if isinstance(node, ast.If):
        parts = [f"if {snippet(node.test)}:"]
        for statement in node.body[:2]:
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr)):
                parts.append(snippet(statement))
        return " ".join(parts)[:MAX_SNIPPET]
    return " ".join(ast.unparse(Redact().visit(copy.deepcopy(node))).split())[:MAX_SNIPPET]


def references(node, aliases):
    """Collect exact paths from expressions and conservative simple bindings."""
    if any(isinstance(child, (ast.Lambda, ast.comprehension)) for child in ast.walk(node)):
        aliases = {}
    return {
        ".".join(path)
        for child in ast.walk(node)
        if not isinstance(child, ast.Name) or isinstance(child.ctx, ast.Load)
        if (path := configuration_reference(child, aliases))
    }


def changed_names(node):
    """Invalidate aliases when a statement may assign or mutate their bindings."""
    names = {child.id for child in ast.walk(node)
             if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del))}
    for child in ast.walk(node):
        if isinstance(child, (ast.Attribute, ast.Subscript)) and isinstance(child.ctx, (ast.Store, ast.Del)):
            base = child.value
            while isinstance(base, (ast.Attribute, ast.Subscript)):
                base = base.value
            if isinstance(base, ast.Name):
                names.add(base.id)
        elif isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
            if child.func.attr in {"update", "clear", "pop", "popitem", "setdefault", "remove", "append", "extend"}:
                if isinstance(child.func.value, ast.Name):
                    names.add(child.func.value.id)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(child.name)
        elif isinstance(child, (ast.Import, ast.ImportFrom)):
            names.update(alias.asname or alias.name.split(".")[0] for alias in child.names)
    return names


def scan_block(statements, aliases, wanted, evidence):
    """Track only straight-line assignments; isolate nested scopes and branches."""
    for statement in statements:
        if isinstance(statement, ast.If):
            for key in references(statement.test, aliases) & wanted:
                evidence[key].append(snippet(statement))
            scan_block(statement.body, dict(aliases), wanted, evidence)
            scan_block(statement.orelse, dict(aliases), wanted, evidence)
        elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scan_block(statement.body, {}, wanted, evidence)
        elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Return, ast.Assert)):
            for key in references(statement, aliases) & wanted:
                evidence[key].append(snippet(statement))
        else:
            # Unknown control flow: direct observations only, no alias inference.
            for key in references(statement, {}) & wanted:
                evidence[key].append(snippet(statement))
        binding = None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            if isinstance(statement.targets[0], ast.Name):
                binding = (statement.targets[0].id, configuration_reference(statement.value, aliases))
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            binding = (statement.target.id, configuration_reference(statement.value, aliases))
        for name in changed_names(statement):
            previous = aliases.pop(name, None)
            if previous is not None:
                # After a possible mapping mutation, do not claim its derived aliases
                # still represent the original configuration.
                aliases = {key: value for key, value in aliases.items()
                           if value[:len(previous)] != previous}
        if binding and binding[1] is not None and binding[0] != "host":
            aliases[binding[0]] = binding[1]


def setting_evidence(root, sources, wanted):
    """Read each reachable task once; do not evaluate or read inventory/vault data."""
    result = {key: [] for key in wanted}
    if not wanted:
        return result
    for relative in sorted(set(sources)):
        path = root / relative
        try:
            if path.suffix != ".py" or not path.is_relative_to(root) or path.is_symlink():
                continue
            if path.resolve() != path or not path.is_file():
                continue
            if path.stat().st_size > 1024 * 1024:
                continue
            if any(part in {"group_data", "host_data"} for part in Path(relative).parts):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            found = {key: [] for key in wanted}
            scan_block(tree.body, {}, wanted, found)
        except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError):
            continue
        for key, uses in found.items():
            # Guarded operations are more useful than isolated reads when
            # the evidence budget is exhausted.
            ordered = sorted(dict.fromkeys(uses), key=lambda use: not use.startswith("if "))
            for use in ordered:
                if len(result[key]) >= MAX_EVIDENCE:
                    break
                result[key].append({"task": path.stem, "use": use})
    return result


def setting_context(row, evidence):
    """Return only type and matched task usage, never actual values or defaults."""
    return {"path": row["path"], "kind": row["kind"], "uses": evidence}
