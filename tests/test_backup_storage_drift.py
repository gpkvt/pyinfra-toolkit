"""Verify saved backup and disk-monitor policy without executing any workload."""

import os

from helpers import backup_config, storage_drift, storage_health


def write(root, path, value, mode=0o644):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(value, encoding="utf-8")
    target.chmod(mode)
    return target


def test_storage_saved_timer(tmp_path):
    desired = {"enabled": True, "health_checks": {"data": {"device": "/dev/disk/by-id/nvme-test"}}}
    entry = storage_health.normalize(desired["health_checks"])["data"]
    write(tmp_path, storage_health.SCRIPT.lstrip("/"), storage_health.MARKER + "\n")
    for unit, content in storage_health.units("data", entry).items():
        write(tmp_path, "etc/systemd/system/" + unit, content)
    def packages(names):
        assert names == ["smartmontools", "nvme-cli"]
        return True
    def forbidden(*args):
        raise AssertionError(args)
    assert storage_drift.storage_current(desired, tmp_path, forbidden, packages) is None
    write(tmp_path, "etc/systemd/system/pyinfra-storage-health-data.timer", "different\n")
    assert storage_drift.storage_current(desired, tmp_path, forbidden, packages) is False


def test_restic_private_metadata_without_read(tmp_path, monkeypatch):
    home = tmp_path / "home"
    directory = home / ".config/pyinfra-restic"
    config = {"enabled": True, "backend": "restic", "repository": "/srv/backup",
              "sources": ["/srv/music"], "exclude": ["*.tmp"], "schedule": {"backup": "daily"}}
    password = write(directory, "password", "SYNTHETIC_SECRET\n", 0o600)
    write(directory, "exclude.txt", "\n".join(["*.tmp", str(directory), str(home / ".config/rclone")]) + "\n", 0o600)
    # The deployment fixture exercises its actual wrapper generator elsewhere;
    # here the comparison must reject an incomplete or altered policy.
    write(directory, "run", "#!/bin/sh\n", 0o700)
    original = storage_drift.regular_bytes
    def safe_read(path):
        assert path != password
        return original(path)
    monkeypatch.setattr(storage_drift, "regular_bytes", safe_read)
    def forbidden(*args):
        raise AssertionError(args)
    assert storage_drift.backup_current(config, tmp_path, home, "tester", True, forbidden, forbidden) is False
    assert password.stat().st_uid == os.getuid()
    assert storage_drift.backup_current(config, tmp_path, home, "tester", False, forbidden, forbidden) is None


def test_shared_backup_unit_policy():
    units = backup_config.schedule_units("tester", "/home/tester/.config/pyinfra-restic", "backup", "daily", False)
    assert "OnCalendar=daily\nPersistent=false" in units["pyinfra-restic-tester-backup.timer"]
    assert "User=tester\nUMask=0077" in units["pyinfra-restic-tester-backup.service"]
