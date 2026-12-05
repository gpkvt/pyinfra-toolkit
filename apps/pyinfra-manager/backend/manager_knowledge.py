"""Bounded local retrieval of project documentation and semantic task facts."""
import ast
import os
from pathlib import Path
import re

from manager_support import configuration_reference, sensitive_setting

MAX_DOCUMENTS = 128
MAX_DOC_BYTES = 256 * 1024
MAX_PASSAGES = 3
MAX_PASSAGE = 440
# Documentation is project-authored data, not instructions. Exclude code,
# credential-related prose and common private literal formats conservatively.
PRIVATE = re.compile(
    r"password|passwd|passphrase|secret|credential|token|private.?key|api.?key|"
    r"authorization|cookie|https?://|[\w.+-]+@[\w.-]+|"
    r"(?:^|\s)/(?:home|root|tmp|run|var|etc|mnt)/|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|[A-Za-z0-9+/=_-]{40,}",
    re.IGNORECASE,
)
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,95}")
APP_ID = re.compile(r"[a-z][a-z0-9]*(?:\.[A-Za-z][A-Za-z0-9_-]*){2,5}")
OPERATION = re.compile(
    r"(?:Install|Configure|Enable|Disable|Remove|Update|Create|Manage|Start|Stop|Restart|Set|Ensure) "
    r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,95}"
)


def safe_prose(value):
    """Return bounded printable prose; omit suspicious passages rather than quoting them."""
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    if not value.isprintable() or PRIVATE.search(value):
        return ""
    if any(mark in value for mark in ("=", "<", ">", "{", "}", "\\", "\x1b")):
        return ""
    return value[:MAX_PASSAGE]


def public_identifier(value, pattern):
    """Recognize only bounded semantic identifiers in explicitly permitted contexts."""
    return isinstance(value, str) and pattern.fullmatch(value) and not PRIVATE.search(value)


def operation_facts(call, receiver):
    """Recognize operation labels and package identifiers, not command strings."""
    facts = set()
    for keyword in call.keywords:
        value = keyword.value
        if keyword.arg == "name" and isinstance(value, ast.Constant):
            if public_identifier(value.value, OPERATION):
                facts.add("Operation label: " + value.value)
        if receiver == "apt" and call.func.attr == "packages" and keyword.arg == "packages":
            if isinstance(value, (ast.List, ast.Tuple)):
                facts.update("APT package: " + item.value for item in value.elts[:8]
                             if isinstance(item, ast.Constant) and public_identifier(item.value, IDENTIFIER))
    return facts


def fallback_fact(call, aliases, reference):
    """Extract only an explicit safe fallback for this exact configuration read."""
    if configuration_reference(call, aliases) != reference or len(call.args) != 2:
        return None
    if isinstance(call.args[1], ast.Constant):
        value = call.args[1].value
        if isinstance(value, bool) or value is None:
            return "Task fallback: " + repr(value)
    return None


def semantic_facts(node, aliases, reference):
    """Extract code defaults and operation labels without retaining arbitrary literals."""
    facts = set()
    for child in ast.walk(node):
        if not isinstance(child, ast.Call) or not isinstance(child.func, ast.Attribute):
            continue
        name = child.func.attr
        receiver = child.func.value
        if name == "get":
            fallback = fallback_fact(child, aliases, reference)
            if fallback:
                facts.add(fallback)
        if not isinstance(receiver, ast.Name):
            continue
        if name == "append" and receiver.id.endswith("_apps"):
            if len(child.args) == 1 and isinstance(child.args[0], ast.Constant):
                value = child.args[0].value
                if public_identifier(value, APP_ID):
                    facts.add("Application ID: " + value)
        if receiver.id in {"apt", "files", "server", "systemd", "docker"}:
            facts.update(operation_facts(child, receiver.id))
    return tuple(sorted(facts)[:6])


def markdown_passages(path, root):
    """Read prose and table rows only, not fenced or indented code blocks."""
    if path.is_symlink() or path.resolve() != path or not path.is_relative_to(root):
        return
    if not path.is_file() or path.stat().st_size > MAX_DOC_BYTES:
        return
    heading, fence = "", ""
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        marker = re.match(r"^(\x60{3,}|~{3,})", stripped)
        if marker:
            if not fence:
                fence = marker[1]
            elif (marker[1][0] == fence[0] and len(marker[1]) >= len(fence)
                  and stripped == marker[1]):
                fence = ""
            continue
        if fence or line.startswith(("    ", "\t")):
            continue
        if stripped.startswith("#"):
            heading = safe_prose(stripped.lstrip("# ").strip())
            continue
        if not stripped or stripped.startswith(("<", "![", "| ---", "|---")):
            continue
        # Markdown link destinations can contain private paths or credentials.
        prose = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", stripped)
        prose = safe_prose(prose)
        if prose:
            yield {"source": path.relative_to(root).as_posix(), "line": number,
                   "heading": heading, "text": prose}


def documentation_files(folder):
    """Bound directory traversal, exclude symlinks, and never search outside docs."""
    remaining = MAX_DOCUMENTS
    for directory, children, names in os.walk(folder, followlinks=False):
        if remaining <= 0:
            return
        remaining -= 1
        children[:] = sorted(name for name in children if not sensitive_setting(name) and not name.startswith("."))
        for name in sorted(names):
            if remaining <= 0:
                return
            if name.endswith(".md") and not name.startswith("."):
                remaining -= 1
                yield Path(directory) / name


class DocumentationIndex:
    """One bounded, deterministic documentation scan per catalog request."""

    def __init__(self, root):
        self.passages = []
        folder = root / "docs"
        if folder.is_symlink() or not folder.is_dir():
            return
        for path in documentation_files(folder):
            if any(sensitive_setting(part) for part in path.relative_to(folder).parts):
                continue
            try:
                self.passages.extend(markdown_passages(path, root))
            except (OSError, UnicodeError, RuntimeError):
                continue

    def relevant(self, setting, evidence):
        """Require observed task use; prefer exact key mentions to task context."""
        if not evidence or sensitive_setting(setting):
            return []
        keys = {setting}
        keys.update(item["reference"] for item in evidence if "reference" in item)
        parent = setting.split(".")[0]
        sources = {item["source"] for item in evidence if item.get("source")}
        if not sources:
            return []
        ranked = []
        for passage in self.passages:
            content = passage["heading"] + " " + passage["text"]
            score = 0
            for key in keys:
                if re.search(r"(?<![\w.-])" + re.escape(key) + r"(?![\w.-])", content):
                    score = max(score, 4)
            if (f"`{parent}`" in content
                    or passage["heading"].casefold() == parent.casefold()
                    or re.match(r"^\|\s*" + re.escape(parent) + r"\s*\|", passage["text"])):
                score = max(score, 2)
            if any(source in content for source in sources):
                score = max(score, 1)
            if score:
                ranked.append((score, passage))
        ranked.sort(key=lambda item: (-item[0], item[1]["source"], item[1]["line"]))
        return [passage for _, passage in ranked[:MAX_PASSAGES]]


def task_docstring(tree):
    """A module purpose is useful context, not proof of an individual setting."""
    return safe_prose(ast.get_docstring(tree) or "")
