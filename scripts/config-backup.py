#!/usr/bin/env python3
"""Independent Proton Drive configuration file backups and remote inventory."""

import argparse
import ast
import configparser
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from uuid import uuid4

MARKER = ".pyinfra-remote-inventory"
LIMIT = 32 * 1024 * 1024
REQUIRED = {"inventory.py", "secrets.json.gpg", "group_data/@local.py", "group_data/workstation.py"}
GROUP_FILE = re.compile(r"(?:group_data|host_data)/[A-Za-z0-9_@-][A-Za-z0-9_@.-]*\.py\Z")
REVISION = re.compile(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{32}\Z")
MAX_FILES = 256


class ConfigError(Exception):
    """Safe diagnostic without configuration contents or credentials."""


def exists(path):
    """Include dangling symlinks in collision checks."""
    return path.exists() or path.is_symlink()


def read_file(path, private=False):
    """Read an owned regular file, never a link or device."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        info = os.fstat(handle.fileno())
        unsafe_identity = not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
        if unsafe_identity or (private and info.st_mode & 0o077) or info.st_size > LIMIT:
            raise ConfigError("Unsafe or oversized configuration file")
        data = handle.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ConfigError("Configuration file exceeds size limit")
    return data


def allowed(name):
    """Only inventory, group/host data, APT exclusions and the encrypted vault."""
    return (name in REQUIRED or name == "group_data/apt-sync-exclude.txt"
            or GROUP_FILE.fullmatch(name) is not None)


def group_paths(root):
    """Enumerate supported group and host files without following directories."""
    names = set()
    for folder in (root / "group_data", root / "host_data"):
        if folder.name == "host_data" and not exists(folder):
            continue
        if folder.is_symlink() or not folder.is_dir():
            raise ConfigError("Unsafe or missing inventory data directory")
        names.update(path.relative_to(root).as_posix() for path in folder.iterdir()
                     if allowed(path.relative_to(root).as_posix()))
    return names


def validate(files):
    """Validate complete file sets and syntax without executing inventory."""
    if (not REQUIRED <= files.keys() or len(files) > MAX_FILES
            or not all(allowed(name) for name in files)):
        raise ConfigError("Configuration is incomplete or contains unsupported paths")
    vault = files["secrets.json.gpg"]
    if (not vault or sum(map(len, files.values())) > LIMIT or not (
            vault.startswith(b"-----BEGIN PGP MESSAGE-----")
            or vault[0] in (0x84, 0x85, 0x86, 0x87, 0x8c, 0x8d, 0x8e, 0x8f, 0xc1, 0xc3))):
        raise ConfigError("Expected a GPG message and bounded configuration files")
    for name, data in files.items():
        if name.endswith(".py"):
            try:
                ast.parse(data)
            except (SyntaxError, ValueError) as error:
                raise ConfigError("Invalid Python configuration syntax") from error
    return files


def collect(root):
    """Never archive a plaintext vault, including a dangling link."""
    if exists(root / "secrets.json"):
        raise ConfigError("Plaintext secrets.json exists; encrypt or resolve it before backup")
    names = REQUIRED | group_paths(root)
    if len(names) > MAX_FILES:
        raise ConfigError("Too many configuration files")
    files = {}
    total = 0
    for name in sorted(names):
        data = read_file(root / name)
        total += len(data)
        if total > LIMIT:
            raise ConfigError("Configuration exceeds size limit")
        files[name] = data
    return validate(files)


def unique_pairs(pairs):
    """Reject duplicate JSON object keys rather than silently replacing data."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError("Duplicate JSON key")
        result[key] = value
    return result


def manifest(files):
    """Describe plain remote files with their exact content digests."""
    return {name: sha256(data).hexdigest() for name, data in sorted(validate(files).items())}


def parse_manifest(payload):
    """Reject paths outside the inventory allowlist before downloading any file."""
    value = json.loads(payload, object_pairs_hook=unique_pairs)
    if (not isinstance(value, dict) or not REQUIRED <= value.keys() or len(value) > MAX_FILES
            or not all(allowed(name) and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
                       for name, digest in value.items())):
        raise ConfigError("Invalid configuration manifest")
    return value


def absolute(value):
    """Require literal absolute paths suitable for commands and systemd units."""
    if (not isinstance(value, str) or not value.startswith("/")
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ConfigError("Expected an absolute configuration path")
    return Path(value)


class Repository:
    """Plain Proton Drive files with immutable versions and commit manifests."""

    def __init__(self, settings, root=None):
        data = json.loads(read_file(settings, private=True), object_pairs_hook=unique_pairs)
        if not isinstance(data, dict) or set(data) - {"remote", "profile", "rclone_config", "rclone_program"}:
            raise ConfigError("Invalid configuration backup settings")
        remote = data.get("remote")
        self.profile = data.get("profile")
        if (not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9_-]+:[A-Za-z0-9_./ -]+", remote)
                or not remote.split(":", 1)[1].strip("/ ") or ".." in Path(remote.split(":", 1)[1]).parts):
            raise ConfigError("Invalid Proton Drive remote")
        if not isinstance(self.profile, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", self.profile):
            raise ConfigError("Invalid Proton Drive profile")
        rclone_config = absolute(data.get("rclone_config"))
        if root is not None and rclone_config.resolve().is_relative_to(root):
            raise ConfigError("Keep rclone credentials outside the checkout")
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(read_file(rclone_config, private=True).decode())
        if config.get(remote.split(":", 1)[0], "type", fallback="") != "protondrive":
            raise ConfigError("The selected rclone remote must use the Proton Drive backend")
        program = absolute(data.get("rclone_program", "/usr/local/bin/rclone"))
        self.base = remote.rstrip("/") + "/" + self.profile
        self.args = [str(program), "--config", str(rclone_config), "--log-level", "ERROR"]
        self.environment = {key: value for key, value in os.environ.items() if not key.startswith("RCLONE_")}

    def execute(self, *args):
        """Keep backend output private and propagate all failures."""
        result = subprocess.run([*self.args, *args], env=self.environment, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, check=False, timeout=1800)
        if result.returncode:
            raise ConfigError(f"rclone {args[0]} failed (exit {result.returncode}); check Proton Drive privately")
        if len(result.stdout) > LIMIT:
            raise ConfigError("Remote response exceeds size limit")
        return result.stdout

    def initialize(self):
        """Create the dedicated profile's manifest directory; do not overwrite data."""
        self.execute("mkdir", self.base + "/commits")

    def revisions(self):
        """List only completed versions; incomplete uploads never become current."""
        names = self.execute("lsf", "--files-only", self.base + "/commits").decode().splitlines()
        revisions = []
        for name in names:
            if not name.endswith(".json") or not REVISION.fullmatch(name[:-5]):
                raise ConfigError("Unexpected configuration commit filename")
            revisions.append(name[:-5])
        return sorted(revisions)

    def latest(self):
        """Select the newest committed version."""
        return max(self.revisions(), default=None)

    def metadata(self, revision):
        """Read a bounded manifest for one exact committed revision."""
        if not revision or not REVISION.fullmatch(revision):
            raise ConfigError("No valid configuration version exists for this profile")
        return parse_manifest(self.execute("cat", "--count", str(LIMIT + 1), self.base + "/commits/" + revision + ".json"))

    def download(self, revision):
        """Verify every plain file before making configuration available locally."""
        files = {}
        total = 0
        for name, digest in self.metadata(revision).items():
            data = self.execute("cat", "--count", str(LIMIT + 1), self.base + "/versions/" + revision + "/" + name)
            total += len(data)
            if total > LIMIT or sha256(data).hexdigest() != digest:
                raise ConfigError("Configuration file failed integrity validation")
            files[name] = data
        return validate(files)

    def publish(self, files, expected):
        """Publish files first and the manifest last; skip unchanged snapshots."""
        desired = manifest(files)
        unchanged = expected is not None and self.metadata(expected) == desired
        if self.latest() != expected:
            raise ConfigError("Configuration changed remotely; retry from the latest version")
        if unchanged:
            # Detect corruption rather than claiming success for a broken backup.
            self.download(expected)
            print("Configuration unchanged; no version created.")
            return
        revision = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ-") + uuid4().hex
        if expected is not None and revision <= expected:
            raise ConfigError("Controller clock is older than the latest remote version")
        with tempfile.TemporaryDirectory(prefix="pyinfra-config-upload-") as temporary:
            folder = Path(temporary) / "files"
            folder.mkdir(mode=0o700)
            for name, data in sorted(files.items()):
                path = folder / name
                path.parent.mkdir(mode=0o700, exist_ok=True)
                write_new(path, data)
            self.execute("copy", "--immutable", str(folder), self.base + "/versions/" + revision)
            for name, digest in desired.items():
                data = self.execute("cat", "--count", str(LIMIT + 1), self.base + "/versions/" + revision + "/" + name)
                if sha256(data).hexdigest() != digest:
                    raise ConfigError("Uploaded configuration failed verification; not committed")
            if self.latest() != expected:
                raise ConfigError("Configuration changed during upload; incomplete version was not committed")
            path = Path(temporary) / "manifest.json"
            write_new(path, json.dumps(desired, sort_keys=True).encode())
            self.execute("copyto", "--immutable", str(path), self.base + "/commits/" + revision + ".json")
        if self.latest() != revision or self.metadata(revision) != desired:
            raise ConfigError("Published configuration could not be verified; inspect remote versions")
        print("Configuration files saved to Proton Drive.")


def git_output(root, *args):
    """Read repository state without running project configuration."""
    return subprocess.run(["git", *args], cwd=root, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=60).stdout


def pristine_inventory(root):
    """Permit replacing only the unmodified tracked inventory example."""
    return read_file(root / "inventory.py") == git_output(root, "show", "HEAD:inventory.py")


def clean_checkout(root):
    """Require a fresh destination before restore or enabling remote-only mode."""
    if (exists(root / "secrets.json") or exists(root / "secrets.json.gpg") or group_paths(root)
            or not pristine_inventory(root)):
        raise ConfigError("Existing local configuration detected; preserve it and use a fresh checkout")


def write_new(path, data):
    """Publish complete private files without replacing existing paths."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".config-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def replace_inventory(root, data):
    """Replace only the disposable checkout's unmodified tracked inventory."""
    if not pristine_inventory(root):
        raise ConfigError("Inventory was modified; refusing to replace it")
    with tempfile.NamedTemporaryFile(dir=root, prefix=".inventory-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, root / "inventory.py")
        finally:
            temporary.unlink(missing_ok=True)


def materialize(root, files):
    """Write validated files; the tracked inventory is handled separately."""
    for name, data in sorted(files.items()):
        if name != "inventory.py":
            path = root / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            write_new(path, data)


def restore(root, files):
    """Restore into a fresh checkout, never over existing private configuration."""
    validate(files)
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if REQUIRED <= group_paths(root) | {name for name in ("inventory.py", "secrets.json.gpg") if exists(root / name)}:
            if collect(root) == files:
                print("Configuration already restored.")
                return
        clean_checkout(root)
        created = []
        try:
            for name, data in sorted(files.items()):
                if name != "inventory.py":
                    path = root / name
                    path.parent.mkdir(mode=0o700, exist_ok=True)
                    write_new(path, data)
                    created.append((path, path.stat().st_ino))
            replace_inventory(root, files["inventory.py"])
        except (OSError, ConfigError):
            for path, inode in reversed(created):
                if exists(path) and path.lstat().st_ino == inode:
                    path.unlink()
            raise
    finally:
        os.close(lock)


def runtime_directory():
    """Require a user-private runtime directory, not persistent checkout storage."""
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    info = path.lstat()
    if not path.is_absolute() or path.resolve() != path or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ConfigError("A private XDG_RUNTIME_DIR is required for remote inventory")
    return path


def stage_checkout(root, stage, files):
    """Use committed project code, excluding the local vault and working-tree changes."""
    with tempfile.TemporaryFile(dir=stage.parent) as archive:
        subprocess.run(["git", "archive", "HEAD"], cwd=root, stdout=archive,
                       stderr=subprocess.DEVNULL, check=True, timeout=120)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as source:
            source.extractall(stage, filter="data")
    if exists(stage / "secrets.json") or exists(stage / "secrets.json.gpg") or group_paths(stage):
        raise ConfigError("Committed project contains private configuration; refusing remote staging")
    materialize(stage, files)
    (stage / "inventory.py").unlink()
    write_new(stage / "inventory.py", files["inventory.py"])


def remote_run(root, repository, command, publish=False):
    """Run against temporary inventory; publish changes only on explicit request."""
    clean_checkout(root)
    snapshot = repository.latest()
    original = repository.download(snapshot)
    stage = Path(tempfile.mkdtemp(prefix="pyinfra-inventory-", dir=runtime_directory()))
    preserve = False
    try:
        stage_checkout(root, stage, original)
        environment = os.environ.copy()
        environment["TMPDIR"] = str(stage.parent)
        environment["PATH"] = str(root / ".venv/bin") + os.pathsep + environment.get("PATH", "")
        preserve = publish
        result = subprocess.run(command, cwd=stage, env=environment, check=False)
        if result.returncode:
            return result.returncode
        updated = collect(stage)
        if publish:
            repository.publish(updated, snapshot)
        elif updated != original:
            preserve = True
            raise ConfigError("Configuration changed without --publish; changes were not saved")
        preserve = False
        return 0
    finally:
        if preserve:
            print(f"Unpublished configuration retained temporarily at {ascii(str(stage))}; recover privately before logout.",
                  file=sys.stderr)
        else:
            shutil.rmtree(stage)


def unit_arg(value):
    """Escape systemd syntax; ExecStart uses ':' to disable variable expansion."""
    value = str(absolute(str(value)))
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def timer_state(name):
    """Read exact unit state; a failed systemd query is not an inactive unit."""
    result = subprocess.run(["systemctl", "--user", "show", "--property=LoadState,UnitFileState,ActiveState",
                             "--", name], check=True, capture_output=True, text=True, timeout=30)
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if values.get("LoadState") != "loaded" or values.get("UnitFileState") not in ("enabled", "disabled"):
        raise ConfigError("Unexpected configuration timer state")
    if values.get("ActiveState") not in ("active", "inactive", "failed"):
        raise ConfigError("Configuration timer is transitioning; retry later")
    return values["UnitFileState"] == "enabled", values["ActiveState"] == "active"


def _timer_definitions(root, settings, profile, directory):
    """Build the exact managed service and daily timer unit contents."""
    prefix = "pyinfra-config-backup-" + profile
    name = prefix + ".timer"
    header = "# Managed by pyinfra-toolkit configuration backup\n"
    command = " ".join(map(unit_arg, (sys.executable, root / "scripts/config-backup.py")))
    service = (header + "[Unit]\nDescription=Pyinfra configuration file backup to Proton Drive\n"
               "[Service]\nType=oneshot\nUMask=0077\nExecStart=:" + command
               + " --root " + unit_arg(root) + " --settings " + unit_arg(settings) + " backup\n")
    timer_unit = (header + "[Unit]\nDescription=Daily pyinfra configuration backup\n[Timer]\nOnCalendar=daily\n"
                  "Persistent=true\n[Install]\nWantedBy=timers.target\n")
    return name, {prefix + ".service": service, name: timer_unit}


def _validate_timer_units(directory, definitions):
    """Refuse symlink paths and overwrite of any unmanaged or drifted unit."""
    if any(path.is_symlink() for path in (directory, *directory.parents)):
        raise ConfigError("Unsafe user systemd configuration path")
    header = "# Managed by pyinfra-toolkit configuration backup\n"
    for filename, definition in definitions.items():
        path = directory / filename
        if exists(path) and not read_file(path).startswith(header.encode()):
            raise ConfigError("Refusing to overwrite an unmanaged timer unit")
        if exists(path) and read_file(path) != definition.encode():
            raise ConfigError("Managed unit settings differ; review existing units before changing settings")


def _disable_backup_timer(directory, name):
    """Disable and stop only the exact managed timer when it is active."""
    path = directory / name
    if exists(path):
        enabled, active = timer_state(name)
        if enabled or active:
            subprocess.run(["systemctl", "--user", "disable", "--now", name], check=True)


def _enable_backup_timer(root, settings, directory, name, definitions):
    """Create missing managed units, reload only on change and enable the daily timer."""
    if exists(root / MARKER):
        raise ConfigError("Remote-only inventory is already versioned; no local backup timer is needed")
    collect(root)
    _validate_timer_units(directory, definitions)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    changed = False
    for filename, definition in definitions.items():
        path = directory / filename
        if not exists(path):
            write_new(path, definition.encode())
            changed = True
    if changed:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    enabled, active = timer_state(name)
    if not enabled or not active:
        subprocess.run(["systemctl", "--user", "enable", "--now", name], check=True)


def timer(root, settings, profile, enable):
    """Manage a dedicated user timer, never modify normal backup schedules."""
    directory = absolute(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "systemd/user"
    name, definitions = _timer_definitions(root, settings, profile, directory)
    if not enable:
        _disable_backup_timer(directory, name)
    else:
        _enable_backup_timer(root, settings, directory, name, definitions)


def main(argv=None):
    """Expose explicit initialization, recovery, scheduling and remote inventory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--settings", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "backup", "versions", "remote-only", "enable", "disable"):
        commands.add_parser(action)
    recovery = commands.add_parser("restore")
    recovery.add_argument("--revision")
    runner = commands.add_parser("run")
    runner.add_argument("--publish", action="store_true")
    runner.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve(strict=True)
        marker = root / MARKER
        settings = args.settings
        if exists(marker):
            stored = absolute(read_file(marker, private=True).decode().strip())
            if settings is not None and settings.resolve() != stored:
                raise ConfigError("Settings differ from the remote-only inventory configuration")
            settings = stored
        if settings is None:
            raise ConfigError("Specify --settings with an independent bootstrap settings file")
        if settings.is_symlink():
            raise ConfigError("Unsafe bootstrap settings file")
        settings = settings.resolve(strict=True)
        if settings.is_relative_to(root):
            raise ConfigError("Keep bootstrap settings outside the checkout")
        with os.fdopen(os.open(settings, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ConfigError("Unsafe bootstrap settings file")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return dispatch(args, root, marker, settings, Repository(settings, root))
    except ConfigError as error:
        print(f"Configuration backup: {error}", file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, configparser.Error, subprocess.SubprocessError, tarfile.TarError):
        print("Configuration backup failed; check files, credentials and prerequisites privately.", file=sys.stderr)
    return 1


def dispatch(args, root, marker, settings, repository):
    """Execute a selected action under the controller-local profile lock."""
    if args.action == "init":
        repository.initialize()
    elif args.action == "backup":
        if exists(marker):
            raise ConfigError("Use run --publish for remote-only inventory")
        # Coordinate with the vault editor without creating an extra lock file.
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
            files = collect(root)
        finally:
            os.close(descriptor)
        repository.publish(files, repository.latest())
    elif args.action == "restore":
        if exists(marker):
            raise ConfigError("Use a separate fresh checkout to restore a local copy")
        restore(root, repository.download(args.revision or repository.latest()))
    elif args.action == "versions":
        print("\n".join(repository.revisions()))
    elif args.action == "remote-only":
        clean_checkout(root)
        repository.download(repository.latest())
        if not exists(marker):
            write_new(marker, (str(settings) + "\n").encode())
    elif args.action == "run":
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not exists(marker) or not command:
            raise ConfigError("Remote-only mode and an explicit command are required")
        return remote_run(root, repository, command, args.publish)
    else:
        timer(root, settings, repository.profile, args.action == "enable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
