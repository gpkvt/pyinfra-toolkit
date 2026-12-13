"""Behavioral tests for private Restic password provisioning."""

import grp
import os
from pathlib import Path
import subprocess
import sys

import pytest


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


def test_manual_password_missing_is_read_only(tmp_path):
    path = tmp_path / ".config/pyinfra-restic/password"
    assert run_password(path, "manual-status", "").stdout.strip() == "missing"
    assert run_password(path, "manual-apply", "").returncode != 0
    assert not path.parent.exists()


def test_manual_password_preserved(tmp_path):
    path = tmp_path / "pyinfra-restic/password"
    assert run_password(path, "apply").returncode == 0
    assert run_password(path, "manual-status", "").stdout.strip() == "current"
    assert run_password(path, "manual-apply", "").returncode == 0
    assert path.read_text(encoding="utf-8") == PASSWORD


@pytest.mark.parametrize("invalid", [
    "", "\n", " \t\n", "synthetic-no-newline", "synthetic\nextra\n",
    "synthetic\r\n", "synthetic\0\n",
], ids=["empty", "blank", "whitespace", "no-newline", "multiline", "carriage-return", "nul"])
def test_invalid_password_is_rejected_without_mutation(tmp_path, invalid):
    path = tmp_path / "pyinfra-restic/password"
    assert run_password(path, "status", invalid).stdout.strip() == "invalid"
    assert run_password(path, "apply", invalid).returncode != 0
    assert not path.parent.exists()
    assert run_password(path, "apply").returncode == 0
    before = path.stat().st_mtime_ns
    result = run_password(path, "apply", invalid)
    assert result.returncode != 0
    assert PASSWORD.strip() not in result.stdout + result.stderr
    assert path.read_text(encoding="utf-8") == PASSWORD
    assert path.stat().st_mtime_ns == before
