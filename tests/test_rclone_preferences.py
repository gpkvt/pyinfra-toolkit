"""Verify non-secret remote definitions without accessing remote storage."""

import pytest

from helpers.portable_preferences import discover_rclone, merge_rclone, normalize, reconcile


def test_rclone_merge_preserves_authentication(tmp_path):
    path = tmp_path / "rclone.conf"
    original = "[cloud]\ntype = webdav\nurl = https://example.test/dav\nuser = example\npass = SYNTHETIC_ABC123\n"
    path.write_text(original, encoding="utf-8")
    path.chmod(0o600)
    wanted = {"archive": {"type": "alias", "remote": "/mnt/archive"},
              "cloud": {"type": "webdav", "url": "https://example.test/dav"}}
    assert reconcile(path, "rclone", wanted)
    assert path.read_text(encoding="utf-8") == original
    assert reconcile(path, "rclone", wanted, apply=True)
    content = path.read_text(encoding="utf-8")
    assert original in content
    assert discover_rclone(content) == {"archive": wanted["archive"], "cloud": {
        "type": "webdav", "url": "https://example.test/dav", "user": "example"}}
    assert "SYNTHETIC_ABC123" not in str(discover_rclone(content))
    assert not reconcile(path, "rclone", wanted, apply=True)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("entry", [{"type": "webdav", "url": "https://elsewhere.test"},
                                    {"type": "sftp"}, {"type": "webdav", "pass": "SYNTHETIC_ABC123"}])
def test_authenticated_mismatch(entry):
    original = "[cloud]\ntype=webdav\nurl=https://example.test\npass=SYNTHETIC_ABC123\n"
    with pytest.raises(ValueError) as error:
        merge_rclone(original, {"cloud": entry})
    assert "SYNTHETIC_ABC123" not in str(error.value)


def test_new_remote_private(tmp_path):
    path = tmp_path / "rclone/rclone.conf"
    assert reconcile(path, "rclone", {"local": {"type": "local"}}, apply=True)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert not reconcile(path, "rclone", {"local": {"type": "local"}}, apply=True)


@pytest.mark.parametrize("url", ["http://example.test", "https://user:pass@example.test", "https://example.test/?token=secret"])
def test_invalid_urls(url):
    with pytest.raises(ValueError):
        normalize({"rclone": {"test": {"type": "webdav", "url": url}}})
