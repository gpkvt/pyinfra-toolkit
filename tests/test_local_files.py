"""Test shared file and mount safety for operational reports."""

from pathlib import Path

import pytest

from helpers import local_files


def test_deep_local_mount_policy_refuses_network_and_nested_mounts():
    mount = "1 0 8:1 / / rw - ext4 /dev/example rw\n"
    assert local_files.local_tree_allowed(Path("/srv/music"), mount)
    assert not local_files.local_tree_allowed(Path("/srv/music"), mount + "2 1 0:42 / /srv/music rw - nfs remote:/music rw\n")
    assert not local_files.local_tree_allowed(Path("/srv/music"), mount + "2 1 8:2 / /srv/music/nested rw - ext4 /dev/other rw\n")
    assert not local_files.local_tree_allowed(Path("/"), mount)


def test_private_metadata_never_reads_contents(tmp_path, monkeypatch):
    path = tmp_path / "private"
    path.write_text("synthetic-private-fixture-872", encoding="utf-8")
    path.chmod(0o600)
    monkeypatch.setattr(Path, "read_bytes", lambda *_args: pytest.fail("Must not read private contents"))
    assert local_files.private_metadata(path, 0o600)
    path.chmod(0o644)
    assert not local_files.private_metadata(path, 0o600)
    path.unlink()
    assert not local_files.private_metadata(path, 0o600)


def test_regular_bytes_refuses_symlink(tmp_path):
    path = tmp_path / "file"
    path.write_bytes(b"fixture")
    assert local_files.regular_bytes(path) == b"fixture"
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        local_files.regular_bytes(link)
    assert local_files.regular_bytes(tmp_path / "missing") is None
