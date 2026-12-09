"""Exercise the actual rclone configuration helper on disposable files."""

import grp
import os
from pathlib import Path
import subprocess
import sys

import pytest


HELPER = Path(__file__).resolve().parents[1] / "helpers/rclone_config.py"
PAYLOAD = "[custom]\ntype = protondrive\npassword = synthetic-private-token-941\n"


def run_config(path, mode):
    """Invoke the remote helper without accessing credentials or the network."""
    return subprocess.run(
        [sys.executable, str(HELPER), mode, str(path), "custom", grp.getgrgid(os.getgid()).gr_name],
        input=PAYLOAD if mode == "apply" else "", capture_output=True, text=True,
        check=False, timeout=10,
    )


@pytest.mark.parametrize("existing", [False, True])
def test_seed_preserves_existing_remotes_and_refreshed_tokens(tmp_path, existing):
    path = tmp_path / ".config/rclone/rclone.conf"
    original = "[other]\ntype = local\n# keep this comment\n"
    if existing:
        path.parent.mkdir(parents=True)
        path.write_text(original, encoding="utf-8")
    assert run_config(path, "status").stdout.strip() == "needed"
    assert path.exists() == existing
    result = run_config(path, "apply")
    assert result.returncode == 0
    assert "synthetic-private-token-941" not in result.stdout + result.stderr
    content = path.read_text(encoding="utf-8")
    assert PAYLOAD in content
    if existing:
        assert content.startswith(original)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    refreshed = content + "client_access_token = refreshed\n"
    path.write_text(refreshed, encoding="utf-8")
    assert run_config(path, "status").stdout.strip() == "current"
    before = path.stat().st_mtime_ns
    assert run_config(path, "apply").returncode == 0
    assert path.read_text(encoding="utf-8") == refreshed
    assert path.stat().st_mtime_ns == before


def test_conflicting_remote_is_not_overwritten(tmp_path):
    path = tmp_path / "rclone/rclone.conf"
    path.parent.mkdir()
    original = "[custom]\ntype = local\n"
    path.write_text(original, encoding="utf-8")
    assert run_config(path, "status").stdout.strip() == "invalid"
    assert run_config(path, "apply").returncode != 0
    assert path.read_text(encoding="utf-8") == original


def test_symlink_is_not_followed(tmp_path):
    path = tmp_path / "rclone/rclone.conf"
    path.parent.mkdir()
    target = tmp_path / "other"
    target.write_text("unchanged", encoding="utf-8")
    path.symlink_to(target)
    assert run_config(path, "status").stdout.strip() == "invalid"
    assert run_config(path, "apply").returncode != 0
    assert target.read_text(encoding="utf-8") == "unchanged"
