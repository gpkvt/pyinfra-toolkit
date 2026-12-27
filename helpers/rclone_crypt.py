"""Provision selected crypt remotes without contacting their backing storage."""
import base64
import configparser
import hmac
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

# Public compatibility key used by rclone's obscure.Reveal, NOT an encryption secret.
OBSCURE_KEY = "9c935b48730a554d6bfd7c63c886a92bd390198eb8128afbf4de162b8b95f638"
HEADER = b"RCLONE_ENCRYPT_V0:"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
TARGET = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9_-]*:|/)[A-Za-z0-9_. /-]*\Z")


def _normalize_crypt_remote(name, entry):
    """Validate and normalize one selected backing remote and encryption mode."""
    if not isinstance(name, str) or not NAME.fullmatch(name) or name == "DEFAULT":
        raise ValueError("Invalid crypt remote name")
    if not isinstance(entry, dict) or set(entry) - {"remote", "filename_encryption", "directory_name_encryption"}:
        raise ValueError("Invalid crypt remote definition")
    target = entry.get("remote")
    mode = entry.get("filename_encryption", "standard")
    directories = entry.get("directory_name_encryption", True)
    if not isinstance(target, str) or not TARGET.fullmatch(target) or ".." in target.split(":", 1)[-1].split("/"):
        raise ValueError("Invalid crypt backing target")
    if mode not in ("standard", "off", "obfuscate") or not isinstance(directories, bool):
        raise ValueError("Invalid crypt encryption options")
    return {"type": "crypt", "remote": target, "filename_encryption": mode,
            "directory_name_encryption": str(directories).lower()}


def _validate_crypt_options(settings):
    """Validate global encrypted config options and return normalized settings."""
    if not isinstance(settings, dict) or set(settings) - {"remotes", "encrypted", "program", "config_file"}:
        raise ValueError("Invalid rclone crypt settings")
    encrypted = settings.get("encrypted", False)
    program = settings.get("program", "/usr/bin/rclone")
    filename = settings.get("config_file", "rclone.conf")
    remotes = settings.get("remotes", {})
    if not isinstance(encrypted, bool) or not isinstance(program, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", program):
        raise ValueError("Invalid rclone crypt options")
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9_-]+\.conf", filename):
        raise ValueError("Invalid rclone configuration filename")
    if not isinstance(remotes, dict):
        raise ValueError("Invalid crypt remote mapping")
    return encrypted, program, filename, remotes


def normalize(settings):
    """Validate opt-in configuration; reject arbitrary backends or secret fields."""
    encrypted, program, filename, remotes = _validate_crypt_options(settings)
    result = {name: _normalize_crypt_remote(name, entry) for name, entry in remotes.items()}
    return {"remotes": result, "encrypted": encrypted, "program": program, "config_file": filename}


def credentials(settings, secrets):
    """Require vault-only raw passwords without printing any secret values."""
    if not isinstance(secrets, dict):
        raise ValueError("Invalid rclone crypt vault configuration")
    result = {}
    remotes = secrets.get("remotes", {})
    if not isinstance(remotes, dict):
        raise ValueError("Invalid rclone crypt vault remotes")
    for name in settings["remotes"]:
        entry = remotes.get(name)
        if not isinstance(entry, dict) or set(entry) - {"password", "password2"} or not entry.get("password"):
            raise ValueError("Missing or invalid crypt remote vault credentials")
        result[name] = entry
    master = secrets.get("config_password", "") if settings["encrypted"] else ""
    if settings["encrypted"] and not master:
        raise ValueError("Missing encrypted rclone configuration password")
    for value in [master] + [v for entry in result.values() for v in entry.values()]:
        if not isinstance(value, str) or any(c in value for c in "\x00\r\n") or value != value.strip():
            raise ValueError("Invalid rclone vault password")
    return result, master


def run(argv, data=b""):
    """Keep passwords and captured command output private."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RCLONE_", "_RCLONE_"))}
    return subprocess.run(argv, input=data, capture_output=True, check=True, env=env, timeout=60).stdout


def config_command(program, path, master, *args):
    """Feed the configuration password through the password command's stdin."""
    return run([program, "--config", str(path), "--ask-password=false", "--password-command", "/bin/cat",
                "config", *args], (master + "\n").encode())


def obscure(program, password):
    """Use rclone's own obscure operation with a private stdin."""
    value = run([program, "obscure", "-"], (password + "\n").encode()).decode().strip()
    if not matches(value, password):
        raise ValueError("Cannot verify obscured password")
    return value


def matches(encoded, password):
    """Compare randomized obscure values without including secrets in arguments."""
    raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    if len(raw) < 16:
        return False
    clear = run(["openssl", "enc", "-aes-256-ctr", "-d", "-K", OBSCURE_KEY, "-iv", raw[:16].hex()], raw[16:])
    return hmac.compare_digest(clear, password.encode())


def parse(raw):
    """Parse without interpolation, duplicate sections, or inherited defaults."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(raw.decode())
    if parser.defaults():
        raise ValueError("Unsupported rclone DEFAULT section")
    return {name: dict(parser[name]) for name in parser.sections()}


def definition_matches(actual, desired):
    """Compare selected non-secret crypt options using the deployment defaults."""
    defaults = {"filename_encryption": "standard", "directory_name_encryption": "true"}
    no_data = actual.get("no_data_encryption", "false")
    return (isinstance(no_data, str) and no_data.lower() in {"false", "0"}
            and all(actual.get(key, defaults.get(key)) == value for key, value in desired.items()))


def passwords_match(actual, desired):
    """Compare selected obscured credentials privately without rotating them."""
    for key in ("password", "password2"):
        stored, expected = actual.get(key, ""), desired.get(key, "")
        if not isinstance(stored, str) or (stored and not matches(stored, expected)) or (not stored and expected):
            return False
    return True


def validate_dependencies(current, desired):
    """Verify selected alias/crypt chains without contacting any backing remote."""
    available = {**current, **{n: v for n, v in desired.items() if n not in current}}
    for name in desired:
        seen = {name}
        target = desired[name]["remote"]
        while ":" in target:
            next_name = target.split(":", 1)[0]
            if next_name in seen or next_name not in available:
                raise ValueError("Missing or cyclic rclone backing remote")
            seen.add(next_name)
            entry = available[next_name]
            if entry.get("type") not in {"alias", "crypt"}:
                break
            target = entry.get("remote", "")


def additions(current, desired, secrets, program, apply):
    """Verify all selected definitions and credentials; only append missing sections."""
    validate_dependencies(current, desired)
    missing = []
    for name, entry in desired.items():
        password = secrets[name]
        if name in current:
            old = current[name]
            if not definition_matches(old, entry):
                raise ValueError("Existing crypt definition differs; manual migration required")
            if not passwords_match(old, password):
                raise ValueError("Existing crypt credentials differ; manual migration required")
            continue
        if apply:
            entry = {**entry, **{k: obscure(program, v) for k, v in password.items() if v}}
        missing.append((name, entry))
    return missing


def read_config(path):
    """Refuse links, unsafe ownership and writable-by-other-users files."""
    for parent in path.parents:
        if parent.is_symlink():
            raise ValueError("Unsafe rclone parent")
    if path.parent.exists():
        info = path.parent.stat()
        if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
            raise ValueError("Unsafe rclone directory")
    if not path.exists() and not path.is_symlink():
        return None
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Unsafe private rclone configuration")
    return path.read_bytes()


def atomic(path, before, after):
    """Do not overwrite a concurrent change; retain unrelated configuration bytes."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(after)
            handle.flush()
            os.fsync(handle.fileno())
            if read_config(path) != before:
                raise ValueError("Rclone configuration changed concurrently")
            if before is None:
                os.link(temporary, path)
            else:
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def append(raw, missing):
    """Append explicit allowlisted INI definitions without reformatting existing sections."""
    return raw + b"".join(("\n[" + n + "]\n" + "".join(f"{k} = {v}\n" for k, v in e.items())).encode()
                          for n, e in missing)


@dataclass(frozen=True)
class EncryptionUpdate:
    """All validated inputs for one encrypted Rclone config update."""

    path: Path
    before: bytes | None
    current: dict
    missing: dict
    program: str
    master: str


@dataclass(frozen=True)
class CryptAdditionPlan:
    """All validated inputs for one guarded addition-only config update."""

    path: Path
    before: bytes | None
    raw: str
    current: dict
    missing: dict
    desired: dict
    master: str


def encrypted_update(options):
    """Stage only in private memory-backed storage and verify the encrypted result."""
    if run(["findmnt", "-n", "-o", "FSTYPE", "--target", "/dev/shm"]).strip() != b"tmpfs":
        raise ValueError("Encrypted staging requires tmpfs")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as directory:
        stage = Path(directory) / "rclone.conf"
        stage.touch(mode=0o600)
        raw = options.before or b""
        stage.write_bytes(raw)
        if raw:
            config_command(options.program, stage, options.master, "encryption", "remove")
        clear = stage.read_bytes()
        if parse(clear) != options.current:
            raise ValueError("Cannot verify decrypted staging configuration")
        updated = append(clear, options.missing)
        expected = parse(updated)
        stage.write_bytes(updated)
        config_command(options.program, stage, options.master, "encryption", "set")
        encrypted = stage.read_bytes()
        if HEADER not in encrypted.splitlines() or json.loads(config_command(options.program, stage, options.master, "dump")) != expected:
            raise ValueError("Cannot verify encrypted staging configuration")
        atomic(options.path, options.before, encrypted)


def _current_config_state(path, desired, master):
    """Read and classify the existing config without changing its encryption mode."""
    before = read_config(path)
    raw = before or b""
    encrypted = HEADER in raw.splitlines()
    if raw and encrypted != desired["encrypted"]:
        raise ValueError("Configuration encryption state differs; manual migration required")
    current = json.loads(config_command(desired["program"], path, master, "dump")) if encrypted else parse(raw)
    return before, raw, current


def _apply_crypt_additions(plan):
    """Apply selected remote additions through encrypted staging or atomic plaintext replacement."""
    if not plan.missing:
        return
    if plan.desired["encrypted"]:
        encrypted_update(EncryptionUpdate(
            plan.path, plan.before, plan.current, plan.missing, plan.desired["program"], plan.master))
    else:
        atomic(plan.path, plan.before, append(plan.raw, plan.missing))


def reconcile(path, settings, secrets, apply=False):
    """Read-only plan or guarded atomic update."""
    desired = normalize(settings)
    passwords, master = credentials(desired, secrets)
    before, raw, current = _current_config_state(path, desired, master)
    missing = additions(current, desired["remotes"], passwords, desired["program"], apply)
    if apply:
        _apply_crypt_additions(CryptAdditionPlan(path, before, raw, current, missing, desired, master))
    return bool(missing)


def main():
    """Report status only, even when a subprocess returns private diagnostics."""
    try:
        mode, filename = sys.argv[1:]
        data = json.load(sys.stdin)
        if mode not in ("status", "apply"):
            raise ValueError("Invalid mode")
        print("needed" if reconcile(Path(filename), data["settings"], data["secrets"], mode == "apply") else "current")
    except (OSError, ValueError, KeyError, TypeError, configparser.Error, subprocess.SubprocessError):
        print("invalid")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
