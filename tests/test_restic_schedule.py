"""Verify scheduling and sample restore behavior with isolated generated wrappers."""

import shlex
import subprocess
from types import SimpleNamespace

import pytest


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
    wrapper = module.restic_wrapper(args, str(directory), [str(tmp_path)], module.restic_policy({}), module.ResticWrapperOptions(samples=[str(original)]))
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
