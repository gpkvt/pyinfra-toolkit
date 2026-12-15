"""Verify private Borgmatic configuration migration on disposable files."""

import json
from pathlib import Path
import stat
from types import SimpleNamespace

import pytest

from helpers import borgmatic_config, storage_drift

ROOT = Path(__file__).resolve().parents[1]
SECRET = "synthetic-borgmatic-secret-821"


def make_request(password=SECRET, **overrides):
    source = (ROOT / "templates/workstation/borgmatic.yml.j2").read_text(encoding="utf-8")
    values = borgmatic_config.settings({"repository": "/srv/archive", **overrides}, "/home/tester", {})
    return json.loads(borgmatic_config.payload(source, values, password))


def test_status_is_read_only_and_apply_is_idempotent(tmp_path):
    path = tmp_path / "borgmatic/config.yaml"
    desired = make_request()
    assert borgmatic_config.plan(path, desired)[0] == "needed"
    assert not path.parent.exists()
    borgmatic_config.apply(path, desired)
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert borgmatic_config.plan(path, desired)[0] == "current"
    borgmatic_config.apply(path, desired)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert borgmatic_config.plan(path, make_request("different-private-fixture"))[0] == "mismatch"
    with pytest.raises(ValueError) as error:
        borgmatic_config.apply(path, make_request("different-private-fixture"))
    assert SECRET not in str(error.value)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_migrate_only_matching_legacy_policy(tmp_path):
    path = tmp_path / "config.yaml"
    desired = make_request()
    old = desired["legacy"] + "\nencryption_passphrase: " + json.dumps(SECRET) + "\n"
    path.write_text(old, encoding="utf-8")
    path.chmod(0o600)
    assert borgmatic_config.plan(path, desired)[0] == "needed"
    assert borgmatic_config.plan(path, make_request(keep_daily=12))[0] == "unmanaged"
    borgmatic_config.apply(path, desired)
    assert borgmatic_config.plan(path, desired)[0] == "current"
    updated = make_request(keep_daily=12)
    borgmatic_config.apply(path, updated)
    assert borgmatic_config.plan(path, updated)[0] == "current"


def test_reject_unsafe_and_foreign_paths(tmp_path):
    target = tmp_path / "target"
    target.write_text("unrelated", encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.symlink_to(target)
    with pytest.raises(ValueError):
        borgmatic_config.apply(path, make_request())
    assert target.read_text(encoding="utf-8") == "unrelated"


def test_exact_audit_only_with_vault(tmp_path, monkeypatch):
    path = tmp_path / "etc/borgmatic/config.yaml"
    path.parent.mkdir(parents=True)
    desired = make_request()
    path.write_text(desired["desired"], encoding="utf-8")
    original_stat = Path.lstat
    def lstat(candidate):
        if candidate == path:
            return SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=0, st_gid=0, st_nlink=1)
        return original_stat(candidate)
    monkeypatch.setattr(Path, "lstat", lstat)
    original_read = storage_drift.regular_bytes
    def forbidden(candidate):
        pytest.fail(f"Default audit unexpectedly read {candidate.name}")
    monkeypatch.setattr(storage_drift, "regular_bytes", forbidden)
    config = {"repository": "/srv/archive"}
    assert storage_drift.borgmatic_current(tmp_path, ROOT, config, Path("/home/tester"), {}) is None
    monkeypatch.setattr(storage_drift, "regular_bytes", original_read)
    vault = {"borgmatic_passphrase": SECRET}
    assert storage_drift.borgmatic_current(tmp_path, ROOT, config, Path("/home/tester"), {}, vault) is True
    assert storage_drift.borgmatic_current(tmp_path, ROOT, {**config, "keep_daily": 12}, Path("/home/tester"), {}, vault) is False
    assert storage_drift.borgmatic_current(tmp_path, ROOT, config, Path("/home/tester"), {},
                                            {"borgmatic_passphrase": "different-private-fixture"}) is False


def test_customized_managed_config_is_not_overwritten(tmp_path):
    path = tmp_path / "config.yaml"
    desired = make_request()
    borgmatic_config.apply(path, desired)
    customized = path.read_text(encoding="utf-8") + "before_backup:\n  - echo custom\n"
    path.write_text(customized, encoding="utf-8")
    assert borgmatic_config.plan(path, desired)[0] == "unmanaged"
    with pytest.raises(ValueError):
        borgmatic_config.apply(path, desired)
    assert path.read_text(encoding="utf-8") == customized


def test_ambiguous_legacy_values_require_review():
    assert make_request(label="true")["legacy"] is None
    assert make_request(repository="/srv/backup with spaces")["legacy"] is None
