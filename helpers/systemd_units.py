"""Review and normalize explicitly managed systemd unit and drop-in files."""

import re

MARKER = "# Managed by pyinfra-toolkit"
UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,180}\.(?:service|timer|socket|path)")
DROPIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.conf")
SENSITIVE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----|(?:password|passwd|passphrase|secret|token|credential|api.?key)"
    r"\s*[:=]\s*\S+|://[^/\s@]+:[^/\s@]+@|\bBearer\s+\S+|\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}",
    re.I,
)


def _validate_systemd_line(line, sections):
    """Validate one directive and update the section index."""
    if any(not char.isprintable() and char != "\t" for char in line):
        raise ValueError("Unexpected control character in systemd file")
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", ";")):
        return
    if stripped.endswith("\\"):
        raise ValueError("Continued systemd directives require manual review")
    if re.fullmatch(r"\[[A-Za-z][A-Za-z0-9]*\]", stripped):
        sections.add(stripped[1:-1])
        return
    key, separator, _ = stripped.partition("=")
    if not sections or not separator or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", key.strip()):
        raise ValueError("Malformed systemd directive")
    if key.strip() in {"Environment", "SetCredential", "SetCredentialEncrypted"}:
        raise ValueError("Inline environment and credential directives are not imported or deployed")


def validate_content(text, unit=None):
    """Check structure and refuse inline secrets; semantic review remains mandatory."""
    if not isinstance(text, str) or not text.strip() or len(text) > 65536 or SENSITIVE.search(text):
        raise ValueError("Invalid or potentially sensitive systemd content")
    sections = set()
    for line in text.splitlines():
        _validate_systemd_line(line, sections)
    if not sections or (unit and unit.rsplit(".", 1)[1].capitalize() not in sections):
        raise ValueError("Systemd file lacks the expected unit section")
    return text.removeprefix(MARKER + "\\n").rstrip("\\n") + "\\n"


def normalize(settings):
    """Validate all scopes, unit identities, file content and optional lifecycle settings."""
    if not isinstance(settings, dict) or set(settings) - {"system", "user"}:
        raise ValueError("systemd_units must map system/user scopes")
    result = {}
    for scope, units in settings.items():
        if not isinstance(units, dict):
            raise ValueError("Systemd scope must contain a unit mapping")
        result[scope] = {}
        for unit, entry in units.items():
            if not isinstance(unit, str) or not UNIT.fullmatch(unit) or not isinstance(entry, dict):
                raise ValueError("Unsupported systemd unit name or definition")
            if set(entry) - {"content", "dropins", "enabled", "running", "restart_on_change"}:
                raise ValueError("Unsupported systemd unit option")
            cleaned = dict(entry)
            for key in ("enabled", "running", "restart_on_change"):
                if key in cleaned and not isinstance(cleaned[key], bool):
                    raise ValueError("Systemd lifecycle options must be booleans")
            if "@." in unit and any(key in entry for key in ("enabled", "running", "restart_on_change")):
                raise ValueError("Template unit lifecycle must be managed through an instance")
            if cleaned.get("running") is False and cleaned.get("restart_on_change"):
                raise ValueError("Stopped units cannot request restart on change")
            if "content" in cleaned:
                cleaned["content"] = validate_content(cleaned["content"], unit)
            dropins = cleaned.get("dropins", {})
            if not isinstance(dropins, dict) or not all(isinstance(name, str) and DROPIN.fullmatch(name) for name in dropins):
                raise ValueError("Invalid systemd drop-in filename")
            if dropins:
                cleaned["dropins"] = {name: validate_content(text) for name, text in dropins.items()}
            if "content" not in cleaned and not dropins:
                raise ValueError("A managed systemd unit requires a reviewed file or drop-in")
            result[scope][unit] = cleaned
    return result


def desired_files(unit, entry):
    """Return file names relative to the selected systemd scope."""
    result = {}
    if "content" in entry:
        result[unit] = MARKER + "\n" + entry["content"]
    for name, content in entry.get("dropins", {}).items():
        result[f"{unit}.d/{name}"] = MARKER + "\n" + content
    return result


def reconcile(current, desired):
    """Adopt only identical existing files; otherwise require our ownership marker."""
    if current is None:
        return desired
    if current.rstrip("\n") == desired.rstrip("\n"):
        return None
    if not current.startswith(MARKER + "\n") and current.rstrip("\n") != desired.removeprefix(MARKER + "\n").rstrip("\n"):
        raise ValueError("Refusing to overwrite an unmanaged systemd file")
    validate_content(current)
    return desired
