"""Validate and render selected literal tmux options without running tmux."""

import re

OPTIONS = {
    "mouse": ("-g", bool),
    "base-index": ("-g", 1000000),
    "pane-base-index": ("-gw", 1000000),
    "pane-border-status": ("-gw", ("off", "top", "bottom")),
    "history-limit": ("-g", 1000000),
    "escape-time": ("-s", 10000),
    "status-position": ("-g", ("top", "bottom")),
    "renumber-windows": ("-g", bool),
    "focus-events": ("-s", bool),
}


def option_value(name, value):
    """Return a safe tmux literal for a supported option."""
    if name not in OPTIONS:
        raise ValueError("Unsupported tmux option")
    _, constraint = OPTIONS[name]
    if constraint is bool and isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(constraint, int) and isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= constraint:
        return str(value)
    if isinstance(constraint, tuple) and isinstance(value, str) and value in constraint:
        return value
    raise ValueError("Invalid tmux option value")


def render(settings):
    """Produce a deterministic fragment containing only literal options."""
    if not isinstance(settings, dict) or not all(isinstance(name, str) for name in settings):
        raise ValueError("tmux_settings must be a mapping of option names")
    lines = ["# Managed by pyinfra-toolkit"]
    for name, value in sorted(settings.items()):
        literal = option_value(name, value)
        lines.append(f"set {OPTIONS[name][0]} {name} {literal}")
    return "\n".join(lines) + "\n"


def discover(content):
    """Parse an explicitly selected option-only fragment, never execute commands."""
    result = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"(set|set-option|setw|set-window-option)\s+(-g|-gw|-s)\s+([a-z-]+)\s+([a-z0-9]+)", line)
        if not match:
            raise ValueError("Select a tmux fragment containing only supported literal options")
        command, scope, name, raw = match.groups()
        if command in {"setw", "set-window-option"}:
            if scope != "-g":
                raise ValueError("Unsupported tmux option scope")
            scope = "-gw"
        if name not in OPTIONS or scope != OPTIONS[name][0] or name in result:
            raise ValueError("Unsupported or duplicate tmux option")
        constraint = OPTIONS[name][1]
        if constraint is bool and raw in {"on", "off"}:
            value = raw == "on"
        elif isinstance(constraint, int) and re.fullmatch(r"[0-9]{1,7}", raw):
            value = int(raw)
        else:
            value = raw
        option_value(name, value)
        result[name] = value
    return result
