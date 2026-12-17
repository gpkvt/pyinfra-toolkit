"""Recorded outcomes are evidence, not live backup or disk probes."""
from helpers import backup_config, recorded_health, storage_health


def response(unit, status="0", result="success", timestamp="123", active="inactive"):
    return "\n".join(("LoadState=loaded", "ActiveState=" + active, "Result=" + result,
                      "ExecMainCode=1", "ExecMainStatus=" + status,
                      "ExecMainExitTimestampMonotonic=" + timestamp,
                      "FragmentPath=/etc/systemd/system/" + unit,
                      "NeedDaemonReload=no", "DropInPaths="))


def install(root, definitions):
    directory = root / "etc/systemd/system"
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in definitions.items():
        (directory / name).write_text(content)


def test_last_job_result_refuses_unknown_and_overridden_state(tmp_path):
    unit = "fixture.service"
    definition = "[Service]\nType=oneshot\n"
    install(tmp_path, {unit: definition})

    def query(*args):
        assert args[0:2] == ("systemctl", "show")
        assert args[-2:] == ("--", unit)
        return response(unit)

    assert recorded_health.last_job_result(tmp_path, unit, definition, query) == "last-run-success"
    assert recorded_health.last_job_result(tmp_path, unit, definition, lambda *_: response(unit, timestamp="0")) == "unknown"
    assert recorded_health.last_job_result(tmp_path, unit, definition, lambda *_: response(unit, active="activating")) == "unknown"
    assert recorded_health.last_job_result(tmp_path, unit, definition,
                                         lambda *_: response(unit).replace("DropInPaths=", "DropInPaths=/override")) == "unknown"
    assert recorded_health.last_job_result(tmp_path, unit, definition,
                                         lambda *_: response(unit, "1", "exit-code", active="failed"), smart=True) == "last-run-failed"
    assert recorded_health.last_job_result(tmp_path, unit, definition,
                                         lambda *_: response(unit, "2", "exit-code", active="failed"), smart=True) == "unknown"
    assert recorded_health.last_job_result(tmp_path, unit, "different", query) == "unknown"


def test_recorded_health_uses_only_selected_managed_jobs(tmp_path):
    config = {"username": "fixture", "homedir": "/home/fixture",
              "backup": {"enabled": True, "backend": "restic", "repository": "/srv/backup",
                         "schedule": {"backup": "daily"}},
              "storage": {"enabled": True, "health_checks": {"private-label": {"device": "/dev/disk/by-id/private-disk"}}}}
    install(tmp_path, backup_config.schedule_units("fixture", "/home/fixture/.config/pyinfra-restic", "backup", "daily", False))
    entry = storage_health.normalize(config["storage"]["health_checks"])["private-label"]
    install(tmp_path, storage_health.units("private-label", entry))
    seen = []

    def query(*args):
        assert args[:2] == ("systemctl", "show")
        unit = args[-1]
        seen.append(unit)
        return response(unit) if "restic" in unit else response(unit, "1", "exit-code", active="failed")

    rows = recorded_health.recorded_health(config, tmp_path, query)
    assert rows == [{"setting": "restic-backup", "status": "last-run-success"},
                    {"setting": "restic-maintenance", "status": "not-managed"},
                    {"setting": "restic-verify-restore", "status": "not-managed"},
                    {"setting": "restic-freshness", "status": "not-managed"},
                    {"setting": "restic-config-backup", "status": "not-managed"},
                    {"setting": "smart", "status": "last-run-failed"}]
    assert len(seen) == 2
    assert "private" not in repr(rows)


def test_shared_backup_unit_policy():
    units = backup_config.schedule_units("tester", "/home/tester/.config/pyinfra-restic", "backup", "daily", False)
    assert "OnCalendar=daily\nPersistent=false" in units["pyinfra-restic-tester-backup.timer"]
    assert "User=tester\nUMask=0077" in units["pyinfra-restic-tester-backup.service"]


def test_recorded_configuration_backup_health(tmp_path):
    config = {"username": "fixture", "homedir": "/home/fixture",
              "backup": {"enabled": True, "backend": "restic", "target": "protondrive",
                         "repository": "rclone:protondrive:Backups/test",
                         "configuration_sources": ["/home/fixture/inventory.py"],
                         "schedule": {"config-backup": "daily"}}}
    unit = "pyinfra-restic-fixture-config-backup.service"
    install(tmp_path, backup_config.schedule_units("fixture", "/home/fixture/.config/pyinfra-restic", "config-backup", "daily", False))

    def query(*args):
        assert args[-1] == unit
        return response(unit)

    rows = {row["setting"]: row["status"] for row in recorded_health.recorded_health(config, tmp_path, query)}
    assert rows["restic-config-backup"] == "last-run-success"
    assert rows["restic-backup"] == "not-managed"
