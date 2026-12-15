"""Reconcile reviewed COSMIC output groups without replacing unrelated layouts."""

import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/|[A-Za-z_][A-Za-z0-9_]*|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[(),:{}\[\]]')
TRANSFORMS = {"Normal", "_90", "_180", "_270", "Flipped", "Flipped90", "Flipped180", "Flipped270"}


class Reader:
    """Parse the limited RON grammar used by the compositor's output file."""

    def __init__(self, source):
        self.source = source
        self.tokens = []
        end = 0
        for match in TOKEN.finditer(source):
            if source[end:match.start()].strip():
                raise ValueError("Unsupported COSMIC output syntax")
            end = match.end()
            if not match[0].startswith(("//", "/*")):
                self.tokens.append(match)
        if source[end:].strip():
            raise ValueError("Unsupported COSMIC output syntax")
        self.position = 0

    def peek(self):
        """Return the next token, or an end marker."""
        return self.tokens[self.position][0] if self.position < len(self.tokens) else ""

    def take(self, expected=None):
        """Consume a token, optionally checking its exact value."""
        value = self.peek()
        if not value or (expected is not None and value != expected):
            raise ValueError("Malformed COSMIC output layout")
        self.position += 1
        return value

    def sequence(self, end, depth):
        """Read a tuple or list with optional trailing comma."""
        result = []
        while self.peek() != end:
            result.append(self.value(depth + 1))
            if self.peek() == end:
                break
            self.take(",")
        self.take(end)
        return result

    def fields(self, depth):
        """Read a named RON struct with unique fields."""
        result = {}
        while self.peek() != ")":
            key = self.take()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or key in result:
                raise ValueError("Invalid or duplicate COSMIC field")
            self.take(":")
            result[key] = self.value(depth + 1)
            if self.peek() == ")":
                break
            self.take(",")
        self.take(")")
        return result

    def value(self, depth=0):
        """Read a scalar, enum, named struct, tuple or list."""
        if depth > 30:
            raise ValueError("COSMIC output layout nesting exceeds limit")
        token = self.take()
        if token == "[":
            return self.sequence("]", depth)
        if token == "(":
            if self.position + 1 < len(self.tokens) and self.tokens[self.position + 1][0] == ":":
                return self.fields(depth)
            return self.sequence(")", depth)
        if token.startswith('"'):
            return json.loads(token)
        if token in {"true", "false"}:
            return token == "true"
        if re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", token):
            return json.loads(token)
        if token == "None":
            return None
        if token in {"Some", "mirroring", "Mirroring"}:
            self.take("(")
            value = self.value(depth + 1)
            self.take(")")
            return (token, value)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token):
            return ("enum", token)
        raise ValueError("Unsupported COSMIC output value")

    def span(self):
        """Return parsed value, original text and replacement offsets."""
        start = self.tokens[self.position].start()
        value = self.value()
        end = self.tokens[self.position - 1].end()
        return value, self.source[start:end], (start, end)


def integer(value, low, high):
    """Distinguish numeric settings from booleans."""
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def pair(value, low, high):
    """Validate a fixed-size integer tuple."""
    return isinstance(value, list) and len(value) == 2 and all(integer(item, low, high) for item in value)


def identity(outputs):
    """Match exact connector/make/model ordering; never infer hardware."""
    if not isinstance(outputs, list) or not outputs or len(outputs) > 32:
        raise ValueError("Invalid COSMIC output group")
    result = []
    for output in outputs:
        if not isinstance(output, dict) or set(output) != {"connector", "make", "model"}:
            raise ValueError("Unsupported COSMIC output identity")
        if not all(isinstance(value, str) and value.isprintable() and len(value) <= 256 for value in output.values()):
            raise ValueError("Invalid COSMIC output identity")
        result.append(tuple(output[key] for key in ("connector", "make", "model")))
    if len({item[0] for item in result}) != len(result):
        raise ValueError("Duplicate COSMIC output connector")
    return tuple(result)


def enum(value, names):
    """Recognize a RON enum without accepting quoted strings."""
    return isinstance(value, tuple) and len(value) == 2 and value[0] == "enum" and value[1] in names


def optional_integer(value, low, high):
    """Accept None or Some(integer)."""
    return value is None or (isinstance(value, tuple) and len(value) == 2 and value[0] == "Some" and integer(value[1], low, high))


def validate_group(outputs, settings):
    """Validate selected layout modes, scaling, position and at least one enabled output."""
    names = identity(outputs)
    if not isinstance(settings, list) or len(settings) != len(names):
        raise ValueError("COSMIC output and setting counts differ")
    required = {"mode", "scale", "transform", "position"}
    optional = {"vrr", "enabled", "max_bpc", "xwayland_primary"}
    enabled = []
    for config in settings:
        if not isinstance(config, dict) or not required <= config.keys() or set(config) - required - optional:
            raise ValueError("Unsupported COSMIC output configuration fields")
        mode = config["mode"]
        if not isinstance(mode, list) or len(mode) != 2 or not pair(mode[0], 1, 32768) or not optional_integer(mode[1], 1, 2000000):
            raise ValueError("Invalid COSMIC output mode")
        scale = config["scale"]
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or not 0.25 <= scale <= 8:
            raise ValueError("Invalid COSMIC output scale")
        if not pair(config["position"], 0, 100000) or not enum(config["transform"], TRANSFORMS):
            raise ValueError("Invalid COSMIC output position or transform")
        state = config.get("enabled", True)
        if not isinstance(state, bool) and not (
            isinstance(state, tuple) and state[0] in {"mirroring", "Mirroring"} and isinstance(state[1], str)
        ):
            raise ValueError("Invalid COSMIC output state")
        enabled.append(state)
        vrr = config.get("vrr", True)
        if not isinstance(vrr, bool) and not enum(vrr, {"force"}):
            raise ValueError("Unsupported COSMIC adaptive sync setting")
        if not optional_integer(config.get("max_bpc"), 6, 32) or not isinstance(config.get("xwayland_primary", False), bool):
            raise ValueError("Invalid COSMIC output option")
    active = {name[0] for name, state in zip(names, enabled) if state is True}
    if not active or any(isinstance(state, tuple) and state[1] not in active for state in enabled):
        raise ValueError("COSMIC layout must retain an enabled output and valid mirrors")
    return names


def parse_file(source):
    """Index the compositor's output groups while retaining original byte ranges."""
    reader = Reader(source)
    reader.take("(")
    reader.take("config")
    reader.take(":")
    reader.take("{")
    result = {}
    while reader.peek() != "}":
        outputs, raw_outputs, _ = reader.span()
        reader.take(":")
        settings, raw_settings, span = reader.span()
        key = identity(outputs)
        if key in result:
            raise ValueError("Duplicate COSMIC output layout")
        result[key] = (outputs, settings, raw_outputs, raw_settings, span)
        if reader.peek() == "}":
            break
        reader.take(",")
    reader.take("}")
    if reader.peek() == ",":
        reader.take(",")
    reader.take(")")
    if reader.peek():
        raise ValueError("Unexpected trailing COSMIC output data")
    return result


def reviewed(entries):
    """Validate the explicitly selected RON group definitions."""
    if not isinstance(entries, list):
        raise ValueError("cosmic.display_layouts must be a list")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"outputs", "settings"}:
            raise ValueError("Invalid COSMIC display layout")
        parsed = []
        for field in ("outputs", "settings"):
            if not isinstance(entry[field], str) or len(entry[field]) > 65536:
                raise ValueError("Invalid COSMIC display layout text")
            reader = Reader(entry[field])
            parsed.append(reader.value())
            if reader.peek():
                raise ValueError("Unexpected COSMIC layout suffix")
        key = validate_group(parsed[0], parsed[1])
        if key in result:
            raise ValueError("Duplicate reviewed COSMIC output group")
        result[key] = (parsed[1], entry["settings"])
    return result


def discover(source):
    """Export saved hardware-specific groups only after explicit selection."""
    entries = [{"outputs": record[2], "settings": record[3]} for record in parse_file(source).values()]
    reviewed(entries)
    return entries


def merge(source, entries):
    """Update only matching saved hardware groups; preserve all other bytes."""
    wanted = reviewed(entries)
    actual = parse_file(source)
    replacements = []
    for key, (settings, raw) in wanted.items():
        if key not in actual:
            raise ValueError("COSMIC display hardware group not present; configure it in the GUI first")
        if settings != actual[key][1]:
            replacements.append((*actual[key][4], raw))
    for start, end, raw in sorted(replacements, reverse=True):
        source = source[:start] + raw + source[end:]
    return source


def safe_read(path):
    """Read an existing regular user-owned output file without following links."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe COSMIC state path")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_size > 2**20:
        raise ValueError("Unsafe COSMIC output file")
    return info, path.read_bytes()


def compositor_running():
    """Detect the owning user's running compositor without starting a session."""
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            if process.stat().st_uid == os.getuid() and (process / "comm").read_text().strip() == "cosmic-comp":
                return True
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return False


def reconcile(path, entries, apply=False):
    """Compare privately; require a stopped compositor before writing its state."""
    info, original = safe_read(path)
    updated = merge(original.decode("utf-8"), entries).encode("utf-8")
    if updated == original:
        return False
    if not apply:
        return True
    if compositor_running():
        raise ValueError("Log out of COSMIC before applying display layout changes")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-outputs-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
            if os.fstat(handle.fileno()).st_gid != info.st_gid:
                os.fchown(handle.fileno(), -1, info.st_gid)
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
            current, content = safe_read(path)
            if current.st_ino != info.st_ino or content != original or compositor_running():
                raise ValueError("COSMIC output state changed during deployment")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return True


def main():
    """Expose only private status and safe failure messages."""
    try:
        mode, filename = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Invalid mode")
        changed = reconcile(Path(filename), json.load(sys.stdin), apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        print("COSMIC display management failed; review saved hardware layout and log out before deployment.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
