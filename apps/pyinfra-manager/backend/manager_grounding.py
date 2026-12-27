"""Static, value-free evidence for descriptions of project configuration."""
import ast
import copy
from pathlib import Path
import re

from manager_support import configuration_reference, literal_kind, sensitive_setting
from manager_knowledge import check_documentation_defaults, semantic_facts, task_docstring

MAX_EVIDENCE = 5
MAX_SNIPPET = 320


def _optional_comment_candidates(node, lines):
    """Find unoccupied comment lines aligned with a literal mapping."""
    occupied = set()
    for key, value in zip(node.keys, node.values):
        if key is not None:
            occupied.update(range(key.lineno, value.end_lineno + 1))
    candidates = [number for number in range(node.lineno + 1, node.end_lineno)
                  if number not in occupied and lines[number - 1].lstrip().startswith("#")]
    indentation = {key.col_offset for key in node.keys if key is not None}
    if not indentation and candidates:
        indentation = {min(len(lines[n - 1]) - len(lines[n - 1].lstrip()) for n in candidates)}
    return candidates, indentation


def _parse_optional_comment(line):
    """Parse one documented example entry and its explanatory comment."""
    match = re.fullmatch(r"\s*# ?(['\"].*?:.*?)\s+#\s*(\S.*)", line)
    if not match:
        return None
    try:
        entry = ast.literal_eval("{" + match[1] + "}")
    except (SyntaxError, ValueError, TypeError):
        return None
    if len(entry) != 1:
        return None
    key, value = next(iter(entry.items()))
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_@-]+", key):
        return None
    return key, value, match[2].strip()


def _record_optional_comment(prefix, entry, result):
    """Record only safe typed example documentation and mark duplicates ambiguous."""
    key, value, comment = entry
    name = f"{prefix}.{key}"
    kind = literal_kind(value)
    if kind is None or sensitive_setting(name):
        return
    result[name] = None if name in result else (kind, comment)


def _visit_optional_comments(prefix, node, lines, result):
    """Recursively collect aligned documented entries from literal mappings."""
    if not isinstance(node, ast.Dict):
        return
    for key, value in zip(node.keys, node.values):
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            _visit_optional_comments(f"{prefix}.{key.value}", value, lines, result)
    candidates, indentation = _optional_comment_candidates(node, lines)
    for number in candidates:
        line = lines[number - 1]
        if len(line) - len(line.lstrip()) not in indentation:
            continue
        entry = _parse_optional_comment(line)
        if entry is not None:
            _record_optional_comment(prefix, entry, result)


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
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name):
                _visit_optional_comments(target.id, statement.value, lines, result)
    return {key: value for key, value in result.items() if value is not None}


class Redact(ast.NodeTransformer):
    """Preserve structural identifiers, never literal strings or values."""

    def visit_Constant(self, node):  # pylint: disable=invalid-name
        return ast.copy_location(ast.Name(id="REDACTED", ctx=ast.Load()), node)

    def visit_JoinedStr(self, node):  # pylint: disable=invalid-name
        # Retain expressions interpolated into strings, never their literal text.
        expressions = [self.visit(part.value) for part in node.values
                       if isinstance(part, ast.FormattedValue)]
        return ast.copy_location(ast.Tuple(elts=expressions, ctx=ast.Load()), node)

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
    if isinstance(node, (ast.For, ast.AsyncFor)):
        parts = [f"for {snippet(node.target)} in {snippet(node.iter)}:"]
        for statement in node.body[:2]:
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr, ast.If)):
                parts.append(snippet(statement))
        return " ".join(parts)[:MAX_SNIPPET]
    return " ".join(ast.unparse(Redact().visit(copy.deepcopy(node))).split())[:MAX_SNIPPET]


def references(node, aliases):
    """Collect exact paths from expressions and conservative simple bindings."""
    if any(isinstance(child, (ast.Lambda, ast.comprehension)) for child in ast.walk(node)):
        aliases = {}
    paths = {
        path
        for child in ast.walk(node)
        if not isinstance(child, (ast.Name, ast.Attribute, ast.Subscript)) or isinstance(child.ctx, ast.Load)
        if (path := configuration_reference(child, aliases))
    }
    for child in ast.walk(node):
        if not isinstance(child, ast.Compare) or len(child.ops) != 1:
            continue
        if not isinstance(child.ops[0], (ast.In, ast.NotIn)):
            continue
        parent = configuration_reference(child.comparators[0], aliases)
        if parent is not None and isinstance(child.left, ast.Constant):
            key = child.left.value
            if isinstance(key, str) and re.fullmatch(r"[a-zA-Z0-9_@-]+", key) and not sensitive_setting(key):
                paths.add((*parent, key))
    # A mapping-entry alias used only as the base of a deeper literal read
    # does not prove that the entry itself is a scalar configuration field.
    return {path for path in paths if path[-1] != "*" or not any(
        len(other) > len(path) and other[:len(path)] == path for other in paths
    )}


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


def loop_aliases(statement, aliases):
    """Infer an arbitrary mapping entry only from explicit items()/values()."""
    local = dict(aliases)
    for name in changed_names(statement.target):
        local.pop(name, None)
    iterator = statement.iter
    if not isinstance(iterator, ast.Call) or not isinstance(iterator.func, ast.Attribute):
        return local
    if iterator.args or iterator.keywords:
        return local
    parent = configuration_reference(iterator.func.value, aliases)
    if parent is None:
        return local
    target = statement.target
    if iterator.func.attr == "items" and isinstance(target, (ast.Tuple, ast.List)):
        if len(target.elts) != 2 or not isinstance(target.elts[0], ast.Name):
            return local
        target = target.elts[1]
    elif iterator.func.attr != "values":
        return local
    if isinstance(target, ast.Name) and target.id != "host":
        local[target.id] = (*parent, "*")
    return local


def singleton_fallback(node, aliases):
    """Recognize a literal singleton list fallback, optionally guarded by membership."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != "get":
        return None
    if len(node.args) != 2 or node.keywords:
        return None
    fallback = node.args[1]
    if isinstance(fallback, ast.IfExp):
        if not isinstance(fallback.orelse, ast.List) or fallback.orelse.elts:
            return None
        fallback = fallback.body
    if isinstance(fallback, ast.List) and len(fallback.elts) == 1:
        return configuration_reference(fallback.elts[0], aliases)
    return None


def helper_aliases(function, call, aliases):
    """Bind only explicit arguments of an undecorated same-file function."""
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        return {}
    if any(keyword.arg is None for keyword in call.keywords):
        return {}
    arguments = function.args
    positional = arguments.posonlyargs + arguments.args
    bindings = [(param.arg, value) for param, value in zip(positional, call.args)]
    valid = {param.arg for param in arguments.args + arguments.kwonlyargs}
    bindings.extend((keyword.arg, keyword.value) for keyword in call.keywords if keyword.arg in valid)
    return {name: path for name, value in bindings if name != "host"
            if (path := configuration_reference(value, aliases)) is not None}


def match_path(pattern, concrete):
    """A wildcard matches exactly one dictionary-key component, not a subtree."""
    return len(pattern) == len(concrete) and all(
        part in {"*", key} for part, key in zip(pattern, concrete)
    )


class HelperIndex:
    """Resolve explicit project-local imports without importing any Python module."""

    def __init__(self, root):
        self.root = root
        self.trees = {}
        self.remaining = 64

    def resolve(self, module):
        """Read at most 64 distinct local modules; skip private data and symlinks."""
        if module in self.trees:
            return self.trees[module]
        if self.remaining <= 0 or not re.fullmatch(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", module):
            return None
        self.remaining -= 1
        self.trees[module] = None
        parts = module.split(".")
        if any(part in {"group_data", "host_data", "inventory", "secrets"} or sensitive_setting(part)
               for part in parts):
            return None
        base = self.root.joinpath(*parts)
        for path in (base.with_suffix(".py"), base / "__init__.py"):
            try:
                if path.resolve() != path or not path.is_relative_to(self.root) or not path.is_file():
                    continue
                if path.stat().st_size > 1024 * 1024:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, SyntaxError, RuntimeError, RecursionError):
                continue
            result = (path.relative_to(self.root).as_posix(), tree)
            self.trees[module] = result
            return result
        return None


def _wanted_index(wanted):
    """Index safe requested setting paths by root and path depth."""
    result = {}
    for key in wanted:
        if not sensitive_setting(key):
            parts = tuple(key.split("."))
            result.setdefault((parts[0], len(parts)), []).append((key, parts))
    return result


def _index_scanner_definitions(tree):
    """Index unique local functions and explicit imports, excluding rebound names."""
    imports, functions = {}, {}
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module:
            for alias in statement.names:
                if alias.name != "*":
                    name = alias.asname or alias.name
                    imports[name] = (statement.module, alias.name) if name not in imports else None
        if isinstance(statement, ast.FunctionDef) and not statement.decorator_list:
            functions[statement.name] = statement if statement.name not in functions else None
    _remove_rebound_definitions(tree, functions, imports)
    return imports, functions


def _remove_rebound_definitions(tree, functions, imports):
    """Conservatively remove helpers/imports rebound in any module or function scope."""
    for statement in tree.body:
        if isinstance(statement, ast.FunctionDef):
            names = {node.arg for node in ast.walk(statement.args) if isinstance(node, ast.arg)}
            for child in statement.body:
                names.update(changed_names(child))
        elif isinstance(statement, ast.ImportFrom) and statement.level == 0:
            names = set()
            for alias in statement.names:
                functions.pop(alias.asname or alias.name, None)
        else:
            names = changed_names(statement)
        for name in names:
            functions.pop(name, None)
            imports.pop(name, None)
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            imports.pop(statement.name, None)


class EvidenceScanner:
    """Bounded static traversal; never imports or executes project source."""

    def __init__(self, tree, wanted, source="", helpers=None):
        """Index safe local references, helpers and imports for bounded AST traversal."""
        self.origin = (source, task_docstring(tree))
        self.helpers = helpers
        self.imports, self.functions = _index_scanner_definitions(tree)
        self.wanted = _wanted_index(wanted)
        self.evidence = {key: [] for key in wanted}
        self.calls_left = 256
    def record(self, expression, statement, aliases):
        """Associate exact or single-entry-pattern reads with sanitized operations."""
        for pattern in sorted(references(expression, aliases)):
            matches = [key for key, parts in self.wanted.get((pattern[0], len(pattern)), ())
                       if match_path(pattern, parts)]
            if matches:
                use = (".".join(pattern), snippet(statement), semantic_facts(statement, aliases, pattern),
                       *self.origin, statement.lineno)
                for key in matches:
                    self.evidence[key].append(use)

    def follow_calls(self, expression, aliases, stack):
        """Follow literal local helper calls with bounded, call-site-specific aliases."""
        if len(stack) >= 4 or self.calls_left <= 0:
            return
        if any(isinstance(node, (ast.Lambda, ast.comprehension)) for node in ast.walk(expression)):
            return
        for call in ast.walk(expression):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                continue
            name = call.func.id
            if name in stack or name in aliases:
                continue
            function = self.functions.get(name)
            if function is not None:
                bindings = helper_aliases(function, call, aliases)
                if bindings:
                    self.calls_left -= 1
                    self.scan_function(function, bindings, (*stack, name))
            elif name in self.imports and self.helpers is not None:
                self.follow_import(name, call, aliases, stack)
            if self.calls_left <= 0:
                break

    def _imported_function(self, name, stack):
        """Resolve one explicit imported helper and its isolated source scanner."""
        imported = self.imports[name]
        if imported is None:
            return None
        module, function_name = imported
        resolved = self.helpers.resolve(module)
        if resolved is None:
            return None
        source, tree = resolved
        if source == self.origin[0] or source in stack:
            return None
        child = EvidenceScanner(tree, self.evidence, source, self.helpers)
        function = child.functions.get(function_name)
        return (child, function) if function is not None else None


    def follow_import(self, name, call, aliases, stack):
        """Follow one explicit imported function using its own lexical module."""
        resolved = self._imported_function(name, stack)
        if resolved is None:
            return
        child, function = resolved
        bindings = helper_aliases(function, call, aliases)
        if not bindings:
            return
        self.calls_left -= 1
        child.calls_left = self.calls_left
        child.scan_function(function, bindings, (*stack, self.origin[0]))
        self.calls_left = child.calls_left
        for key, uses in child.evidence.items():
            self.evidence[key].extend(uses)
    def scan_function(self, function, aliases, stack):
        """Supplement the module purpose with the actual called function's docstring."""
        previous = self.origin
        detail = task_docstring(function)
        if detail:
            self.origin = (previous[0], " ".join(filter(None, (previous[1], detail)))[:440])
        try:
            self.scan(function.body, aliases, stack)
        finally:
            self.origin = previous

    def _scan_if(self, statement, aliases, stack, singleton_lists):
        """Scan both branches with isolated alias state."""
        self.record(statement.test, statement, aliases)
        self.follow_calls(statement.test, aliases, stack)
        self.scan(statement.body, dict(aliases), stack, singleton_lists)
        self.scan(statement.orelse, dict(aliases), stack, singleton_lists)


    def _scan_loop(self, statement, aliases, stack, singleton_lists):
        """Scan loop iterators, body aliases and conservative singleton fallback."""
        self.record(statement.iter, statement, aliases)
        self.follow_calls(statement.iter, aliases, stack)
        targets = changed_names(statement.target)
        local_lists = {name: path for name, path in singleton_lists.items() if name not in targets}
        local = loop_aliases(statement, aliases)
        self.scan(statement.body, local, stack, local_lists)
        if isinstance(statement.iter, ast.Name) and isinstance(statement.target, ast.Name):
            fallback = singleton_lists.get(statement.iter.id)
            if fallback is not None and self.calls_left > 0 and statement.target.id != "host":
                self.calls_left -= 1
                alternative = dict(local)
                alternative[statement.target.id] = fallback
                self.scan(statement.body, alternative, stack, local_lists)
        self.scan(statement.orelse, {}, stack)


    def _update_bindings(self, statement, aliases, singleton_lists):
        """Track simple assignments and invalidate aliases after reassignment."""
        binding = None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            if isinstance(statement.targets[0], ast.Name):
                binding = (statement.targets[0].id, configuration_reference(statement.value, aliases))
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            binding = (statement.target.id, configuration_reference(statement.value, aliases))
        fallback = singleton_fallback(statement.value, aliases) if binding else None
        for name in changed_names(statement):
            singleton_lists.pop(name, None)
            previous = aliases.pop(name, None)
            if previous is not None:
                aliases = {key: value for key, value in aliases.items()
                           if value[:len(previous)] != previous}
                singleton_lists = {key: value for key, value in singleton_lists.items()
                                   if value[:len(previous)] != previous}
        if binding and binding[1] is not None and binding[0] != "host":
            aliases[binding[0]] = binding[1]
            if fallback is not None:
                singleton_lists[binding[0]] = fallback
        return aliases, singleton_lists


    def scan(self, statements, aliases, stack=(), singleton_lists=None):
        """Track straight-line bindings, explicit loops and isolated branches."""
        singleton_lists = dict(singleton_lists or {})
        for statement in statements:
            if isinstance(statement, ast.If):
                self._scan_if(statement, aliases, stack, singleton_lists)
            elif isinstance(statement, (ast.For, ast.AsyncFor)):
                self._scan_loop(statement, aliases, stack, singleton_lists)
            elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.scan_function(statement, {}, stack)
            elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Return, ast.Assert)):
                self.record(statement, statement, aliases)
                self.follow_calls(statement, aliases, stack)
            else:
                self.record(statement, statement, {})
            aliases, singleton_lists = self._update_bindings(statement, aliases, singleton_lists)



def _scan_task_evidence(root, relative, wanted, helpers):
    """Scan one validated repository task and return its evidence or no result."""
    path = root / relative
    try:
        if path.suffix != ".py" or not path.is_relative_to(root) or path.is_symlink():
            return None
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 1024 * 1024:
            return None
        if any(part in {"group_data", "host_data"} for part in Path(relative).parts):
            return None
        tree = ast.parse(path.read_text(encoding="utf-8"))
        scanner = EvidenceScanner(tree, wanted, relative, helpers)
        scanner.scan(tree.body, {})
        return path, scanner.evidence
    except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError):
        return None


def _append_task_evidence(result, relative, path, found):
    """Append bounded, ordered evidence records with safe source references."""
    for key, uses in found.items():
        ordered = sorted(dict.fromkeys(uses), key=lambda item: not item[1].startswith("if "))
        for reference, use, facts, source, purpose, line in ordered:
            if len(result[key]) >= MAX_EVIDENCE:
                break
            item = {"task": path.stem, "task_source": relative, "source": source, "line": line,
                    "reference": reference, "use": use}
            if facts:
                item["facts"] = list(facts)
            if purpose:
                item["task_purpose"] = purpose
            result[key].append(item)


def setting_evidence(root, sources, wanted):
    """Read each reachable task once; do not evaluate or read inventory/vault data."""
    result = {key: [] for key in wanted}
    if wanted:
        helpers = HelperIndex(root)
        for relative in sorted(set(sources)):
            task = _scan_task_evidence(root, relative, wanted, helpers)
            if task is not None:
                path, found = task
                _append_task_evidence(result, relative, path, found)
    return result


def setting_context(row, evidence, documentation=None):
    """Return type, task evidence and relevant project documentation, never inventory values."""
    context = {"path": row["path"], "kind": row["kind"], "uses": evidence}
    if documentation is not None:
        passages, conflicts = check_documentation_defaults(documentation.relevant(row["path"], evidence), evidence)
        if passages:
            context["documentation"] = passages
        if conflicts:
            context["documentation_conflicts"] = conflicts
    return context
