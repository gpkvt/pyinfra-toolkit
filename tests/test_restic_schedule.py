"""Verify scheduling and sample restore behavior with isolated generated wrappers."""

import shlex
import subprocess
from types import SimpleNamespace

import pytest

from helpers import backup_config


IDENTITY = {"username": "tester", "usergroup": "tester", "homedir": "/home/tester"}
BACKUP = {"enabled": True, "backend": "restic", "target": "local", "repository": "/mnt/backup/repo", "sources": ["/home/tester"]}


def current_password(command, **kwargs):
    """Strictly identify the existing private password check."""
    assert shlex.split(command)[3] == "manual-status"
    assert not kwargs["print_input"] and not kwargs["print_output"]
    return True, SimpleNamespace(stdout="current")


def test_schedule_only_starts_timers_and_reloads_after_change(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = current_password
    paths = {"/etc/systemd/system/pyinfra-restic-tester-backup.service", "/etc/systemd/system/pyinfra-restic-tester-backup.timer"}
    answers = {("File", path): None for path in paths}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("workstation/backup.py", {**IDENTITY, "backup": {**BACKUP, "schedule": {"backup": "daily"}}})
    puts = [(kw, result) for ns, op, kw, result in harness.operation_results if (ns, op) == ("files", "put") and kw["dest"] in paths]
    assert {kw["dest"] for kw, _ in puts} == paths
    service = next(kw["src"].getvalue() for kw, _ in puts if kw["dest"].endswith(".service"))
    assert "User=tester" in service and "ExecStart=/usr/bin/flock" in service
    assert "Persistent=false" in next(kw["src"].getvalue() for kw, _ in puts if kw["dest"].endswith(".timer"))
    assert all(kw["service"].endswith(".timer") for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service"))
    reload = next(kw for ns, op, kw in harness.calls if (ns, op) == ("systemd", "daemon_reload"))
    assert not reload["_if"]()
    puts[0][1].changed = True
    assert reload["_if"]()


def test_restore_schedule_requires_samples(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="requires sample"):
        harness.load("workstation/backup.py", {**IDENTITY, "backup": {**BACKUP, "schedule": {"verify-restore": "monthly"}}})
    assert not harness.calls and not harness.fact_requests


def test_restore_wrapper_verifies_and_cleans_only_temporary_files(pyinfra_task_harness, tmp_path):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.host.run_shell_command = current_password
    module = harness.load("workstation/backup.py", {**IDENTITY, "backup": BACKUP})
    directory = tmp_path / "private"
    directory.mkdir()
    (directory / "password").write_text("synthetic-test-password\n", encoding="utf-8")
    fake = tmp_path / "fake-restic"
    fake.write_text(
        '#!/bin/sh\nset -eu\nwhile [ "$#" -gt 0 ]; do\n'
        '    case "$1" in --target) target=$2; shift;; --include) sample=$2; shift;; esac\n'
        '    shift\ndone\nmkdir -p "$(dirname "$target$sample")"\nprintf sample > "$target$sample"\n',
        encoding="utf-8",
    )
    fake.chmod(0o700)
    original = tmp_path / "live"
    original.write_text("unchanged", encoding="utf-8")
    args = [str(fake), "--repo", "/mnt/backup/repo", "--password-file", str(directory / "password")]
    wrapper = module.restic_wrapper(args, str(directory), [str(tmp_path)], module.restic_policy({}), [str(original)])
    run = directory / "run"
    run.write_text(wrapper, encoding="utf-8")
    result = subprocess.run(["sh", str(run), "verify-restore"], capture_output=True, check=False, text=True, timeout=10)
    assert result.returncode == 0
    assert original.read_text(encoding="utf-8") == "unchanged"
    assert not list(directory.glob("restore-*"))
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    result = subprocess.run(["sh", str(run), "verify-restore"], capture_output=True, check=False, text=True, timeout=10)
    assert result.returncode != 0
    assert not list(directory.glob("restore-*"))


def test_freshness_schedule_requires_threshold(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="requires backup.freshness"):
        harness.load("workstation/backup.py", {**IDENTITY, "backup": {**BACKUP, "schedule": {"freshness": "daily"}}})
    assert not harness.calls and not harness.fact_requests


def test_freshness_timer_and_failure_handler(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = current_password
    paths = {"/etc/systemd/system/pyinfra-restic-tester-freshness.service",
             "/etc/systemd/system/pyinfra-restic-tester-freshness.timer"}
    answers = {("File", path): None for path in paths}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("workstation/backup.py", {**IDENTITY, "backup": {**BACKUP, "schedule": {"freshness": "daily"},
                 "freshness_max_age_hours": 36, "failure_unit": "backup-alert.service"}})
    puts = {kw["dest"]: kw["src"].getvalue() for ns, op, kw in harness.calls
            if (ns, op) == ("files", "put") and kw["dest"] in paths}
    assert set(puts) == paths
    service = puts["/etc/systemd/system/pyinfra-restic-tester-freshness.service"]
    assert "OnFailure=backup-alert.service\n" in service
    assert "User=tester\n" in service and service.endswith(" freshness\n")
    assert all(kw["service"].endswith(".timer") for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service"))


@pytest.mark.parametrize("selected, target, message", [
    ([], "protondrive", "requires backup.configuration_sources"),
    (["relative"], "protondrive", "literal absolute paths"),
    (["/home/tester/*.py"], "protondrive", "literal absolute paths"),
    (["/home/tester/inventory.py", "/home/tester/inventory.py"], "protondrive", "Duplicate configuration"),
    (["/home/tester"], "protondrive", "differ from ordinary"),
    (["/home/tester/.config"], "protondrive", "overlap backup credentials"),
    (["/home/tester/inventory.py"], "local", "requires target protondrive"),
])
def test_config_backup_rejects_invalid_sources(pyinfra_task_harness, selected, target, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    repository = "/mnt/backup/repo" if target == "local" else "rclone:protondrive:Backups/test"
    with pytest.raises(ValueError, match=message):
        harness.load("workstation/backup.py", {**IDENTITY, "backup": {
            **BACKUP, "target": target, "repository": repository, "install_rclone": False,
            "configuration_sources": selected, "schedule": {"config-backup": "daily"},
        }})
    assert not harness.calls and not harness.fact_requests


def test_configuration_backup_timer_is_independent(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = current_password
    paths = {"/etc/systemd/system/pyinfra-restic-tester-config-backup.service",
             "/etc/systemd/system/pyinfra-restic-tester-config-backup.timer"}
    answers = {("File", path): None for path in paths}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("workstation/backup.py", {**IDENTITY, "backup": {
        **BACKUP, "target": "protondrive", "repository": "rclone:protondrive:Backups/test",
        "install_rclone": False, "configuration_sources": ["/home/tester/inventory.py"],
        "schedule": {"config-backup": "daily"},
    }})
    puts = {kw["dest"]: kw["src"].getvalue() for ns, op, kw in harness.calls
            if (ns, op) == ("files", "put") and kw["dest"] in paths}
    assert set(puts) == paths
    assert puts["/etc/systemd/system/pyinfra-restic-tester-config-backup.service"].endswith(" config-backup\n")
    assert all(kw["service"].endswith("-config-backup.timer")
               for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service"))


def test_configuration_backup_wrapper_selects_only_configuration(tmp_path):
    directory = tmp_path / "private"
    directory.mkdir()
    (directory / "password").write_text("synthetic-test-password\n", encoding="utf-8")
    (directory / "exclude.txt").write_text("", encoding="utf-8")
    selected = tmp_path / "inventory with spaces.py"
    selected.touch()
    fake = tmp_path / "fake-restic"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
    fake.chmod(0o700)
    args = [str(fake), "--repo", "rclone:protondrive:Backups/test", "--password-file", str(directory / "password")]
    run = directory / "run"
    run.write_text(backup_config.restic_wrapper(args, str(directory), [str(tmp_path / "ordinary")],
                                                backup_config.restic_policy({}), config_sources=[str(selected)]),
                   encoding="utf-8")

    def invoke(*arguments):
        return subprocess.run(["sh", str(run), *arguments], capture_output=True, check=False, text=True, timeout=10)

    result = invoke("config-backup", "--dry-run")
    assert result.returncode == 0
    arguments = result.stdout.splitlines()
    assert arguments[-3:] == ["--dry-run", "--", str(selected)]
    assert "pyinfra-configuration" in arguments
    assert str(tmp_path / "ordinary") not in arguments
    assert invoke("config-backup", "--repo").returncode != 0
    selected.unlink()
    assert invoke("config-backup").returncode != 0
    assert not invoke("config-backup").stdout
    selected.symlink_to(directory / "password")
    assert invoke("config-backup").returncode != 0
    selected.unlink()
    selected.touch()
    fake.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    assert invoke("config-backup").returncode == 3


def test_configuration_backup_timer_can_be_disabled_without_sources(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = current_password
    path = "/etc/systemd/system/pyinfra-restic-tester-config-backup.timer"
    answers = {("File", path): {"user": "root"}, ("FileContents", path): ["# Managed by pyinfra-toolkit"]}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("workstation/backup.py", {**IDENTITY, "backup": {
        **BACKUP, "target": "protondrive", "repository": "rclone:protondrive:Backups/test",
        "install_rclone": False, "schedule": {"config-backup": False},
    }})
    services = [kw for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service")]
    assert len(services) == 1
    assert services[0]["service"] == "pyinfra-restic-tester-config-backup.timer"
    assert services[0]["running"] is False and services[0]["enabled"] is False
    assert not any(ns == "systemd" and op == "daemon_reload" for ns, op, _ in harness.calls)
