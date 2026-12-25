"""Shared static deployment entrypoint discovery."""

import ast


def _is_include(call: ast.Call) -> bool:
    return (
        isinstance(call.func, ast.Attribute) and call.func.attr == "include"
        or isinstance(call.func, ast.Name) and call.func.id == "include_selected"
    )


def _literal_includes(tree: ast.AST) -> set[str]:
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_include(node) or not node.args:
            continue
        value = node.args[0]
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            found.add(value.value)
    return found


def _unconditional_includes(tree: ast.Module) -> set[str]:
    """Find literal task includes that are direct top-level statements."""
    found = set()
    for node in tree.body:
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        if not _is_include(call):
            continue
        if call.args and isinstance(call.args[0], ast.Constant):
            value = call.args[0].value
            if isinstance(value, str):
                found.add(value)
    return found


def _workstation_task_paths(tree: ast.AST) -> set[str]:
    """Read the dynamic workstation task map directly from deploy.py."""
    paths = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.For) or not isinstance(node.iter, ast.Tuple):
            continue
        for pair in node.iter.elts:
            if not isinstance(pair, ast.Tuple) or len(pair.elts) != 2:
                continue
            feature, task = pair.elts
            if isinstance(feature, ast.Constant) and isinstance(task, ast.Constant):
                if isinstance(feature.value, str) and isinstance(task.value, str):
                    paths.add(f"tasks/workstation/{task.value}")
    return paths


def selectable_tasks(root):
    """Discover deployment entrypoints without executing configuration or tasks."""
    tree = ast.parse((root / "deploy.py").read_text(encoding="utf-8"))
    paths = _literal_includes(tree) | _workstation_task_paths(tree)
    for dispatcher in (
        "tasks/docker_container.py",
        "tasks/workstation/cosmic/deploy.py",
        "tasks/server/firewall.py",
        "tasks/server/vpn.py",
    ):
        paths.update(_literal_includes(ast.parse((root / dispatcher).read_text(encoding="utf-8"))))
    return {path for path in paths if path.startswith("tasks/") and path.endswith(".py")}
