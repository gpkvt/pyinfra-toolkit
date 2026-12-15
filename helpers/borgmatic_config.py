"""Render and reconcile private Borgmatic policy without repository access."""

import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile

MARKER = "# Managed by pyinfra-toolkit\n"
PASSWORD_KEY = "encryption_passphrase: "
CONTEXT = ("mount", "label", "keep_daily", "keep_weekly", "keep_monthly", "keep_yearly",
           "check_repo_freq", "check_archive_freq")


def single_line(value):
    """Reject missing values, control characters and ambiguous whitespace."""
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise ValueError("Invalid Borgmatic single-line setting")
    return value


def absolute_path(value):
    """Validate an explicit non-root absolute local path."""
    value = single_line(value)
    if not value.startswith("/") or PurePosixPath(value) == PurePosixPath("/") or ".." in PurePosixPath(value).parts:
        raise ValueError("Borgmatic requires a non-root absolute path")
    return value


def settings(config, home, legacy):
    """Resolve explicit settings, preserving previous template context and defaults."""
    home = absolute_path(home)
    if (config.get("schedule") or config.get("restore_verify_paths")
            or "freshness_max_age_hours" in config or "failure_unit" in config):
        raise ValueError("Backup scheduling, notifications, freshness and sample restore verification require Restic")
    sources = config.get("sources", [home])
    if not isinstance(sources, list) or not sources:
        raise ValueError("Borgmatic sources must be a nonempty list")
    sources = [absolute_path(source) for source in sources]
    repository = absolute_path(config.get("repository", legacy.get("mount", "/mnt/backup/borg/notebook")))
    if any(PurePosixPath(repository).is_relative_to(PurePosixPath(source))
           or PurePosixPath(source).is_relative_to(PurePosixPath(repository)) for source in sources):
        raise ValueError("Borgmatic repository and sources must not overlap")
    result = {"sources": sources, "mount": repository,
              "label": single_line(config.get("label", legacy.get("label", "notebook")))}
    for period, default in (("daily", 7), ("weekly", 4), ("monthly", 6), ("yearly", 2)):
        key = "keep_" + period
        value = config.get(key, legacy.get(key, default))
        if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
            value = int(value)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError("Invalid Borgmatic retention count")
        result[key] = value
    for key, alias, default in (("check_repo_freq", "check_frequency", "1 week"),
                                ("check_archive_freq", "read_data_frequency", "1 month")):
        value = config.get(alias, legacy.get(key, default))
        if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,5} (?:day|week|month)s?", value):
            raise ValueError("Borgmatic check frequencies must be positive day, week or month intervals")
        result[key] = value
    return result


def scalar(value):
    """JSON double-quoted strings are valid YAML scalar strings."""
    return json.dumps(value, ensure_ascii=False)


def render(template, values, password, legacy=False):
    """Render a trusted fixed template; never evaluate inventory or template code."""
    if not template.startswith(MARKER):
        raise ValueError("Unrecognized Borgmatic template")
    single_line(password)
    rendered = template.removeprefix(MARKER) if legacy else template
    substitutions = {key: (str(value) if legacy or isinstance(value, int) else scalar(value))
                     for key, value in values.items() if key != "sources"}
    substitutions["sources"] = "\n".join("  - " + (source if legacy else scalar(source)) for source in values["sources"])
    substitutions["passphrase"] = scalar(password)
    names = re.findall(r"\{\{ ([a-z_]+) \}\}", rendered)
    if set(names) != set(substitutions) or len(names) != len(substitutions):
        raise ValueError("Unrecognized Borgmatic template fields")
    return re.sub(r"\{\{ ([a-z_]+) \}\}", lambda match: substitutions[match[1]], rendered).rstrip("\n") + "\n"


def credential(content):
    """Extract the single supported generated YAML credential scalar."""
    lines = [line[len(PASSWORD_KEY):] for line in content.splitlines() if line.startswith(PASSWORD_KEY)]
    if len(lines) != 1:
        raise ValueError("Unrecognized Borgmatic credential format")
    try:
        return single_line(json.loads(lines[0]))
    except (ValueError, TypeError):
        raise ValueError("Unrecognized Borgmatic credential format") from None


def public_policy(content):
    """Remove only the credential line from recognized generated policy."""
    credential(content)
    return "\n".join(line for line in content.splitlines() if not line.startswith(PASSWORD_KEY))


def payload(template, values, password):
    """Build private stdin payload; legacy policy is credential-free."""
    legacy_values = [values["mount"], *values["sources"], values["label"]]
    # Avoid interpreting YAML-looking plain scalars as the corresponding quoted strings.
    simple = all(re.fullmatch(r"[A-Za-z0-9_./-]+", value) for value in legacy_values)
    label = values["label"].lower()
    simple = simple and bool(re.fullmatch(r"[a-z_][a-z0-9_.-]*", label)) and label not in {
        "null", "true", "false", "yes", "no", "on", "off", "y", "n",
    }
    legacy = public_policy(render(template, values, password, legacy=True)) if simple else None
    return json.dumps({"desired": render(template, values, password), "legacy": legacy})


def managed_shape(content):
    """Recognize the full generated file, allowing only known policy scalars to vary."""
    credential(content)
    result = []
    sources = False
    source_count = 0
    for line in content.splitlines():
        if line == "source_directories:":
            sources = True
            result.append(line)
            continue
        if sources and line.startswith('  - "'):
            absolute_path(json.loads(line[4:]))
            if not source_count:
                result.append("  - <source>")
            source_count += 1
            continue
        if sources:
            if not source_count:
                raise ValueError("Invalid generated source list")
            sources = False
        key = next((prefix for prefix in ("  - path: ", "    label: ", "    frequency: ", PASSWORD_KEY)
                    if line.startswith(prefix)), None)
        if key is not None:
            single_line(json.loads(line[len(key):]))
            result.append(key + "<string>")
        elif re.fullmatch(r"keep_(?:daily|weekly|monthly|yearly): [0-9]+", line):
            result.append(line.partition(":")[0] + ": <count>")
        else:
            result.append(line)
    return result


def safe_stat(path, directory=False):
    """Reject unsafe paths and foreign ownership before reading or writing."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe Borgmatic configuration path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if info.st_uid != os.getuid() or info.st_gid != os.getgid():
        raise ValueError("Foreign Borgmatic configuration ownership")
    if directory:
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
            raise ValueError("Unsafe Borgmatic configuration directory")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Unsafe Borgmatic configuration file")
    return info


def read_config(path):
    """Read an owned regular file without following its final path component."""
    info = safe_stat(path)
    if info is None:
        return None, None
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        observed = os.fstat(handle.fileno())
        if (info.st_dev, info.st_ino) != (observed.st_dev, observed.st_ino) or not stat.S_ISREG(observed.st_mode):
            raise ValueError("Borgmatic configuration changed concurrently")
        raw = handle.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Borgmatic configuration is too large")
    return info, raw


def plan(path, request):
    """Return fixed status and existing bytes; refuse credential changes and foreign files."""
    if not isinstance(request, dict) or set(request) != {"desired", "legacy"}:
        raise ValueError("Invalid Borgmatic request")
    desired, legacy = request["desired"], request["legacy"]
    if not isinstance(desired, str) or not desired.startswith(MARKER) or (legacy is not None and not isinstance(legacy, str)):
        raise ValueError("Invalid Borgmatic request")
    password = credential(desired)
    safe_stat(path.parent, directory=True)
    info, raw = read_config(path)
    if raw is None:
        return "needed", info, raw
    previous = raw.decode("utf-8")
    if not hmac.compare_digest(credential(previous).encode(), password.encode()):
        return "mismatch", info, raw
    if previous.startswith(MARKER):
        if managed_shape(previous) != managed_shape(desired):
            return "unmanaged", info, raw
    elif legacy is None or public_policy(previous) != legacy:
        return "unmanaged", info, raw
    if raw == desired.encode() and stat.S_IMODE(info.st_mode) == 0o600:
        return "current", info, raw
    return "needed", info, raw


def apply(path, request):
    """Atomically provision or update verified configuration; never rotate a key."""
    status, info, previous = plan(path, request)
    if status == "current":
        return
    if status != "needed":
        raise ValueError("Cannot safely update Borgmatic configuration")
    if safe_stat(path.parent, directory=True) is None:
        path.parent.mkdir(mode=0o700)
    safe_stat(path.parent, directory=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".borgmatic-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(request["desired"].encode())
            handle.flush()
            os.fsync(handle.fileno())
            current, raw = read_config(path)
            if info is None:
                if current is not None:
                    raise ValueError("Borgmatic configuration changed concurrently")
                os.link(temporary, path)
            else:
                if current is None or (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino) or raw != previous:
                    raise ValueError("Borgmatic configuration changed concurrently")
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    """Private stdin protocol; never print configuration values."""
    try:
        mode, filename = sys.argv[1:]
        path = Path(filename)
        request = json.load(sys.stdin)
        if mode == "status":
            print(plan(path, request)[0])
        elif mode == "apply":
            apply(path, request)
        else:
            raise ValueError("Invalid Borgmatic mode")
    except (OSError, ValueError, TypeError, KeyError):
        if len(sys.argv) > 1 and sys.argv[1] == "status":
            print("invalid")
        else:
            print("Cannot safely provision Borgmatic configuration; verify existing configuration and vault privately.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
