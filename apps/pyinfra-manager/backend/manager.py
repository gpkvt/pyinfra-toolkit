"""Local, non-networked control plane for the Pyinfra Manager desktop app.

The backend never evaluates host configuration. It parses Python syntax only,
keeps real configuration out of Git, and defaults every deployment to dry-run.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from zoneinfo import available_timezones

from manager_edit import (
    ManagerError, setting_node, setting_value, requested_setting_value, same_setting_value, replace_mapping, insert_at, replace_node,
)
from manager_ai import ai_worker
from manager_description import populate_descriptions, quality_report
from manager_grounding import optional_example_comments, setting_context, setting_evidence
from manager_knowledge import DocumentationIndex
from manager_support import (
    assignment_index, exact_host_limits, failure_advice, initialize_data_file, literal_dependencies, local_description,
    ai_setup_status, ai_setup_test, download_model, save_ai_preferences,
    model_status, project_advice, project_dependencies, readonly_settings, safe_data_directory,
    secret_references, single_assignment_value, settings_source, setting_warning,
    has_source_comments,
)

ROOT = Path(os.environ["PYINFRA_MANAGER_PROJECT"]).resolve() if "PYINFRA_MANAGER_PROJECT" in os.environ else Path.cwd().resolve()


def require_local_inventory():
    """Do not create local inventory or vault copies for a remote-only checkout."""
    marker = ROOT / ".pyinfra-remote-inventory"
    if marker.exists() or marker.is_symlink():
        raise ManagerError("Remote-only Proton Drive inventory: use scripts/config-backup.py run from the command line")


def config_files():
    """Discover existing data files and examples without following symlinks."""
    require_local_inventory()
    result = {}
    roots = {ROOT}
    try:
        inventory = project_entrypoints(("inventory",))["inventory"]
    except ManagerError:
        if os.environ.get("PYINFRA_MANAGER_INVENTORY"):
            raise
    else:
        roots.add((ROOT / inventory).parent)
    folders = {root / name for root in roots for name in ("group_data", "host_data")}
    for folder in sorted(folders):
        if not safe_data_directory(ROOT, folder) or not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.is_symlink() or not path.is_file():
                continue
            if path.name.endswith(".py.example"):
                target = path.with_suffix("")
            elif path.suffix == ".py":
                target = path
            else:
                continue
            relative = target.relative_to(ROOT).as_posix()
            result[relative] = (relative + ".example", relative)
    return result


def _safe_config_path(key: str) -> Path:
    entries = config_files()
    if key not in entries:
        raise ManagerError(f"Unknown configuration file: {key}")
    _, relative = entries[key]
    group_dir = ROOT / Path(relative).parent
    if not safe_data_directory(ROOT, group_dir):
        raise ManagerError("Refusing a symlinked or external data directory")
    path = ROOT / relative
    if path.is_symlink():
        raise ManagerError(f"Refusing to follow symlink: {relative}")
    if not path.resolve().is_relative_to(ROOT):
        raise ManagerError("Configuration path escaped the project")
    return path


def ensure_config_files(only=None) -> dict[str, str]:
    """Create missing data files from examples, optionally for one selected file."""
    result = {}
    entries = config_files()
    if only is not None and only not in entries:
        raise ManagerError("Unknown configuration file")
    for key, (example, _) in entries.items():
        if only is not None and only != key:
            continue
        target = _safe_config_path(key)
        if not target.exists():
            source = ROOT / example
            if source.is_symlink() or not source.is_file():
                raise ManagerError(f"Missing example configuration: {example}")
            target.parent.mkdir(parents=True, exist_ok=True)
            initialize_data_file(source, target)
        result[key] = str(target)
    return result


def backup_directory():
    """Create or tighten owned Manager directories without following symlinks."""
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not state_home.is_absolute():
        raise ManagerError("XDG_STATE_HOME must be absolute")
    manager_dir = state_home / "pyinfra-manager"
    backup_dir = manager_dir / "backups"
    for folder in (manager_dir, backup_dir):
        if folder.is_symlink():
            raise ManagerError(f"Refusing symlinked Manager backup directory: {folder}")
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as error:
            raise ManagerError(f"Cannot open Manager backup directory: {folder}: {error.strerror}") from error
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid():
                raise ManagerError(f"Manager backup directory is not owned by the current user: {folder}")
            # Older versions used the process umask. Tighten only these
            # dedicated directories, never follow links or touch old backups.
            if stat.S_IMODE(info.st_mode) != 0o700:
                os.fchmod(fd, 0o700)
            if folder.is_symlink() or not os.path.samestat(info, folder.stat()):
                raise ManagerError(f"Manager backup directory changed during preparation: {folder}")
        except OSError as error:
            raise ManagerError(f"Cannot secure Manager backup directory: {folder}: {error.strerror}") from error
        finally:
            os.close(fd)
    return backup_dir


def backup_config(key: str) -> str:
    """Copy configuration into a uniquely created private file, never copy its mode."""
    path = _safe_config_path(key)
    if not path.is_file():
        raise ManagerError("Initialize local configuration before editing it")
    backup_dir = backup_directory()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ManagerError("Refusing nonregular configuration file")
        fd, temporary = tempfile.mkstemp(prefix=f"{path.name}.{time.time_ns()}.", suffix=".bak", dir=backup_dir)
        complete = False
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                shutil.copyfileobj(source, stream)
                stream.flush()
                os.fsync(stream.fileno())
            complete = True
        finally:
            if not complete:
                Path(temporary).unlink(missing_ok=True)
    return temporary


def read_config(key: str) -> str:
    path = _safe_config_path(key)
    if not path.is_file():
        raise ManagerError(
            f"{path.name} does not exist. Initialize local configuration first."
        )
    return path.read_text(encoding="utf-8")


def validate_config(source: str, filename: str = "<configuration>") -> None:
    """Validate Python syntax without importing or executing the file."""
    try:
        ast.parse(source, filename=filename)
    except SyntaxError as exc:
        raise ManagerError(
            f"Python syntax error at line {exc.lineno}, column {exc.offset}: {exc.msg}"
        ) from exc


def save_config(key: str, source: str) -> bool:
    """Validate and atomically save an allowlisted local config with a backup."""
    validate_config(source, key)
    path = _safe_config_path(key)
    if not path.is_file():
        raise ManagerError("Initialize local configuration before editing it")
    old = path.read_text(encoding="utf-8")
    if old == source:
        return False

    backup_config(key)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(source)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return True


def settings_snapshot():
    """Collect per-file settings, parsed sources and diagnostics once."""
    specs, trees, warnings = [], {}, []
    for scope, (example, _) in config_files().items():
        try:
            path = _safe_config_path(scope)
        except ManagerError:
            warnings.append((scope, "configuration", "Configuration path is unsafe or unavailable"))
            continue
        tree, current, error = settings_source(path, scope)
        example_tree, defaults, example_error = settings_source(ROOT / example, example)
        optional = optional_example_comments(ROOT / example, example_tree)
        if error:
            warnings.append((scope, "configuration", error))
            continue
        if example_error:
            warnings.append((scope, "example", example_error))
        trees[scope] = tree
        for name, spec in current.items():
            if name in defaults and defaults[name]["kind"] == spec["kind"]:
                spec["default"] = defaults[name]["default"]
                spec["description"] = spec["description"] or defaults[name]["description"]
            if not spec["description"] and name in optional and optional[name][0] == spec["kind"]:
                spec["description"] = optional[name][1]
        # Never substitute example values for a failed read of an existing file.
        specs.extend((current if tree is not None else defaults).values())
    return specs, trees, warnings


def settings_schema():
    """Return only safely inferred settings; invalid files cannot be edited."""
    return settings_snapshot()[0]


def supported_locales(path=Path("/usr/share/i18n/SUPPORTED")):
    """Read generatable UTF-8 locales, rather than only installed locales."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ["C.UTF-8"]
    return sorted({"C.UTF-8"} | {
        fields[0] for line in lines if len(fields := line.split()) == 2
        and fields[1] == "UTF-8"
        and re.fullmatch(r"[a-zA-Z0-9_@.-]+", fields[0])
        and fields[0].upper().endswith("UTF-8")
    })


def system_choices(spec, catalogs, value):
    """Use system catalogs only when a conventional name also has a plausible value."""
    if spec["kind"] != "text":
        return None
    name = spec["path"]
    if name not in ("timezone", "locale"):
        return None
    if name not in catalogs:
        catalogs[name] = (sorted(available_timezones() | {"UTC"}) if name == "timezone"
                          else supported_locales())
    choices = catalogs[name]
    # A different project can use these names for its own application settings.
    # Recognize the local catalogs and conventional remote-only names, rather
    # than imposing system semantics on every string with a matching name.
    pattern = (r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)+"
               if name == "timezone" else
               r"(?:C|POSIX|[A-Za-z]{2,3}_[A-Za-z0-9]{2,}(?:\.[A-Za-z0-9_-]+)?|[A-Za-z][A-Za-z0-9_-]*\.[A-Za-z0-9_-]+)(?:@[A-Za-z0-9_-]+)?")
    if any(isinstance(candidate, str) and (candidate in choices or re.fullmatch(pattern, candidate))
           for candidate in (value, spec["default"])):
        return choices
    return None


def setting_catalog():
    """Expose typed settings and clearly distinguish absent or computed values."""
    specs, trees, warnings = settings_snapshot()
    result = []
    catalogs = {}
    for spec in specs:
        tree = trees[spec["scope"]]
        row = dict(spec, value=spec["default"], present=False, editable=tree is not None)
        if tree is not None:
            try:
                node = setting_node(tree, spec["path"])
                if node is not None:
                    row["present"] = True
                    row["value"] = setting_value(spec, ast.literal_eval(node))
            except (ManagerError, ValueError, TypeError):
                row.update(editable=False, value=None, present=True)
        choices = system_choices(spec, catalogs, row["value"])
        if choices is not None:
            row.update(kind="choice", choices=list(choices))
            if row["value"] is not None and row["value"] not in choices:
                row["choices"].append(row["value"])
                row["description"] += " Current value is not in the local catalog; it may be retained."
        result.append(row)
    for scope, tree in trees.items():
        if tree is not None:
            editable_paths = {row["path"] for row in result if row["scope"] == scope}
            result.extend(readonly_settings(tree, scope, editable_paths))
    result.extend(setting_warning(*warning) for warning in warnings)
    return result


def _replace_existing_setting(source, spec, node, value):
    """Update an existing literal while preserving surrounding source."""
    try:
        old = setting_value(spec, ast.literal_eval(node))
    except (ValueError, TypeError) as error:
        raise ManagerError("Computed setting; use the external editor") from error
    if same_setting_value(spec, old, value):
        return source
    if isinstance(node, ast.Dict) and spec["kind"] in {"mapping", "json"}:
        return replace_mapping(source, spec, old, value)
    if isinstance(node, ast.List) and has_source_comments(ast.get_source_segment(source, node)):
        raise ManagerError("Commented list; use the external editor to preserve comments")
    return replace_node(source, node, repr(value))


def _insert_missing_setting(source, tree, path, value, default, spec):
    """Insert a missing nested setting, preserving existing mapping text."""
    if same_setting_value(spec, value, default):
        return source
    parts = path.split(".")
    pending = value
    while len(parts) > 1:
        key = parts.pop()
        parent = setting_node(tree, ".".join(parts))
        if parent is not None:
            if not isinstance(parent, ast.Dict):
                raise ManagerError("Computed mapping; use the external editor")
            if parent.keys:
                first = parent.keys[0]
                return insert_at(source, first.lineno, first.col_offset, f"{key!r}: {pending!r}, ")
            return insert_at(source, parent.end_lineno, parent.end_col_offset - 1, f"{key!r}: {pending!r}")
        pending = {key: pending}
    return source.rstrip("\n") + f"\n{parts[0]} = {pending!r}\n"


def replace_setting(source, spec, value):
    """Replace or insert one literal, preserving untouched source bytes."""
    tree = ast.parse(source)
    node = setting_node(tree, spec["path"])
    if node is not None:
        return _replace_existing_setting(source, spec, node, value)
    return _insert_missing_setting(source, tree, spec["path"], value, spec["default"], spec)


def _prepare_setting_edit(change, batch):
    """Validate one requested edit and stage its source change in a batch."""
    if not isinstance(change, dict) or set(change) != {"id", "value", "expected", "present"}:
        raise ManagerError("Invalid setting edit")
    ident = change["id"]
    schema, seen = batch["schema"], batch["seen"]
    if not isinstance(ident, str) or ident not in schema or ident in seen:
        raise ManagerError("Unknown, duplicate or externally changed setting")
    seen.add(ident)
    spec = schema[ident]
    scope = spec["scope"]
    sources, originals = batch["sources"], batch["originals"]
    if scope not in sources:
        sources[scope] = originals[scope] = read_config(scope)
    node = setting_node(ast.parse(originals[scope]), spec["path"])
    actual = spec["default"] if node is None else setting_value(spec, ast.literal_eval(node))
    if not same_setting_value(spec, actual, change["expected"]) or (node is not None) != change["present"]:
        raise ManagerError("Configuration changed externally; reload settings")
    value = requested_setting_value(spec, change["value"])
    choices = system_choices(spec, batch["catalogs"], actual)
    if choices is not None and value != actual and value not in choices:
        raise ManagerError(f"Choose a supported {spec['label']} from the local catalog")
    sources[scope] = replace_setting(sources[scope], spec, value)


def _validate_setting_batch(batch):
    """Validate staged files and detect external edits before any write."""
    for scope, source in batch["sources"].items():
        validate_config(source, scope)
        if read_config(scope) != batch["originals"][scope]:
            raise ManagerError("Configuration changed externally; reload settings")


def _write_setting_batch(batch):
    """Persist validated staged files and report whether any changed."""
    changed = False
    for scope, source in batch["sources"].items():
        changed = save_config(scope, source) or changed
    return changed


def save_settings(changes):
    """Validate the entire requested batch before writing each changed file."""
    if not isinstance(changes, list):
        raise ManagerError("Expected a list of setting edits")
    batch = {
        "schema": {spec["id"]: spec for spec in settings_schema()},
        "sources": {},
        "originals": {},
        "seen": set(),
        "catalogs": {},
    }
    for change in changes:
        _prepare_setting_edit(change, batch)
    _validate_setting_batch(batch)
    return _write_setting_batch(batch)
def save_settings(changes):
    """Validate the entire requested batch before writing each changed file."""
    if not isinstance(changes, list):
        raise ManagerError("Expected a list of setting edits")
    schema = {spec["id"]: spec for spec in settings_schema()}
    sources = {}
    originals = {}
    seen = set()
    catalogs = {}
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"id", "value", "expected", "present"}:
            raise ManagerError("Invalid setting edit")
        ident = change["id"]
        if not isinstance(ident, str) or ident not in schema or ident in seen:
            raise ManagerError("Unknown, duplicate or externally changed setting")
        seen.add(ident)
        spec = schema[ident]
        scope = spec["scope"]
        if scope not in sources:
            sources[scope] = originals[scope] = read_config(scope)
        node = setting_node(ast.parse(originals[scope]), spec["path"])
        actual = spec["default"] if node is None else setting_value(spec, ast.literal_eval(node))
        if not same_setting_value(spec, actual, change["expected"]) or (node is not None) != change["present"]:
            raise ManagerError("Configuration changed externally; reload settings")
        value = requested_setting_value(spec, change["value"])
        choices = system_choices(spec, catalogs, actual)
        if choices is not None and value != actual and value not in choices:
            raise ManagerError(f"Choose a supported {spec['label']} from the local catalog")
        sources[scope] = replace_setting(sources[scope], spec, value)
    for scope, source in sources.items():
        validate_config(source, scope)
        if read_config(scope) != originals[scope]:
            raise ManagerError("Configuration changed externally; reload settings")
    changed = False
    for scope, source in sources.items():
        changed = save_config(scope, source) or changed
    return changed


def vault_status() -> dict[str, bool]:
    """Report file presence only, never decrypt credentials."""
    require_local_inventory()
    encrypted = ROOT / "secrets.json.gpg"
    plaintext = ROOT / "secrets.json"
    if encrypted.is_symlink() or plaintext.is_symlink():
        raise ManagerError("Refusing symlinked vault files")
    return {"encrypted": encrypted.is_file(), "plaintext": plaintext.exists()}


def edit_vault(create: bool = False) -> dict[str, bool]:
    """Launch the bundled interactive vault backend in a dedicated terminal."""
    status = vault_status()
    if status["plaintext"]:
        raise ManagerError("Plaintext secrets exist; resolve them before editing the vault")
    if status["encrypted"] == create:
        raise ManagerError("Vault already exists" if create else "Encrypted vault does not exist")
    terminal = shutil.which("cosmic-term")
    if terminal is None:
        raise ManagerError("COSMIC Terminal is required for interactive vault editing")
    source = os.environ.get("PYINFRA_MANAGER_VAULT_SOURCE")
    if source is None:
        source = Path(__file__).with_name("vault.py").read_text(encoding="utf-8")
    # Do not capture terminal output or pass decrypted values through the manager.
    # The terminal is intentionally detached; the manager must not wait for it.
    subprocess.Popen(  # pylint: disable=consider-using-with
        [terminal, "-e", sys.executable, "-I", "-c", source, str(ROOT), "create" if create else "edit"],
        cwd=ROOT, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"launched": True}


def project_entrypoints(roles=("inventory", "deployment")):
    """Find conventional or uniquely named Python entrypoints without importing them."""
    result = {}
    for role, names in (("inventory", ("inventory.py", "hosts.py")),
                        ("deployment", ("deploy.py", "deployment.py", "site.py"))):
        if role not in roles:
            continue
        override = os.environ.get(f"PYINFRA_MANAGER_{role.upper()}")
        if override:
            path = ROOT / override
            if path.suffix != ".py" or not path.is_file() or not path.resolve().is_relative_to(ROOT):
                raise ManagerError(f"Invalid {role} entrypoint: choose a Python file inside the project")
            result[role] = path.resolve().relative_to(ROOT).as_posix()
            continue
        candidates = [name for name in names if (ROOT / name).is_file()
                      and (ROOT / name).resolve().is_relative_to(ROOT)]
        if names[0] in candidates:
            result[role] = names[0]
        elif len(candidates) == 1:
            result[role] = candidates[0]
        else:
            raise ManagerError(f"Missing or ambiguous {role} entrypoint")
    return result


def selection_paths(deployment, tree):
    """Read an explicit project-owned task selection contract, never import helpers."""
    declarations = assignment_index(tree)
    if "PYINFRA_MANAGER_TASKS" not in declarations:
        return set()
    try:
        paths = ast.literal_eval(single_assignment_value(declarations["PYINFRA_MANAGER_TASKS"]))
    except (ValueError, TypeError) as error:
        raise ManagerError("Invalid project task selection declaration") from error
    if not isinstance(paths, (tuple, list)):
        raise ManagerError("Invalid project task selection declaration")
    result = set()
    for name in paths:
        if not isinstance(name, str) or not name or "," in name or not name.isprintable():
            raise ManagerError("Invalid project task selection path")
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or path.suffix != ".py" or path == Path(deployment):
            raise ManagerError("Invalid project task selection path")
        target = ROOT / path
        if not target.is_file() or target.resolve() != target.absolute():
            raise ManagerError("Missing or redirected project task selection path")
        result.add(path.as_posix())
    return result


def selection_environment(tree):
    """Support the generic selection variable and the documented legacy contract."""
    declarations = assignment_index(tree)
    if "PYINFRA_MANAGER_TASK_ENV" not in declarations:
        return "PYINFRA_TOOLKIT_TASKS"
    try:
        name = ast.literal_eval(single_assignment_value(declarations["PYINFRA_MANAGER_TASK_ENV"]))
    except (ValueError, TypeError) as error:
        raise ManagerError("Invalid project task selection environment") from error
    if name not in ("PYINFRA_MANAGER_SELECTED_TASKS", "PYINFRA_TOOLKIT_TASKS"):
        raise ManagerError("Unsupported project task selection environment")
    return name


def _task_description(path):
    """Read a concise task docstring without importing or executing the task."""
    try:
        source = path.read_text(encoding="utf-8")
        return (ast.get_docstring(ast.parse(source)) or "").split("\n\n", 1)[0].replace("\n", " ")
    except (OSError, UnicodeError, SyntaxError):
        return "Source could not be parsed"


def _task_metadata(relative, default_includes, selectable):
    """Build one task catalog row from a validated repository-relative path."""
    path = ROOT / relative
    group = Path(relative).parent.as_posix()
    return {
        "path": relative,
        "name": path.stem.replace("_", " ").title(),
        "group": "Deployment" if group == "." else group,
        "included_by_default": relative in default_includes,
        "entrypoint": True,
        "selectable": relative in selectable,
        "description": _task_description(path),
    }


def discover_tasks() -> list[dict[str, object]]:
    """Discover task and implementation modules from the repository tree."""
    deployment = project_entrypoints(("deployment",))["deployment"]
    tree = ast.parse((ROOT / deployment).read_text(encoding="utf-8"), filename=deployment)
    top_level = ast.Module(body=[node for node in tree.body if isinstance(node, ast.Expr)], type_ignores=[])
    default_includes, _ = literal_dependencies(ROOT, deployment, top_level)
    graph = project_dependencies(ROOT, {deployment})["includes"]
    selectable = selection_paths(deployment, tree)
    if selectable:
        selection_environment(tree)
    task_paths = ({child for children in graph.values() for child in children} | selectable) - {deployment}
    for node in top_level.body:
        if isinstance(node.value, ast.Call) and node.value.args:
            call = node.value
            if isinstance(call.func, ast.Name) and call.func.id == "include_selected":
                argument = call.args[0]
                if isinstance(argument, ast.Constant) and argument.value in selectable:
                    default_includes.add(argument.value)
    return [
        _task_metadata(relative, default_includes, selectable)
        for relative in sorted(task_paths)
        if relative.endswith(".py") and not Path(relative).is_absolute()
        and ".." not in Path(relative).parts
        and (ROOT / relative).is_file()
        and (ROOT / relative).resolve().is_relative_to(ROOT)
    ]


def _comprehension_names(generator):
    """Return host and option variable names for a safe two-item target."""
    target = generator.target
    if generator.is_async or not isinstance(target, ast.Tuple) or len(target.elts) != 2:
        return None
    if not all(isinstance(item, ast.Name) for item in target.elts):
        return None
    names = [item.id for item in target.elts]
    return names if len(set(names)) == 2 else None


def _items_mapping_name(iterator):
    """Recognize a simple named mapping.items() source."""
    if not isinstance(iterator, ast.Call) or iterator.args or iterator.keywords:
        return None
    function = iterator.func
    if not isinstance(function, ast.Attribute) or function.attr != "items":
        return None
    value = function.value
    return value.id if isinstance(value, ast.Name) else None


def _valid_host_filter(generator, names, declarations):
    """Accept only the supported literal disabled-host exclusion filter."""
    if not generator.ifs:
        return True
    if len(generator.ifs) != 1:
        return False
    condition = generator.ifs[0]
    if not isinstance(condition, ast.Compare) or not isinstance(condition.left, ast.Name):
        return False
    if condition.left.id != names[0] or len(condition.ops) != 1 or len(condition.comparators) != 1:
        return False
    exclusion = condition.comparators[0]
    return (isinstance(condition.ops[0], ast.NotIn) and isinstance(exclusion, ast.Name)
            and exclusion.id == "disabled_hosts" and "disabled_hosts" in declarations)


def comprehension_hosts(node, declarations):
    """Recognize a dictionary items comprehension without evaluating Python."""
    if not isinstance(node, ast.ListComp) or len(node.generators) != 1:
        return None
    generator = node.generators[0]
    names = _comprehension_names(generator)
    mapping_name = _items_mapping_name(generator.iter)
    if not names or not mapping_name or not _valid_host_filter(generator, names, declarations):
        return None
    if not isinstance(node.elt, ast.Tuple) or len(node.elt.elts) != 2:
        return None
    if [item.id for item in node.elt.elts if isinstance(item, ast.Name)] != names:
        return None
    mapping = declarations.get(mapping_name)
    if not isinstance(mapping, ast.Dict) or not all(
            isinstance(key, ast.Constant) and isinstance(key.value, str) for key in mapping.keys):
        return None
    return list(dict.fromkeys(key.value for key in mapping.keys))


def _inventory_group_members(name, node, warnings, declarations):
    """Parse one literal inventory group and report unsupported declarations."""
    if isinstance(node, ast.ListComp):
        members = comprehension_hosts(node, declarations)
        if members is not None:
            return members
    if not isinstance(node, (ast.List, ast.Tuple)):
        if isinstance(node, (ast.Call, ast.ListComp, ast.BinOp, ast.Name)):
            warnings.append(f"Unsupported inventory group or assignment: {name}")
        return None
    members = []
    for item in node.elts:
        if isinstance(item, ast.Tuple) and len(item.elts) == 2:
            item = item.elts[0]
        if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
            warnings.append(f"Unsupported inventory group: {name}")
            return None
        members.append(item.value)
    return list(dict.fromkeys(members))


def _inventory_groups(declarations, warnings):
    """Collect statically understood inventory groups and their hosts."""
    groups = {}
    for name, node in declarations.items():
        if name.startswith("_") or name == "disabled_hosts":
            continue
        members = _inventory_group_members(name, node, warnings, declarations)
        if members is not None:
            groups[name] = members
    return groups


def _enabled_inventory_groups(groups, declarations, warnings):
    """Remove literal disabled hosts, or fail closed for dynamic declarations."""
    if "disabled_hosts" not in declarations:
        return groups
    try:
        disabled = ast.literal_eval(declarations["disabled_hosts"])
    except (ValueError, TypeError):
        disabled = None
    if not isinstance(disabled, (set, list, tuple)) or not all(isinstance(item, str) for item in disabled):
        warnings.append("Cannot verify disabled hosts; deployment selection unavailable.")
        return None
    return {name: [host for host in members if host not in disabled] for name, members in groups.items()}


def inventory_targets() -> dict[str, object]:
    """Discover enabled hosts and supported inventory groups without executing Python."""
    inventory = project_entrypoints(("inventory",))["inventory"]
    tree = ast.parse((ROOT / inventory).read_text(encoding="utf-8"))
    declarations, warnings = {}, []
    for name, statements in assignment_index(tree).items():
        try:
            declarations[name] = single_assignment_value(statements)
        except ValueError:
            warnings.append(f"Ambiguous inventory declaration: {name}")
            if name == "disabled_hosts":
                return {"hosts": [], "groups": {}, "warnings": warnings}
    groups = _inventory_groups(declarations, warnings)
    groups = _enabled_inventory_groups(groups, declarations, warnings)
    if groups is None:
        return {"hosts": [], "groups": {}, "warnings": warnings}
    enabled = list(dict.fromkeys(host for members in groups.values() for host in members))
    if not enabled:
        warnings.append("No statically discoverable hosts; dynamic inventory requires the pyinfra CLI.")
    return {"hosts": enabled, "groups": groups, "warnings": warnings}

def comprehension_hosts(node, declarations):
    """Recognize a dictionary items comprehension without evaluating Python."""
    if not isinstance(node, ast.ListComp) or len(node.generators) != 1:
        return None
    generator = node.generators[0]
    target, iterator = generator.target, generator.iter
    if generator.is_async or not isinstance(target, ast.Tuple) or len(target.elts) != 2:
        return None
    if not all(isinstance(item, ast.Name) for item in target.elts):
        return None
    if not isinstance(iterator, ast.Call) or iterator.args or iterator.keywords:
        return None
    if not isinstance(iterator.func, ast.Attribute) or iterator.func.attr != "items":
        return None
    if not isinstance(iterator.func.value, ast.Name):
        return None
    names = [item.id for item in target.elts]
    if len(set(names)) != 2 or not isinstance(node.elt, ast.Tuple):
        return None
    if [item.id for item in node.elt.elts if isinstance(item, ast.Name)] != names or len(node.elt.elts) != 2:
        return None
    mapping = declarations.get(iterator.func.value.id)
    if not isinstance(mapping, ast.Dict) or not all(
            isinstance(key, ast.Constant) and isinstance(key.value, str) for key in mapping.keys):
        return None
    if generator.ifs:
        if len(generator.ifs) != 1:
            return None
        condition = generator.ifs[0]
        if not isinstance(condition, ast.Compare) or not isinstance(condition.left, ast.Name):
            return None
        if condition.left.id != names[0] or len(condition.ops) != 1 or len(condition.comparators) != 1:
            return None
        if not isinstance(condition.ops[0], ast.NotIn):
            return None
        exclusion = condition.comparators[0]
        if not isinstance(exclusion, ast.Name) or exclusion.id != "disabled_hosts":
            return None
        if "disabled_hosts" not in declarations:
            return None
    return list(dict.fromkeys(key.value for key in mapping.keys))


def inventory_targets() -> dict[str, object]:
    """Discover enabled hosts and supported inventory groups without executing Python."""
    tree = ast.parse((ROOT / project_entrypoints(("inventory",))["inventory"]).read_text(encoding="utf-8"))
    declarations = {}
    warnings = []
    for name, statements in assignment_index(tree).items():
        try:
            declarations[name] = single_assignment_value(statements)
        except ValueError:
            warnings.append(f"Ambiguous inventory declaration: {name}")
            if name == "disabled_hosts":
                return {"hosts": [], "groups": {}, "warnings": warnings}
    groups = {}
    for name, node in declarations.items():
        if name.startswith("_") or name == "disabled_hosts":
            continue
        if isinstance(node, ast.ListComp):
            members = comprehension_hosts(node, declarations)
            if members is not None:
                groups[name] = members
                continue
        if not isinstance(node, (ast.List, ast.Tuple)):
            if isinstance(node, (ast.Call, ast.ListComp, ast.BinOp, ast.Name)):
                warnings.append(f"Unsupported inventory group or assignment: {name}")
            continue
        members = []
        for item in node.elts:
            if isinstance(item, ast.Tuple) and len(item.elts) == 2:
                item = item.elts[0]
            if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
                warnings.append(f"Unsupported inventory group: {name}")
                break
            members.append(item.value)
        else:
            groups[name] = list(dict.fromkeys(members))
    if "disabled_hosts" in declarations:
        try:
            disabled = ast.literal_eval(declarations["disabled_hosts"])
        except (ValueError, TypeError):
            disabled = None
        if not isinstance(disabled, (set, list, tuple)) or not all(isinstance(item, str) for item in disabled):
            warnings.append("Cannot verify disabled hosts; deployment selection unavailable.")
            return {"hosts": [], "groups": {}, "warnings": warnings}
        groups = {name: [host for host in members if host not in disabled] for name, members in groups.items()}
    enabled = list(dict.fromkeys(host for members in groups.values() for host in members))
    if not enabled:
        warnings.append("No statically discoverable hosts; dynamic inventory requires the pyinfra CLI.")
    return {"hosts": enabled, "groups": groups, "warnings": warnings}


def configured_hosts() -> list[str]:
    """Retain the existing host-only backend API."""
    return inventory_targets()["hosts"]


def deployment_analysis(stdout, stderr, returncode, dry_run):
    """Classify deployment output without retaining arbitrary log lines."""
    signals = {
        "connection": r"connection refused|connection timed out|could not connect",
        "authentication": r"permission denied|authentication failed|sudo:.*password",
        "network": r"temporary failure in name resolution|could not resolve|network is unreachable",
        "package_lock": r"could not get lock|unable to acquire.*lock",
        "timeout": r"timed out|timeout expired",
    }
    combined = stdout + "\n" + stderr
    matches = [name for name, pattern in signals.items()
               if re.search(pattern, combined, re.IGNORECASE)]
    changes = []
    for line in combined.splitlines():
        # Parse only numeric counters from the operation summary.
        match = re.fullmatch(r"\s*(?:\S+\s+)?(?:would change|changed)\s*[:=]\s*(\d+)\s*", line, re.IGNORECASE)
        if match:
            changes.append(int(match.group(1)))
    return {
        "mode": "preview" if dry_run else "apply",
        "successful": returncode == 0,
        "failure_signals": matches,
        "reported_change_counts": changes,
        "limitations": "Pattern-based advisory analysis; absence of signals does not establish safety.",
    }


def run_deployment(host: str | list[str], apply: bool = False, tasks: list[str] | None = None) -> dict[str, object]:
    """Run one deployment for explicitly selected enabled inventory targets."""
    hosts = [host] if isinstance(host, str) else list(host)
    enabled = configured_hosts()
    if not hosts:
        raise ManagerError("Select at least one enabled inventory host")
    for name in hosts:
        if name not in enabled or any(char in name for char in ",*?[]"):
            raise ManagerError(f"Unknown inventory host or disabled/unsupported target: {name}")
    runner = ["uv", "run", "pyinfra"] if (ROOT / "pyproject.toml").is_file() and shutil.which("uv") else ["pyinfra"]
    entrypoints = project_entrypoints()
    command = runner + [entrypoints["inventory"], entrypoints["deployment"], "--diff"]
    try:
        command.extend(exact_host_limits(ROOT, entrypoints["inventory"], hosts))
    except ValueError as error:
        raise ManagerError(str(error)) from error
    if not apply:
        command.append("--dry")
    env = os.environ.copy()
    env.pop("PYINFRA_TOOLKIT_TASKS", None)
    env.pop("PYINFRA_MANAGER_SELECTED_TASKS", None)
    if tasks is not None:
        deployment = entrypoints["deployment"]
        tree = ast.parse((ROOT / deployment).read_text(encoding="utf-8"), filename=deployment)
        allowed = selection_paths(deployment, tree)
        if not tasks or any(not isinstance(task, str) or task not in allowed for task in tasks):
            raise ManagerError("Unsupported partial deployment task; choose supported tasks")
        env[selection_environment(tree)] = ",".join(dict.fromkeys(tasks))
    if apply:
        command.append("-y")
    completed = subprocess.run(
        command,
        env=env,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    return {
        "command": command,
        "dry_run": not apply,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "analysis": deployment_analysis(completed.stdout, completed.stderr, completed.returncode, not apply),
    }


def overview() -> dict[str, object]:
    """Read only checkout metadata; never import inventory or decrypt a vault."""
    return {
        "hosts": configured_hosts(),
        "tasks": len(discover_tasks()),
        "config_files": sum(_safe_config_path(key).is_file() for key in config_files()),
        "vault": vault_status(),
    }



def describe_task(relative):
    """Analyze only a task discovered by the static catalog."""
    if relative not in {task["path"] for task in discover_tasks()}:
        raise ManagerError("Unknown task")
    path = ROOT / relative
    if not path.resolve().is_relative_to(ROOT) or not path.is_file():
        raise ManagerError("Invalid task path")
    return local_description(path.read_text(encoding="utf-8"))


def project_analysis():
    """Analyze the entrypoint, explicit task declarations and literal dependencies."""
    entrypoint = project_entrypoints(("deployment",))["deployment"]
    try:
        tree = ast.parse((ROOT / entrypoint).read_text(encoding="utf-8"), filename=entrypoint)
    except (OSError, UnicodeError, SyntaxError):
        # The graph analyzer reports parse failures as diagnostics.
        analysis = project_dependencies(ROOT, {entrypoint})
        analysis["declared_tasks"] = {}
        return analysis
    warning = ""
    try:
        declared = selection_paths(entrypoint, tree)
        if declared:
            selection_environment(tree)
    except ManagerError as error:
        declared = set()
        warning = str(error)
    analysis = project_dependencies(ROOT, {entrypoint, *declared})
    analysis["declared_tasks"] = {entrypoint: sorted(declared)} if declared else {}
    if warning:
        analysis["warnings"].setdefault(entrypoint, []).append(warning)
    return analysis


def description_catalog(kind, cache_only=True, report_status=False, target=None):
    """Generate eligible missing descriptions or explicitly regenerate one setting."""
    if kind == "tasks":
        rows = discover_tasks()
    elif kind == "settings":
        rows = setting_catalog()
    else:
        raise ManagerError("Unknown description catalog")
    if target is not None and (kind != "settings" or not any(
            row.get("id") == target and (not row["description"] or row.get("readonly_reason")) for row in rows)):
        raise ManagerError("Unknown or documented setting; only AI suggestions can be regenerated")
    evidence = {}
    if kind == "settings" and (wanted := {row["path"] for row in rows if not row["description"] or row.get("readonly_reason")}):
        try:
            evidence = setting_evidence(ROOT, project_analysis()["includes"], wanted)
        except ManagerError:
            pass  # Standalone data without a discoverable deployment stays editable.
    documentation = DocumentationIndex(ROOT) if any(evidence.values()) else None
    contexts = {index: setting_context(row, evidence[row["path"]], documentation)
                for index, row in enumerate(rows)
                if evidence.get(row["path"]) and (not row["description"] or row.get("readonly_reason"))}
    return populate_descriptions(rows, kind, ROOT, contexts, local_description, cache_only, report_status,
                                 target, group_enabled=not cache_only and model_status()["status"] == "ready")


def _build_parser():
    """Create the manager CLI parser and all supported command arguments."""
    parser = argparse.ArgumentParser(description="Pyinfra Manager local backend")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("catalog")
    enrich = sub.add_parser("description-catalog")
    enrich.add_argument("kind", choices=("tasks", "settings"))
    enrich.add_argument("--generate", action="store_true")
    generate = sub.add_parser("generate-description")
    generate.add_argument("kind", choices=("tasks", "settings"))
    generate.add_argument("--setting")
    sub.add_parser("description-quality")
    describe = sub.add_parser("describe-task")
    describe.add_argument("path")
    for action in ("overview", "project-analysis", "model-status", "ai-setup-status",
                   "ai-setup-download", "hosts", "targets", "vault-status",
                   "vault-capabilities", "vault-edit", "vault-create", "settings-catalog",
                   "config-files", "validate-all-config"):
        sub.add_parser(action)
    for action in ("ai-setup-test", "ai-setup-save"):
        setup = sub.add_parser(action)
        setup.add_argument("model")
    advice = sub.add_parser("project-advice")
    advice.add_argument("--refresh", action="store_true")
    explain = sub.add_parser("explain-deployment")
    explain.add_argument("analysis")
    explain.add_argument("--refresh", action="store_true")
    batch = sub.add_parser("save-settings")
    batch.add_argument("changes")
    initialize = sub.add_parser("init-config")
    initialize.add_argument("--key")
    backup = sub.add_parser("backup-config")
    backup.add_argument("key")
    read = sub.add_parser("read-config")
    read.add_argument("key")
    validate = sub.add_parser("validate-config")
    validate.add_argument("key")
    validate.add_argument("file", type=Path)
    run = sub.add_parser("run")
    run.add_argument("host", nargs="+", help="Enabled inventory host(s)")
    run.add_argument("--task", action="append", dest="tasks")
    run.add_argument("--apply", action="store_true", help="Apply changes; default is dry-run")
    return parser


def _validate_all_config():
    """Validate every existing manager config file without modifying it."""
    for key in config_files():
        path = _safe_config_path(key)
        if path.is_file():
            validate_config(read_config(key), key)
    return {"valid": True}


def _vault_capabilities():
    """Return vault edit support and the current secret-reference discovery."""
    analysis = project_analysis()
    supported = bool(shutil.which("cosmic-term") and shutil.which("gpg"))
    return dict(vault_status(), supported=supported,
                discovery=secret_references(ROOT, analysis["includes"]))


def _dispatch_action(args):
    """Run the selected CLI action and return its structured result."""
    handlers = {
        "catalog": lambda: description_catalog("tasks"),
        "description-catalog": lambda: description_catalog(args.kind, cache_only=not args.generate),
        "generate-description": lambda: description_catalog(
            args.kind, cache_only=False, report_status=True, target=args.setting),
        "description-quality": lambda: quality_report(description_catalog("settings")),
        "describe-task": lambda: describe_task(args.path),
        "project-analysis": project_analysis,
        "model-status": model_status,
        "ai-setup-status": ai_setup_status,
        "ai-setup-download": download_model,
        "ai-setup-test": lambda: ai_setup_test(args.model),
        "ai-setup-save": lambda: save_ai_preferences(args.model),
        "project-advice": lambda: project_advice(ROOT, project_analysis(), refresh=args.refresh),
        "explain-deployment": lambda: failure_advice(json.loads(args.analysis), refresh=args.refresh),
        "overview": overview,
        "config-files": config_files,
        "validate-all-config": _validate_all_config,
        "settings-catalog": lambda: description_catalog("settings"),
        "save-settings": lambda: {"changed": save_settings(json.loads(args.changes))},
        "vault-status": vault_status,
        "vault-capabilities": _vault_capabilities,
        "vault-edit": lambda: edit_vault(),
        "vault-create": lambda: edit_vault(create=True),
        "targets": inventory_targets,
        "hosts": configured_hosts,
        "init-config": lambda: ensure_config_files(args.key),
        "read-config": lambda: read_config(args.key),
        "backup-config": lambda: {"backup": backup_config(args.key)},
        "validate-config": lambda: _validate_config_file(args.key, args.file),
    }
    handler = handlers.get(args.action)
    return handler() if handler else run_deployment(args.host, args.apply, args.tasks)


def _validate_config_file(key, path):
    """Validate a supplied config file and return the CLI success payload."""
    validate_config(path.read_text(encoding="utf-8"), key)
    return {"valid": True}


def _print_result(result):
    """Print action results consistently and return the CLI exit status."""
    print(result if isinstance(result, str) else json.dumps(result, indent=2))
    return 0 if not isinstance(result, dict) or result.get("returncode", 0) == 0 else 1


def main(argv=None) -> int:
    """Parse manager CLI arguments, dispatch the action, and report errors."""
    args = _build_parser().parse_args(argv)
    try:
        return _print_result(_dispatch_action(args))
    except (ManagerError, OSError, ValueError, SyntaxError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


def worker_request(request):
    """Execute only explicit AI actions, with a fresh project context per request."""
    global ROOT  # pylint: disable=global-statement
    args = request["args"]
    if not isinstance(args, list) or not args or args[0] not in (
        "ai-setup-test", "ai-setup-save", "generate-description", "project-advice",
        "explain-deployment", "describe-task",
    ):
        raise ValueError("Unsupported AI worker action")
    ROOT = Path(request["root"]).resolve(strict=True)
    os.chdir(ROOT)
    os.environ["PYINFRA_MANAGER_INVENTORY"], os.environ["PYINFRA_MANAGER_DEPLOYMENT"] = request["entries"]
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        status = main(args)
    if status:
        return {"error": json.loads(errors.getvalue())["error"]}
    return {"value": json.loads(output.getvalue())}

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--ai-worker":
        ai_worker(int(sys.argv[2]), worker_request)
    else:
        raise SystemExit(main())
