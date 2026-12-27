"""Exercise the Linux ACL implementation on isolated synthetic files."""

from dataclasses import dataclass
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
    widened = acl.grant(masked, 10001, 7)
    info = SimpleNamespace(st_uid=10000, st_gid=10003)
    assert acl.effective_access(masked, info, 10002, []) == 5
    assert acl.effective_access(widened, info, 10002, []) == 5
    assert widened[acl.USER, 10001] == 7
    assert masked[acl.USER, 10002] == 7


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


def test_mask_expansion_preserves_effective_permissions_for_every_mask():
    info = SimpleNamespace(st_uid=10000, st_gid=10003)
    for mask in range(8):
        for raw in range(8):
            for needed in (1, 4, 5):
                entries = acl.base_acl(0o750)
                entries[acl.MASK, acl.UNDEFINED] = mask
                entries[acl.GROUP_OBJ, acl.UNDEFINED] = raw
                entries[acl.USER, 10001] = 7
                entries[acl.USER, 10002] = raw
                entries[acl.GROUP, 10004] = raw
                effective = acl.effective_access(entries, info, 10001, [])
                updated = acl.grant(entries, 10001, needed | effective)
                assert acl.effective_access(updated, info, 10001, []) == needed | effective
                for uid, groups in ((10000, []), (10002, []), (10005, [10003]), (10005, [10004]),
                                    (10005, [10003, 10004]), (10005, [])):
                    assert acl.effective_access(updated, info, uid, groups) == acl.effective_access(entries, info, uid, groups)
                assert acl.grant(updated, 10001, needed | effective) == updated


@dataclass
class MpdAclTestContext:
    uid: int
    other: int
    group: int
    library: Path
    song: Path
    entries: dict
    paths: list
    before: dict


def _assert_masked_acl_paths(context):
    """Check dry-run, applied access masks and preserved unrelated ACL entries."""
    assert acl.reconcile_library(str(context.library), context.uid, [])
    assert all(os.getxattr(path, attribute) == raw for (path, attribute), raw in context.before.items())
    assert acl.reconcile_library(str(context.library), context.uid, [], apply=True)
    for path, attribute, needed in context.paths:
        actual = acl.read_acl(path, attribute)
        assert actual[acl.USER, context.uid] & actual[acl.MASK, acl.UNDEFINED] == needed
        for key in ((acl.USER, context.other), (acl.GROUP, context.group), (acl.GROUP_OBJ, acl.UNDEFINED)):
            assert actual[key] & actual[acl.MASK, acl.UNDEFINED] == 0
            assert actual[key] == 7 & ~needed
        assert actual[acl.OWNER, acl.UNDEFINED] == context.entries[acl.OWNER, acl.UNDEFINED]
        assert actual[acl.OTHER, acl.UNDEFINED] == context.entries[acl.OTHER, acl.UNDEFINED]


def _assert_new_file_inherits_acl(context):
    """Check default ACL inheritance and the final unchanged-state no-op."""
    inherited = context.library / "new-song"
    inherited.write_bytes(b"new")
    new_acl = acl.read_acl(inherited, acl.ACCESS)
    assert new_acl[acl.USER, context.uid] & new_acl[acl.MASK, acl.UNDEFINED] == 4
    assert all(new_acl[key] & new_acl[acl.MASK, acl.UNDEFINED] == 0
               for key in ((acl.USER, context.other), (acl.GROUP, context.group), (acl.GROUP_OBJ, acl.UNDEFINED)))
    assert not acl.reconcile_library(str(context.library), context.uid, [], apply=True)
    assert context.song.read_bytes() == b"music"


def test_reconcile_masked_access_and_default_acls(isolated_library_parent):
    """Grant required effective access while retaining masked bits and defaults."""
    uid, other, group = os.getuid() + 10001, os.getuid() + 10002, os.getuid() + 10003
    library = isolated_library_parent / "music"
    library.mkdir()
    song = library / "song"
    song.write_bytes(b"music")
    entries = acl.base_acl(0o770)
    entries[acl.MASK, acl.UNDEFINED] = 0
    entries[acl.USER, other] = 7
    entries[acl.GROUP, group] = 7
    for path, attribute in ((library, acl.ACCESS), (library, acl.DEFAULT), (song, acl.ACCESS)):
        os.setxattr(path, attribute, acl.encode_acl(entries))
    paths = [(library, acl.ACCESS, 5), (library, acl.DEFAULT, 5), (song, acl.ACCESS, 4)]
    before = {(path, attribute): os.getxattr(path, attribute) for path, attribute, _ in paths}
    context = MpdAclTestContext(uid, other, group, library, song, entries, paths, before)
    _assert_masked_acl_paths(context)
    _assert_new_file_inherits_acl(context)


"""Exercise the Linux ACL implementation on isolated synthetic files."""

from dataclasses import dataclass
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
    widened = acl.grant(masked, 10001, 7)
    info = SimpleNamespace(st_uid=10000, st_gid=10003)
    assert acl.effective_access(masked, info, 10002, []) == 5
    assert acl.effective_access(widened, info, 10002, []) == 5
    assert widened[acl.USER, 10001] == 7
    assert masked[acl.USER, 10002] == 7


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


def test_mask_expansion_preserves_effective_permissions_for_every_mask():
    info = SimpleNamespace(st_uid=10000, st_gid=10003)
    for mask in range(8):
        for raw in range(8):
            for needed in (1, 4, 5):
                entries = acl.base_acl(0o750)
                entries[acl.MASK, acl.UNDEFINED] = mask
                entries[acl.GROUP_OBJ, acl.UNDEFINED] = raw
                entries[acl.USER, 10001] = 7
                entries[acl.USER, 10002] = raw
                entries[acl.GROUP, 10004] = raw
                effective = acl.effective_access(entries, info, 10001, [])
                updated = acl.grant(entries, 10001, needed | effective)
                assert acl.effective_access(updated, info, 10001, []) == needed | effective
                for uid, groups in ((10000, []), (10002, []), (10005, [10003]), (10005, [10004]),
                                    (10005, [10003, 10004]), (10005, [])):
                    assert acl.effective_access(updated, info, uid, groups) == acl.effective_access(entries, info, uid, groups)
                assert acl.grant(updated, 10001, needed | effective) == updated


def test_reconcile_masked_access_and_default_acls(isolated_library_parent):
    uid = os.getuid() + 10001
    other = uid + 1
    group = uid + 2
    library = isolated_library_parent / "music"
    library.mkdir()
    song = library / "song"
    song.write_bytes(b"music")
    entries = acl.base_acl(0o770)
    entries[acl.MASK, acl.UNDEFINED] = 0
    entries[acl.USER, other] = 7
    entries[acl.GROUP, group] = 7
    os.setxattr(library, acl.ACCESS, acl.encode_acl(entries))
    os.setxattr(library, acl.DEFAULT, acl.encode_acl(entries))
    os.setxattr(song, acl.ACCESS, acl.encode_acl(entries))
    paths = [(library, acl.ACCESS, 5), (library, acl.DEFAULT, 5), (song, acl.ACCESS, 4)]
    before = {(path, attribute): os.getxattr(path, attribute) for path, attribute, _ in paths}
    assert acl.reconcile_library(str(library), uid, [])
    assert all(os.getxattr(path, attribute) == raw for (path, attribute), raw in before.items())
    assert acl.reconcile_library(str(library), uid, [], apply=True)
    for path, attribute, needed in paths:
        actual = acl.read_acl(path, attribute)
        assert actual[acl.USER, uid] & actual[acl.MASK, acl.UNDEFINED] == needed
        for key in ((acl.USER, other), (acl.GROUP, group), (acl.GROUP_OBJ, acl.UNDEFINED)):
            assert actual[key] & actual[acl.MASK, acl.UNDEFINED] == 0
            # Retain masked bits that would remain masked even after widening.
            assert actual[key] == 7 & ~needed
        assert actual[acl.OWNER, acl.UNDEFINED] == entries[acl.OWNER, acl.UNDEFINED]
        assert actual[acl.OTHER, acl.UNDEFINED] == entries[acl.OTHER, acl.UNDEFINED]
    inherited = library / "new-song"
    inherited.write_bytes(b"new")
    new_acl = acl.read_acl(inherited, acl.ACCESS)
    assert new_acl[acl.USER, uid] & new_acl[acl.MASK, acl.UNDEFINED] == 4
    assert all(new_acl[key] & new_acl[acl.MASK, acl.UNDEFINED] == 0
               for key in ((acl.USER, other), (acl.GROUP, group), (acl.GROUP_OBJ, acl.UNDEFINED)))
    assert not acl.reconcile_library(str(library), uid, [], apply=True)
    assert song.read_bytes() == b"music"
