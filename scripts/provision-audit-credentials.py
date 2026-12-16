#!/usr/bin/env python3
"""Provision a machine-encrypted audit credential from an authorized JSON pipe."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from sync_common import repository_root
from audit_system import CREDENTIAL_NAME, MAX_CREDENTIAL_BYTES, SYSTEM_PATH, decrypt_credentials, trusted_path
from helpers.config_drift import UNKNOWN, declarations
from helpers.vault_config import select_host_secrets


KEYS = ("crypttab_secrets", "rclone_crypt_secrets", "wireguard", "backup_secrets", "notification_secrets", "docker")


def selected_document(document, paths):
    """Use only the configured host's credential families required by drift checks."""
    hostname = declarations(paths).get("hostname") or socket.gethostname()
    if hostname is UNKNOWN or not isinstance(hostname, str):
        raise ValueError("Cannot resolve audit credential host")
    selected = select_host_secrets(document, hostname, "@local")
    return {key: selected[key] for key in KEYS if key in selected}


def provision(path, document, write=False):
    """Check existing encrypted data privately; replace only after successful encryption."""
    path = path.absolute()
    trusted_path(path.parent)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Unsafe credential destination")
    original = path.read_bytes() if path.exists() else None
    if original is not None and decrypt_credentials(path) == document:
        return "current"
    if not write:
        return "needed"
    payload = json.dumps(document, sort_keys=True).encode("utf-8")
    if len(payload) > MAX_CREDENTIAL_BYTES:
        raise ValueError("Oversized audit credential")
    result = subprocess.run(
        ["/usr/bin/systemd-creds", "encrypt", "--with-key=host", "--name=" + CREDENTIAL_NAME, "-", "-"],
        input=payload, capture_output=True, check=True, timeout=30,
        env={"PATH": SYSTEM_PATH, "LC_ALL": "C"},
    )
    if not result.stdout or len(result.stdout) > MAX_CREDENTIAL_BYTES:
        raise ValueError("Invalid encrypted credential")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".audit-credential-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(result.stdout)
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink() or (path.read_bytes() if path.exists() else None) != original:
            raise ValueError("Credential destination changed")
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return "updated"


def main(argv=None):
    """Do not prompt, print credential material, or write plaintext files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", action="append", type=Path, help="Reviewed root-owned inventory; repeat as needed")
    parser.add_argument("--output", type=Path, required=True, help="Root-owned encrypted credential destination")
    parser.add_argument("--write", action="store_true", help="Encrypt or rotate the credential; default is read-only preview")
    args = parser.parse_args(argv)
    if os.geteuid() != 0 or sys.stdin.isatty():
        parser.exit(1, "Credential provisioning requires root and an authorized JSON pipe.\n")
    try:
        root = trusted_path(repository_root())
        paths = args.inventory or [path for name in ("@local.py", "workstation.py")
                                   if (path := root / "group_data" / name).is_file()]
        paths = [trusted_path(path) for path in paths]
        if not paths:
            raise ValueError("No inventory")
        raw = sys.stdin.buffer.read(MAX_CREDENTIAL_BYTES + 1)
        if len(raw) > MAX_CREDENTIAL_BYTES:
            raise ValueError("Oversized credential input")
        document = selected_document(json.loads(raw), paths)
        if not document:
            raise ValueError("No supported credential families in the input")
        status = provision(args.output, document, write=args.write)
    except (OSError, ValueError, TypeError, KeyError, SyntaxError, subprocess.SubprocessError):
        parser.exit(1, "Audit credential provisioning failed; no plaintext was printed.\n")
    print("Audit credential: " + status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
