"""Static project and secret-reference analysis for the manager."""

import ast
from dataclasses import dataclass
import json
import re
from pathlib import Path

from manager_literals import (
    DYNAMIC_MAPPINGS,
    has_source_comments,
    literal_kind,
    sensitive_setting,
    structured_kind,
)


def secret_reference(node, aliases):
    """Recognize literal secret access without evaluating tasks."""
    if isinstance(node, ast.Name):
        return () if node.id == "secrets" else aliases.get(node.id)
    if isinstance(node, ast.Subscript):
        parent = secret_reference(node.value, aliases)
        key = node.slice
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
        parent = secret_reference(node.func.value, aliases)
        key = node.args[0]
    else:
        return None
    if parent is not None and isinstance(key, ast.Constant) and isinstance(key.value, str):
        if re.fullmatch(r"[a-zA-Z0-9_@-]+", key.value):
            return (*parent, key.value)
    return None


def aliased_secret_references(tree):
    """Find simple straight-line secret aliases within lexical bodies."""
    observed = set()
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        aliases = {}
        for statement in scope.body:
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Return)):
                for node in ast.walk(statement):
                    ref = secret_reference(node, aliases)
                    if ref:
                        observed.add(".".join(ref))
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                target = statement.targets[0].id
                ref = secret_reference(statement.value, aliases)
                aliases.pop(target, None)
                if ref is not None:
                    aliases[target] = ref
            else:
                aliases.clear()
    return observed


def _secret_paths(value, prefix=()):
    """Yield schema leaf paths only; never serialize or expose the associated values."""
    if isinstance(value, dict):
        for key, child in value.items():
            if re.fullmatch(r"[a-zA-Z0-9_@-]+", key):
                yield from _secret_paths(child, (*prefix, key))
    elif prefix:
        yield ".".join(prefix)


def _example_secret_references(root, result):
    """Read the example schema for path names only; never include secret values."""
    example = root / "secrets.json.example"
    if not example.is_file() or example.is_symlink():
        return
    try:
        result["example"] = sorted(_secret_paths(json.loads(example.read_text(encoding="utf-8"))))
    except (ValueError, OSError, RecursionError):
        result["warnings"].append("Unable to read example schema")


def _task_secret_references(root, relative, result):
    """Scan one task AST for direct, inferred and aliased secret path references."""
    path = root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        return
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (ValueError, OSError, SyntaxError):
        result["warnings"].append("Unable to parse a task")
        return
    direct, inferred, _unresolved = observed_configuration(tree)
    relative_path = path.relative_to(root).as_posix()
    for ref in sorted(direct | inferred):
        result["settings"].setdefault(ref, []).append(relative_path)
    observed = {".".join(ref) for node in ast.walk(tree) if (ref := secret_reference(node, {}))}
    observed.update(aliased_secret_references(tree))
    for ref in sorted(observed):
        result["tasks"].setdefault(ref, []).append(relative_path)


def secret_references(root, sources=()):
    """Report example paths and literal task references, never values."""
    result = {"example": [], "tasks": {}, "settings": {}, "warnings": []}
    _example_secret_references(root, result)
    for relative in sorted(set(sources)):
        _task_secret_references(root, relative, result)
    return result


def configuration_reference(node, aliases=None):
    """Recognize literal host.data paths, optionally through a simple local alias."""
    aliases = aliases or {}
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id == "host" and node.attr == "data":
            return ()
        if node.attr in {"get", "items", "keys", "values", "copy", "update", "setdefault", "pop", "clear"}:
            return None
        parent = configuration_reference(node.value, aliases)
        key = node.attr
    elif isinstance(node, ast.Subscript):
        parent = configuration_reference(node.value, aliases)
        key = node.slice.value if isinstance(node.slice, ast.Constant) else None
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
        parent = configuration_reference(node.func.value, aliases)
        key = node.args[0].value if isinstance(node.args[0], ast.Constant) else None
    else:
        return None
    if (parent is not None and isinstance(key, str)
            and re.fullmatch(r"[a-zA-Z0-9_@-]+", key) and not sensitive_setting(key)):
        return (*parent, key)
    return None


def _direct_configuration_observations(tree):
    """Collect explicit configuration references and dynamic-key uncertainty."""
    direct, unresolved = set(), False
    for node in ast.walk(tree):
        path = configuration_reference(node)
        if path:
            direct.add(".".join(path))
        if isinstance(node, ast.Subscript):
            unresolved |= configuration_reference(node.value) is not None and not isinstance(node.slice, ast.Constant)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            unresolved |= (configuration_reference(node.func.value) is not None
                           and (not node.args or not isinstance(node.args[0], ast.Constant)))
    return direct, unresolved


def _module_alias_observations(tree):
    """Infer aliases only across straight-line module assignments."""
    inferred, aliases = set(), {}
    for statement in tree.body:
        if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr)):
            value = statement.value
            safe_expression = value is not None and not any(
                isinstance(node, (ast.Lambda, ast.comprehension)) for node in ast.walk(value))
            path = configuration_reference(value, aliases) if safe_expression else None
            if safe_expression:
                for node in ast.walk(value):
                    reference = configuration_reference(node, aliases)
                    if reference and configuration_reference(node) is None:
                        inferred.add(".".join(reference))
            previous = dict(aliases)
            aliases.clear()
            target = statement.targets[0] if isinstance(statement, ast.Assign) and len(statement.targets) == 1 else (
                statement.target if isinstance(statement, ast.AnnAssign) else None)
            if isinstance(target, ast.Name) and target.id != "host":
                if value is not None and not any(isinstance(node, ast.Call) for node in ast.walk(value)):
                    aliases.update(previous)
                    aliases.pop(target.id, None)
                if path is not None:
                    aliases[target.id] = path
        else:
            aliases.clear()
    return inferred


def observed_configuration(tree):
    """Separate direct observations from simple, conservative alias inference."""
    direct, unresolved = _direct_configuration_observations(tree)
    inferred = _module_alias_observations(tree)
    return direct, inferred - direct, unresolved

def literal_dependencies(root, relative, tree):
    """Resolve supported include calls inside the project; never inspect external files."""
    dependencies = set()
    unresolved = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "include"
                and isinstance(func.value, ast.Name) and func.value.id == "local"):
            continue
        argument = node.args[0] if node.args else next(
            (item.value for item in node.keywords if item.arg == "filename"), None)
        if not isinstance(argument, ast.Constant) or not isinstance(argument.value, str):
            unresolved = True
            continue
        name = argument.value
        source = Path(name)
        if not name or source.suffix != ".py" or source.is_absolute():
            unresolved = True
            continue
        directory = root / Path(relative).parent if name.startswith("./") else root
        try:
            candidate = (directory / source).resolve()
        except (OSError, RuntimeError):
            unresolved = True
            continue
        if not candidate.is_relative_to(root) or not candidate.is_file():
            unresolved = True
            continue
        dependencies.add(candidate.relative_to(root).as_posix())
    return dependencies, unresolved


def _dependency_source(root, relative, state):
    """Resolve and parse one safe repository-local Python source file."""
    if Path(relative).is_absolute() or Path(relative).suffix != ".py":
        return None
    try:
        source = (root / relative).resolve()
    except (OSError, RuntimeError):
        return None
    if not source.is_relative_to(root) or not source.is_file():
        return None
    relative = source.relative_to(root).as_posix()
    if relative in state["visited"]:
        return None
    state["visited"].add(relative)
    try:
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=relative)
    except (OSError, UnicodeError, SyntaxError):
        state["warnings"][relative] = ["Source could not be parsed"]
        return None
    return relative, tree


@dataclass(frozen=True)
class DependencyObservation:
    """One file's direct/inferred references and traversal status."""

    relative: str
    direct: set
    inferred: set
    children: set
    dynamic: bool
    unresolved: bool


def _record_dependency_observations(observation, state):
    """Merge references, includes and conservative static-analysis warnings."""
    relative = observation.relative
    state["includes"][relative] = sorted(observation.children)
    state["pending"].update(observation.children - state["visited"])
    for key in observation.direct:
        state["references"].setdefault(key, set()).add(relative)
    for key in observation.inferred:
        state["inferred"].setdefault(key, set()).add(relative)
    notes = []
    if observation.dynamic:
        notes.append("Computed configuration key")
    if observation.unresolved:
        notes.append("Dynamic, missing or external include")
    if notes:
        state["warnings"][relative] = notes


def _dependency_report(state):
    """Render stable, sorted references and the static-analysis limitation note."""
    return {
        "references": {key: sorted(paths) for key, paths in sorted(state["references"].items())},
        "inferred_references": {key: sorted(paths) for key, paths in sorted(state["inferred"].items())},
        "includes": state["includes"],
        "warnings": state["warnings"],
        "limitations": "Static syntax only; aliases are inferred, and runtime dependencies may be missed.",
    }


def project_dependencies(root, seeds):
    """Analyze the entrypoint and recursively reachable literal Python includes."""
    state = {"pending": set(seeds), "visited": set(), "references": {},
             "inferred": {}, "includes": {}, "warnings": {}}
    while state["pending"]:
        relative = min(state["pending"])
        state["pending"].remove(relative)
        source = _dependency_source(root, relative, state)
        if source is None:
            continue
        relative, tree = source
        direct, inferred, dynamic = observed_configuration(tree)
        children, unresolved = literal_dependencies(root, relative, tree)
        _record_dependency_observations(DependencyObservation(relative, direct, inferred, children, dynamic, unresolved), state)
    return _dependency_report(state)


def assignment_targets(statement):
    """Find module-scope assignment targets without descending into new scopes."""
    if isinstance(statement, ast.Assign):
        yield from statement.targets
    elif isinstance(statement, (ast.AnnAssign, ast.AugAssign)):
        yield statement.target
    elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return
    else:
        for child in ast.iter_child_nodes(statement):
            if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                yield from assignment_targets(child)


def assignment_index(tree):
    """Index assignments, marking conditional and mutating targets as ambiguous."""
    result = {}
    for statement in tree.body:
        names = set()
        for target in assignment_targets(statement):
            while isinstance(target, (ast.Attribute, ast.Subscript)):
                target = target.value
            if isinstance(target, ast.Name):
                names.add(target.id)
            else:
                names.update(node.id for node in ast.walk(target)
                             if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store))
        for name in sorted(names):
            result.setdefault(name, []).append(statement)
    return result


def single_assignment_value(statements):
    """Require one ordinary or annotated assignment to a single name."""
    if len(statements) != 1:
        raise ValueError("Ambiguous setting assignment")
    statement = statements[0]
    if (isinstance(statement, ast.Assign) and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)):
        return statement.value
    if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name) and statement.value is not None:
        return statement.value
    raise ValueError("Unsupported setting assignment")


def _literal_mapping_children(path, node):
    """Return unique safe child paths for a literal mapping or no children."""
    if not isinstance(node, ast.Dict) or path in DYNAMIC_MAPPINGS or not all(
        isinstance(key, ast.Constant) and isinstance(key.value, str)
        and re.fullmatch(r"[a-zA-Z0-9_@-]+", key.value) for key in node.keys
    ):
        return None
    keys = [key.value for key in node.keys]
    if len(keys) != len(set(keys)):
        return None
    return [(f"{path}.{key}", child) for key, child in zip(keys, node.values)]


def _literal_description(node, lines):
    """Extract only the same-line trailing source comment for a literal value."""
    description = lines[node.end_lineno - 1].encode("utf-8")[node.end_col_offset:].decode("utf-8").strip()
    return description.lstrip("# ").strip() if description.startswith("#") else ""


def _literal_setting_entry(scope, path, value, kind, description):
    """Build a bounded setting descriptor from one safe literal."""
    entry = {
        "id": f"{scope}:{path}", "scope": scope, "path": path,
        "label": path.replace("_", " "), "group": scope + " / " + path.split(".")[0],
        "kind": kind, "default": value, "choices": [], "description": description,
    }
    if kind == "integer":
        entry["signed"] = True
    return entry


@dataclass
class LiteralSettingContext:
    """Shared source and output state for recursive literal setting discovery."""

    source: str
    scope: str
    lines: list
    result: dict


def _visit_literal_setting(context, path, node):
    """Recursively discover one safe literal setting and its unique mapping leaves."""
    source, scope, lines, result = context.source, context.scope, context.lines, context.result
    if sensitive_setting(path):
        return
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError):
        value = None
    kind = structured_kind(path, node, value)
    if isinstance(node, ast.Dict) and kind is None:
        children = _literal_mapping_children(path, node)
        if children:
            for child_path, child in children:
                _visit_literal_setting(context, child_path, child)
        return
    kind = kind or literal_kind(value)
    if kind is None or (isinstance(node, ast.List) and has_source_comments(ast.get_source_segment(source, node))):
        return
    result[path] = _literal_setting_entry(
        scope, path, value, kind, _literal_description(node, lines))


def discover_literal_settings(source, scope, tree=None):
    """Walk unique literal assignments and dictionaries, preserving source paths."""
    tree = ast.parse(source) if tree is None else tree
    context = LiteralSettingContext(source, scope, source.split("\n"), {})
    for name, statements in assignment_index(tree).items():
        try:
            node = single_assignment_value(statements)
        except ValueError:
            continue
        _visit_literal_setting(context, name, node)
    return context.result


def settings_source(path, scope):
    """Read one file without evaluation, returning a safe diagnostic on failure."""
    message = ""
    try:
        if path.is_symlink():
            message = "Refusing a symlinked configuration file"
        elif not path.is_file():
            message = "Configuration is not a regular file" if path.exists() else ""
        else:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=scope)
            return tree, discover_literal_settings(source, scope, tree), ""
    except SyntaxError as error:
        message = f"Invalid Python syntax at line {error.lineno}; use the external editor"
    except UnicodeError:
        message = "Configuration is not valid UTF-8; use the external editor"
    except (OSError, ValueError, RecursionError):
        message = "Unable to read or analyze configuration; use the external editor"
    return None, {}, message


def setting_warning(scope, role, message):
    """Expose a file-level error without revealing source text or creating an edit."""
    path = f"[{role} unavailable]"
    return {
        "id": f"{scope}:{path}", "scope": scope, "path": path,
        "label": f"{role.title()} unavailable", "group": scope,
        "kind": "readonly", "default": None, "choices": [], "value": None,
        "present": True, "editable": False, "description": message,
    }
