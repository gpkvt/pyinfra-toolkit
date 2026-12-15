"""Render reviewed Zsh aliases, functions and literal environment settings."""

import re
import shlex

MARKER = "# Managed by pyinfra-toolkit: shell preferences"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SENSITIVE = re.compile(r"password|passwd|passphrase|secret|token|credential|api[_-]?key|private[_-]?key", re.I)
VOLATILE = {"PWD", "OLDPWD", "SHLVL", "SSH_AUTH_SOCK", "SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY",
            "XDG_RUNTIME_DIR", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "HOME", "USER", "LOGNAME",
            "PATH", "SHELL", "TERM", "RANDOM", "SECONDS", "PPID", "UID", "EUID", "GID", "EGID", "ZDOTDIR",
            "LD_PRELOAD", "LD_LIBRARY_PATH", "BASH_ENV", "ENV"}


def safe_value(value):
    """Reject controls and common inline credentials without echoing values."""
    return isinstance(value, str) and bool(value.strip()) and all(
        char.isprintable() or char in "\n\t" for char in value
    ) and not re.search(r"(?i)(?:password|passwd|passphrase|secret|token|credential|api[_-]?key)\s*=|"
                        r"--(?:password|passwd|passphrase|token|secret|api[-_]?key)(?:\s|=)|"
                        r"[a-z][a-z0-9+.-]*://[^/\s@]+:[^/\s@]+@|-----BEGIN [^-]*PRIVATE KEY-----|"
                        r"\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}", value)


def render(settings):
    """Validate all definitions, then produce a deterministic startup fragment."""
    if not isinstance(settings, dict) or set(settings) - {"aliases", "functions", "environment"}:
        raise ValueError("Invalid shell preferences")
    lines = [MARKER]
    for family in ("environment", "aliases", "functions"):
        entries = settings.get(family, {})
        if not isinstance(entries, dict):
            raise ValueError("Shell preference family must be a mapping")
        for name, value in sorted(entries.items()):
            if not isinstance(name, str) or not NAME.fullmatch(name) or SENSITIVE.search(name):
                raise ValueError("Unsupported shell preference name")
            if not safe_value(value):
                raise ValueError("Invalid or potentially sensitive shell preference value")
            if family != "functions" and "\n" in value:
                raise ValueError("Shell alias and environment values must be single-line")
            if family == "environment":
                if name in VOLATILE or name.startswith(("SSH_", "XDG_SESSION_", "LD_")):
                    raise ValueError("Runtime or loader variables must not be managed")
                lines.append(f"export {name}={shlex.quote(value)}")
            elif family == "aliases":
                lines.append(f"alias {name}={shlex.quote(value)}")
            else:
                # Quoted body is defined by eval only when the reviewed function is called.
                # This prevents a malformed body from escaping its definition at startup.
                lines.append(f"function {name}() {{\n    eval {shlex.quote(value)}\n}}")
    return "\n".join(lines) + "\n"


def discover(content):
    """Parse literal assignments and simple reviewed function definitions, never source them."""
    result = {"environment": {}, "aliases": {}, "functions": {}}
    lines = iter(content.splitlines())
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.fullmatch(r"(alias|export)\s+([A-Za-z_][A-Za-z0-9_]*)=(.*)", stripped)
        if match:
            kind, name, raw = match.groups()
            # Accept a single literal token only; no command or variable expansion.
            if any(char in raw for char in "$" + chr(96) + "\\"):
                raise ValueError("Review dynamic shell assignments manually")
            if not re.fullmatch(r"'[^']*'|\"[^\"$]*\"|[A-Za-z0-9_./:+,-]+", raw):
                raise ValueError("Unsupported shell assignment")
            value = shlex.split(raw)[0] if raw not in ("''", '""') else ""
            family = "aliases" if kind == "alias" else "environment"
        else:
            match = re.fullmatch(r"(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\)\s*\{", stripped)
            if not match:
                raise ValueError("Select a file containing only reviewed shell definitions")
            name = match[1]
            family = "functions"
            body = []
            for part in lines:
                if part.strip() == "}":
                    break
                if "{" in part or "}" in part or part.rstrip().endswith("\\"):
                    raise ValueError("Review nested or continued functions manually")
                body.append(part)
            else:
                raise ValueError("Unterminated shell function")
            value = "\n".join(body).strip()
        if name in result[family]:
            raise ValueError("Duplicate shell definition")
        result[family][name] = value
    render(result)
    return {key: value for key, value in result.items() if value}
