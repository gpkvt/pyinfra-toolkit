"""Reconcile reviewed COSMIC output groups without replacing unrelated layouts."""

import hashlib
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

    def _compound_value(self, token, depth):
        """Parse one tuple/list/struct delimiter with bounded recursion."""
        if token == "[":
            return self.sequence("]", depth)
        if token == "(":
            if self.position + 1 < len(self.tokens) and self.tokens[self.position + 1][0] == ":":
                return self.fields(depth)
            return self.sequence(")", depth)
        raise ValueError("Unsupported COSMIC compound value")

    def _scalar_value(self, token, depth):
        """Parse one scalar, enum or wrapped RON value."""
        if token.startswith('"'):
            value = json.loads(token)
        elif token in {"true", "false"}:
            value = token == "true"
        elif re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", token):
            value = json.loads(token)
        elif token == "None":
            value = None
        elif token in {"Some", "mirroring", "Mirroring"}:
            self.take("(")
            nested = self.value(depth + 1)
            self.take(")")
            value = (token, nested)
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token):
            value = ("enum", token)
        else:
            raise ValueError("Unsupported COSMIC output value")
        return value

    def value(self, depth=0):
        """Read a scalar, enum, named struct, tuple or list."""
        if depth > 30:
            raise ValueError("COSMIC output layout nesting exceeds limit")
        token = self.take()
        return self._compound_value(token, depth) if token in {"[", "("} else self._scalar_value(token, depth)

    def span(self):
        """Return parsed value, original text and replacement offsets."""
        if not self.peek():
            raise ValueError("Malformed COSMIC output layout")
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


def validate_seed(entries, fingerprints):
    """Require one reviewed layout and an exact connector-to-EDID digest mapping."""
    layouts = reviewed(entries)
    if not isinstance(fingerprints, dict) or len(layouts) != 1:
        raise ValueError("Initial COSMIC state requires exactly one reviewed layout")
    connectors = {item[0] for item in next(iter(layouts))}
    if set(fingerprints) != connectors or not all(
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
        for value in fingerprints.values()
    ):
        raise ValueError("Initial COSMIC state requires reviewed EDID fingerprints")
    return layouts


def connected_displays(root=Path("/sys/class/drm")):
    """Read connected DRM connector identities and advertised resolutions."""
    connected = {}
    if not root.is_dir():
        raise ValueError("DRM hardware information unavailable")
    for connector in sorted(root.glob("card*-*")):
        status = connector / "status"
        if not status.exists():
            continue
        state = status.read_text(encoding="ascii").strip()
        if state == "disconnected":
            continue
        if state != "connected":
            raise ValueError("Unknown DRM connector status")
        name = connector.name.split("-", 1)[1]
        edid = (connector / "edid").read_bytes()
        if name in connected or len(edid) < 128 or len(edid) % 128 or edid[:8] != bytes.fromhex("00ffffffffffff00"):
            raise ValueError("Ambiguous or unavailable DRM monitor identity")
        modes = set((connector / "modes").read_text(encoding="ascii").splitlines())
        connected[name] = (hashlib.sha256(edid).hexdigest(), modes)
    return connected


def seed_layout(entries, fingerprints):
    """Render only an explicitly reviewed layout for matching connected hardware."""
    layouts = validate_seed(entries, fingerprints)
    hardware = connected_displays()
    if {name: data[0] for name, data in hardware.items()} != fingerprints:
        raise ValueError("Connected monitor fingerprints differ from reviewed layout")
    names, (settings, _) = next(iter(layouts.items()))
    for name, config in zip(names, settings):
        width, height = config["mode"][0]
        if f"{width}x{height}" not in hardware[name[0]][1]:
            raise ValueError("Reviewed resolution is not advertised by connected monitor")
    entry = entries[0]
    return f"(config: {{\n{entry['outputs']}: {entry['settings']},\n}},)\n".encode("utf-8")


def create_seed(path, entries, fingerprints, apply):
    """Seed an absent state file without overwriting a concurrently created file."""
    content = seed_layout(entries, fingerprints)
    if not apply:
        return True
    if compositor_running():
        raise ValueError("Log out of COSMIC before creating display state")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe COSMIC state path")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-outputs-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            if compositor_running() or seed_layout(entries, fingerprints) != content:
                raise ValueError("COSMIC hardware or session changed during deployment")
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return True


def reconcile(path, entries, apply=False, fingerprints=None):
    """Compare privately; require a stopped compositor before writing its state."""
    if fingerprints is not None:
        validate_seed(entries, fingerprints)
    try:
        info, original = safe_read(path)
    except FileNotFoundError:
        if fingerprints is None:
            raise
        return create_seed(path, entries, fingerprints, apply)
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
        payload = json.load(sys.stdin)
        if isinstance(payload, dict):
            if set(payload) != {"entries", "fingerprints"}:
                raise ValueError("Invalid COSMIC seed request")
            changed = reconcile(Path(filename), payload["entries"], apply=mode == "apply",
                                fingerprints=payload["fingerprints"])
        else:
            changed = reconcile(Path(filename), payload, apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        print("COSMIC display management failed; review saved hardware layout and log out before deployment.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
