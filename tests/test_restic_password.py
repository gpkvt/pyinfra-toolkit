"""Behavioral tests for private Restic password provisioning."""

import grp
import os
from pathlib import Path
import subprocess
import sys


HELPER = Path(__file__).resolve().parents[1] / "helpers/restic_password.py"
PASSWORD = "synthetic-secret-9517\n"


def run_password(path, mode, password=PASSWORD):
    """Run the actual helper against disposable files."""
    return subprocess.run(
        [sys.executable, str(HELPER), mode, str(path), grp.getgrgid(os.getgid()).gr_name],
        input=password, capture_output=True, text=True, check=False, timeout=10,
    )


def test_create_and_noop(tmp_path):
    path = tmp_path / ".config/pyinfra-restic/password"
    assert run_password(path, "status").stdout.strip() == "needed"
    assert not path.parent.exists()
    result = run_password(path, "apply")
    assert result.returncode == 0
    assert PASSWORD.strip() not in result.stdout + result.stderr
    assert path.read_text(encoding="utf-8") == PASSWORD
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.stat().st_mtime_ns
    assert run_password(path, "status").stdout.strip() == "current"
    assert run_password(path, "apply").returncode == 0
    assert path.stat().st_mtime_ns == before


def test_conflicting_password_preserved(tmp_path):
    path = tmp_path / "pyinfra-restic/password"
    assert run_password(path, "apply").returncode == 0
    assert run_password(path, "status", "different\n").stdout.strip() == "mismatch"
    assert run_password(path, "apply", "different\n").returncode != 0
    assert path.read_text(encoding="utf-8") == PASSWORD


def test_permissions_repaired_without_rewrite(tmp_path):
    path = tmp_path / "pyinfra-restic/password"
    assert run_password(path, "apply").returncode == 0
    path.chmod(0o644)
    before = path.stat().st_mtime_ns
    assert run_password(path, "status").stdout.strip() == "needed"
    assert run_password(path, "apply").returncode == 0
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.stat().st_mtime_ns == before


def test_symlink_refused(tmp_path):
    path = tmp_path / "pyinfra-restic/password"
    path.parent.mkdir()
    target = tmp_path / "other"
    target.write_text(PASSWORD, encoding="utf-8")
    path.symlink_to(target)
    assert run_password(path, "status").stdout.strip() == "invalid"
    assert run_password(path, "apply").returncode != 0
    assert target.read_text(encoding="utf-8") == PASSWORD


def test_automatic_password_generation_is_private_and_idempotent(tmp_path):
    path = tmp_path / ".config/pyinfra-restic/password"
    assert run_password(path, "auto-status", "").stdout.strip() == "needed"
    assert not path.parent.exists()
    result = run_password(path, "auto-apply", "")
    assert result.returncode == 0
    generated = path.read_text(encoding="utf-8")
    assert len(generated.strip()) >= 64
    assert generated.strip() not in result.stdout + result.stderr
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.stat().st_mtime_ns
    assert run_password(path, "auto-status", "").stdout.strip() == "current"
    assert run_password(path, "auto-apply", "").returncode == 0
    assert path.read_text(encoding="utf-8") == generated
    assert path.stat().st_mtime_ns == before


def test_automatic_password_preserves_existing_manual_password(tmp_path):
    path = tmp_path / "pyinfra-restic/password"
    assert run_password(path, "apply").returncode == 0
    assert run_password(path, "auto-apply", "").returncode == 0
    assert path.read_text(encoding="utf-8") == PASSWORD
