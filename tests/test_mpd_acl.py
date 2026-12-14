"""Exercise the Linux ACL implementation on isolated synthetic files."""

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import mpd_acl as acl


def test_acl_preserves_unrelated_effective_permissions():
    entries = acl.base_acl(0o750)
    updated = acl.grant(entries, 10001, 5)
    assert updated[acl.USER, 10001] == 5
    assert updated[acl.MASK, acl.UNDEFINED] == 5
    assert all(updated[key] == value for key, value in entries.items())
    masked = dict(updated)
    masked[acl.USER, 10002] = 7
    with pytest.raises(ValueError, match="another principal"):
        acl.grant(masked, 10001, 7)
    info = SimpleNamespace(st_uid=10000, st_gid=10003)
    assert acl.effective_access(masked, info, 10002, []) == 5


@pytest.fixture(name="isolated_library_parent")
def _isolated_library_parent():
    """Keep ancestor permission changes inside an explicit disposable directory."""
    # Do not use a caller-supplied pytest basetemp that could live inside a home.
    assert os.stat("/tmp").st_mode & 0o001
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        yield Path(directory)


def test_acl_reconciliation_is_read_only_until_apply_and_preserves_links(isolated_library_parent):
    tmp_path = isolated_library_parent
    uid = os.getuid() + 10001
    groups = []
    parent = tmp_path / "private"
    library = parent / "Music"
    album = library / "album"
    album.mkdir(parents=True)
    parent.chmod(0o750)
    album.chmod(0o755)
    song = album / "test.webm"
    song.write_bytes(b"music")
    song.chmod(0o600)
    outside = tmp_path / "outside"
    outside.write_bytes(b"private")
    outside.chmod(0o600)
    (album / "outside-link").symlink_to(outside)
    assert acl.reconcile_library(str(library), uid, groups)
    assert acl.read_acl(str(song), acl.ACCESS) is None
    assert acl.read_acl(str(parent), acl.ACCESS) is None
    assert acl.reconcile_library(str(library), uid, groups, apply=True)
    assert not acl.reconcile_library(str(library), uid, groups)
    assert not acl.reconcile_library(str(library), uid, groups, apply=True)
    assert acl.read_acl(str(song), acl.ACCESS)[acl.USER, uid] == 4
    assert acl.read_acl(str(parent), acl.ACCESS)[acl.USER, uid] == 1
    assert acl.read_acl(str(parent), acl.DEFAULT) is None
    assert acl.read_acl(str(outside), acl.ACCESS) is None
    assert song.read_bytes() == b"music"
    new_song = album / "new.webm"
    new_song.write_bytes(b"new")
    new_acl = acl.read_acl(str(new_song), acl.ACCESS)
    assert new_acl[acl.USER, uid] & 4
    assert new_acl[acl.GROUP_OBJ, acl.UNDEFINED] == 0
    assert new_acl[acl.OTHER, acl.UNDEFINED] == 0
    assert not acl.reconcile_library(str(library), uid, groups)


def test_acl_rejects_symlink_root_and_hardlink_requiring_access(isolated_library_parent):
    tmp_path = isolated_library_parent
    uid = os.getuid() + 10001
    library = tmp_path / "music"
    library.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(library, target_is_directory=True)
    with pytest.raises(OSError):
        acl.reconcile_library(str(alias), uid, [])
    outside = tmp_path / "outside"
    outside.write_bytes(b"private")
    outside.chmod(0o600)
    (library / "shared").hardlink_to(outside)
    with pytest.raises(ValueError, match="multiply linked"):
        acl.reconcile_library(str(library), uid, [])
    assert acl.read_acl(str(outside), acl.ACCESS) is None
