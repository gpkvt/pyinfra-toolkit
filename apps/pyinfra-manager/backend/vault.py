"""Private stdin/stdout protocol for the integrated symmetric GPG vault editor."""
from contextlib import contextmanager
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shlex
import stat
import sys
import tempfile


class VaultError(Exception):
    """Fixed diagnostic that never contains decrypted data."""


def parse_document(raw):
    """Accept JSON objects without duplicate keys or nonfinite numbers."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise VaultError("Duplicate JSON key")
            result[key] = value
        return result

    def invalid(_value):
        raise VaultError("Invalid JSON number")

    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
        json.dumps(value, allow_nan=False)
    except (ValueError, UnicodeError, RecursionError):
        raise VaultError("Invalid vault JSON") from None
    if not isinstance(value, dict):
        raise VaultError("Vault must be a JSON object")
    return value


def ciphertext(root):
    """Read existing encrypted data only; refuse plaintext and unsafe paths."""
    path = root / "secrets.json.gpg"
    plain = root / "secrets.json"
    if plain.exists() or plain.is_symlink() or path.is_symlink():
        raise VaultError("Resolve plaintext or symlinked vault files first")
    if not path.is_file():
        raise VaultError("Encrypted vault not found")
    return path.read_bytes()


def crypt(data, password, encrypt=False):
    """Use a private pipe for the password and another for document bytes."""
    if not isinstance(password, str) or not password or any(c in password for c in "\r\n\0"):
        raise VaultError("Enter a nonempty single-line passphrase")
    encoded = password.encode("utf-8")
    if len(encoded) > 1024:
        raise VaultError("Passphrase too long")
    read_fd, write_fd = os.pipe()
    try:
        os.write(write_fd, encoded + b"\n")
        os.close(write_fd)
        write_fd = None
        command = ["gpg", "--no-options", "--batch", "--quiet", "--no-tty",
                   "--pinentry-mode", "loopback", "--no-symkey-cache",
                   "--passphrase-fd", str(read_fd), "--output", "-"]
        command += ["--symmetric", "--armor", "--cipher-algo", "AES256"] if encrypt else ["--decrypt"]
        result = subprocess.run(command, input=data, capture_output=True,
                                pass_fds=(read_fd,), timeout=90, check=False)
        if result.returncode or not result.stdout:
            raise VaultError("GPG encryption or decryption failed")
        return result.stdout
    except (OSError, subprocess.TimeoutExpired):
        raise VaultError("GPG unavailable or timed out") from None
    finally:
        os.close(read_fd)
        if write_fd is not None:
            os.close(write_fd)


def revision(data):
    """Identify the exact encrypted bytes without exposing their contents."""
    return hashlib.sha256(data).hexdigest()


def unlock(root, password):
    """Return a validated document over the private application pipe."""
    data = ciphertext(root)
    document = parse_document(crypt(data, password))
    return {"document": document, "revision": revision(data)}


@contextmanager
def vault_writer(root):
    """Serialize cooperating writers using the project directory inode."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise VaultError("Another vault writer is active; retry after it closes") from None
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def save(root, password, expected, document):
    """Validate and save under the shared writer lock."""
    with vault_writer(root):
        return save_locked(root, password, expected, document)


def save_locked(root, password, expected, document):
    """Verify password and revision, then publish only verified ciphertext."""
    old = ciphertext(root)
    if revision(old) != expected:
        raise VaultError("Vault changed externally; unlock again")
    original = parse_document(crypt(old, password))
    desired = parse_document(document)
    if json.dumps(original, sort_keys=True) == json.dumps(desired, sort_keys=True):
        return {"changed": False, "revision": expected}
    raw = json.dumps(desired, indent=2, allow_nan=False).encode("utf-8") + b"\n"
    encrypted = crypt(raw, password, encrypt=True)
    if crypt(encrypted, password) != raw:
        raise VaultError("Encrypted vault verification failed")
    fd, temporary = tempfile.mkstemp(prefix=".vault-", dir=root)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encrypted)
            stream.flush()
            os.fsync(stream.fileno())
        if ciphertext(root) != old:
            raise VaultError("Vault changed externally; unlock again")
        os.replace(temporary, root / "secrets.json.gpg")
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"changed": True, "revision": revision(encrypted)}


def create_vault(root, password, document):
    """Publish a new verified encrypted file under the shared writer lock."""
    with vault_writer(root):
        return create_vault_locked(root, password, document)


def create_vault_locked(root, password, document):
    """Never replace an existing vault or coexist with a plaintext vault."""
    target = root / "secrets.json.gpg"
    plain = root / "secrets.json"
    if plain.exists() or plain.is_symlink() or target.exists() or target.is_symlink():
        raise VaultError("Vault or plaintext file already exists")
    desired = parse_document(document)
    raw = json.dumps(desired, indent=2, allow_nan=False).encode("utf-8") + b"\n"
    encrypted = crypt(raw, password, encrypt=True)
    if crypt(encrypted, password) != raw:
        raise VaultError("Encrypted vault verification failed")
    fd, temporary = tempfile.mkstemp(prefix=".vault-", dir=root)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encrypted)
            stream.flush()
            os.fsync(stream.fileno())
        if plain.exists() or plain.is_symlink():
            raise VaultError("Plaintext file already exists")
        try:
            os.link(temporary, target)
        except FileExistsError:
            raise VaultError("Vault already exists") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"changed": True, "revision": revision(encrypted)}


def private_runtime():
    """Never place temporary plaintext in a relative, shared or redirected path."""
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    if not runtime.is_absolute() or not runtime.is_dir() or runtime.resolve() != runtime:
        raise VaultError("A private user runtime directory is required for external editing")
    info = runtime.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise VaultError("A private user runtime directory is required for external editing")
    return runtime


def external_editor(root, create=False):
    """Run an explicitly requested terminal edit without project helper scripts."""
    runtime = private_runtime()
    editor = shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano")
    if not editor:
        raise VaultError("No external editor configured")
    password = getpass.getpass("GPG passphrase: ")
    if create:
        if password != getpass.getpass("Confirm GPG passphrase: "):
            raise VaultError("Passphrases do not match")
        document = {}
        expected = None
    else:
        opened = unlock(root, password)
        document = opened["document"]
        expected = opened["revision"]
    with tempfile.TemporaryDirectory(prefix="pyinfra-vault-", dir=runtime) as directory:
        path = Path(directory) / "secrets.json"
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                       "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2)
            stream.write("\n")
        if subprocess.run([*editor, str(path)], check=False).returncode:
            raise VaultError("External editor failed; vault unchanged")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise VaultError("External editor returned an unsafe file")
            edited = stream.read()
        if create:
            result = create_vault(root, password, edited)
        else:
            result = save(root, password, expected, edited)
    print("Encrypted vault saved." if result["changed"] else "Encrypted vault unchanged.")
    return result


def main():
    """Only explicit private protocol calls decrypt; never echo exceptions."""
    external = len(sys.argv) > 2 and sys.argv[2] in ("edit", "create")
    try:
        root = Path(sys.argv[1]).resolve(strict=True)
        if external:
            external_editor(root, create=sys.argv[2] == "create")
            return 0
        request = json.load(sys.stdin)
        if request["action"] == "unlock":
            result = unlock(root, request["password"])
        elif request["action"] == "save":
            result = save(root, request["password"], request["revision"], request["document"])
        else:
            raise VaultError("Unsupported vault action")
        print(json.dumps(result, allow_nan=False))
    except VaultError as error:
        if external:
            print(str(error), file=sys.stderr)
            return 1
        print(json.dumps({"error": str(error)}))
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        if external:
            print("Vault request failed", file=sys.stderr)
            return 1
        print(json.dumps({"error": "Vault request failed"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
