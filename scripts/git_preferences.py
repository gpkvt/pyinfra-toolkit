"""Portable Git preferences; never import credential configuration or shell aliases."""

import re
import shlex

SAFE_KEYS = frozenset({
    "user.name", "user.email", "init.defaultbranch", "pull.ff", "pull.rebase",
    "push.default", "fetch.prune", "core.autocrlf", "core.filemode",
    "core.ignorecase", "diff.algorithm", "merge.conflictstyle", "rebase.autosquash",
    "rerere.enabled", "commit.verbose", "color.ui",
})
ALIAS_COMMANDS = frozenset({"status", "log", "diff", "show", "branch", "switch", "checkout",
                           "restore", "add", "commit", "fetch", "pull", "push", "rebase",
                           "merge", "stash", "tag", "reset", "rev-parse", "blame", "shortlog",
                           "describe", "remote", "cherry-pick", "reflog", "bisect"})
SECRET = re.compile(r"password|passwd|passphrase|secret|token|credential|private.?key|api.?key|"
                    r"gh[pousr]_|github_pat_|sk-[A-Za-z0-9_-]{8,}|://", re.I)


def supported(key, value):
    """Allow known settings and ordinary Git command aliases, not executable shell aliases."""
    if not isinstance(key, str) or not isinstance(value, str) or not value or not value.isprintable():
        return False
    if SECRET.search(value):
        return False
    if key in SAFE_KEYS:
        return True
    if not re.fullmatch(r"alias\.[a-z0-9][a-z0-9-]*", key) or value.startswith("!"):
        return False
    try:
        words = shlex.split(value)
    except ValueError:
        return False
    return bool(words and words[0] in ALIAS_COMMANDS and not any(
        word.startswith(("-c", "--config-env", "--exec", "--upload-pack", "--receive-pack"))
        or any(char in word for char in "$" + chr(96) + ";|&<>")
        for word in words[1:]
    ))


def validate(settings):
    """Reject unsupported settings rather than accidentally rendering unsafe configuration."""
    if not isinstance(settings, dict) or not all(supported(key, value) for key, value in settings.items()):
        raise ValueError("Unsupported Git preference or alias")


def discover(output):
    """Parse Git's NUL-delimited config output; skip ambiguous and unsupported entries."""
    values = {}
    duplicates = set()
    for entry in output.split("\0"):
        key, separator, value = entry.partition("\n")
        if not separator or not supported(key, value):
            continue
        if key in values:
            duplicates.add(key)
        values[key] = value
    return {key: value for key, value in values.items() if key not in duplicates}


def render(baseline, settings):
    """Append deterministic, quoted settings after the repository's existing defaults."""
    validate(settings)
    sections = {}
    for key, value in sorted(settings.items()):
        section, name = key.split(".", 1)
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        sections.setdefault(section, []).append(f'    {name} = "{escaped}"')
    if not sections:
        return baseline
    return baseline.rstrip("\n") + "\n\n# Managed Git preferences\n" + "\n".join(
        "\n".join([f"[{section}]", *lines]) for section, lines in sections.items()
    ) + "\n"
