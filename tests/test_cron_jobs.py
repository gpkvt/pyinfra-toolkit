"""Cron jobs are reconciled by exact name, and only unedited retired jobs are removed."""

import json
import shlex
import stat
import sys
from types import SimpleNamespace

import pytest

from helpers import cron_deployment, cron_entries
from helpers.cron_config import normalize, render_line

USER = "root"  # Exists on every supported system; the fake crontab never touches its jobs.
ADMIN = "5 5 * * * /usr/bin/backup --admin-job"


@pytest.fixture(name="target")
def crontab_target(tmp_path, monkeypatch):
    """Provide a crontab executable backed by one file per user."""
    executable = tmp_path / "crontab"
    executable.write_text(f"""#!{sys.executable}
import pathlib, sys
user, mode = sys.argv[2:]
path = pathlib.Path({str(tmp_path)!r}) / f"tab-{{user}}"
if mode == "-l":
    if not path.exists():
        sys.exit(f"no crontab for {{user}}")
    sys.stdout.write(path.read_text())
else:
    content = sys.stdin.read()
    if "61 " in content:
        sys.exit("bad minute")
    path.write_text(content)
""", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(cron_entries, "CRONTAB", str(executable))
    tab, record = tmp_path / f"tab-{USER}", tmp_path / "state/cron-jobs.json"

    def run(*jobs, apply=True):
        return cron_entries.reconcile([
            {"name": name, "user": USER, "line": line, "present": present} for name, line, present in jobs
        ], apply=apply, record_path=record)

    return SimpleNamespace(run=run, tab=tab, record=record)


BACKUP = ("a", "0 1 * * * /usr/bin/backup", True)
OTHER = ("b", "@daily /usr/bin/other", True)


def test_jobs_are_added_recorded_and_unchanged_on_repeat(target):
    target.tab.write_text(ADMIN + "\n")
    preview = target.run(BACKUP, OTHER, apply=False)
    assert preview == {"changes": ["add a (root)", "add b (root)"], "kept": [], "record": True}
    assert target.tab.read_text() == ADMIN + "\n" and not target.record.exists()

    assert target.run(BACKUP, OTHER) == preview
    assert target.tab.read_text() == (
        f"{ADMIN}\n\n# pyinfra-name=a\n0 1 * * * /usr/bin/backup\n\n# pyinfra-name=b\n@daily /usr/bin/other\n"
    )
    assert "/usr/bin" not in target.record.read_text()
    assert stat.S_IMODE(target.record.stat().st_mode) == 0o600
    assert target.run(BACKUP, OTHER, apply=False) == {"changes": [], "kept": [], "record": False}


@pytest.mark.parametrize("jobs", [(), (("a", "* * * * * /usr/bin/backup", False),)], ids=["retired", "present-false"])
def test_removal_leaves_similar_administrator_jobs_and_restores_the_crontab(target, jobs):
    original = f"MAILTO=admin\n{ADMIN}\n"
    target.tab.write_text(original)
    target.run(BACKUP)
    assert target.run(*jobs)["changes"] == ["remove a (root)"]
    assert target.tab.read_text() == original
    assert not target.record.exists()
    assert target.run(*jobs, apply=False) == {"changes": [], "kept": [], "record": False}


def test_update_changes_only_the_named_job(target):
    target.tab.write_text(ADMIN + "\n")
    target.run(BACKUP, OTHER)
    assert target.run(("a", "30 2 * * * /usr/bin/backup", True), OTHER)["changes"] == ["update a (root)"]
    content = target.tab.read_text()
    assert ADMIN in content and "@daily /usr/bin/other" in content
    assert "30 2 * * * /usr/bin/backup" in content and "0 1 * * * /usr/bin/backup" not in content


def test_retired_job_edited_on_the_target_is_kept_and_reported_once(target):
    target.run(BACKUP)
    edited = target.tab.read_text().replace("0 1 ", "0 9 ")
    target.tab.write_text(edited)
    assert target.run() == {"changes": [], "kept": ["a (root)"], "record": True}
    assert target.tab.read_text() == edited
    assert target.run() == {"changes": [], "kept": [], "record": False}


def test_unrecorded_named_jobs_are_kept(target):
    foreign = "# pyinfra-name=ZFS scrub\n0 3 * * 0 /usr/sbin/zpool scrub tank\n"
    target.tab.write_text(foreign)
    target.run(BACKUP)
    target.run()
    assert target.tab.read_text() == foreign


@pytest.mark.parametrize("jobs", [(OTHER, ("a", "* * * * * /usr/bin/backup", False)), (OTHER, BACKUP)])
def test_leftover_name_comment_never_claims_the_next_job(target, jobs):
    # Earlier removals deleted the job line, but left its name comment behind.
    target.tab.write_text("# pyinfra-name=a\n\n# pyinfra-name=b\n@daily /usr/bin/other\n")
    target.run(*jobs)
    content = target.tab.read_text()
    assert content.count("# pyinfra-name=b\n@daily /usr/bin/other\n") == 1
    assert content.count("# pyinfra-name=a\n") == jobs[1][2]


def test_equivalent_formatting_is_not_rewritten(target):
    target.tab.write_text("# pyinfra-name=a\n# local note\n00  01 * * *   /usr/bin/backup\n")
    assert target.run(BACKUP, apply=False)["changes"] == []


def test_duplicate_named_jobs_are_reduced_to_one(target):
    target.tab.write_text("# pyinfra-name=a\n0 1 * * * /usr/bin/backup\n\n# pyinfra-name=a\n0 7 * * * /usr/bin/old\n")
    assert target.run(BACKUP)["changes"] == ["update a (root)"]
    assert target.tab.read_text() == "# pyinfra-name=a\n0 1 * * * /usr/bin/backup\n"


def test_rejected_crontab_keeps_jobs_and_record(target):
    target.run(BACKUP)
    before = target.tab.read_text(), target.record.read_text()
    with pytest.raises(ValueError, match="crontab rejected the jobs of root"):
        target.run(("a", "61 1 * * * /usr/bin/backup", True))
    assert (target.tab.read_text(), target.record.read_text()) == before
    with pytest.raises(ValueError, match="Invalid schedule for cron job a"):
        target.run(("a", "daily /usr/bin/backup", True))


def test_unreadable_crontab_and_invalid_record_stop_before_changes(target, tmp_path):
    target.run(BACKUP)
    before = target.tab.read_text()
    target.record.write_text('{"jobs": [{"user": "root", "name": 1, "digest": "x"}]}')
    with pytest.raises(ValueError, match="Invalid cron job record"):
        target.run()
    assert target.tab.read_text() == before
    (tmp_path / "crontab").write_text("#!/bin/sh\necho denied >&2\nexit 1\n")
    target.record.unlink()
    with pytest.raises(ValueError, match="Cannot read the crontab of root"):
        target.run(BACKUP)


OWNED = {"user": USER, "names": ["pyinfra-zfs-snapshot-"], "command": "python3 /lib/zfs_manager.py "}
DAILY = {"name": "pyinfra-zfs-snapshot-daily", "user": USER, "present": True,
         "line": "0 2 * * * python3 /lib/zfs_manager.py snapshot tank/data daily 7"}


def test_owned_jobs_are_retired_without_a_record(target):
    similar = "5 5 * * * python3 /lib/zfs_manager.py snapshot tank/data daily 70"
    named = "# pyinfra-name=zfs-report\n@daily python3 /lib/zfs_manager.py status"
    original = f"{similar}\n\n{named}\n"
    target.tab.write_text(original)
    hourly = {**DAILY, "name": "pyinfra-zfs-snapshot-hourly", "line": "@hourly python3 /lib/zfs_manager.py snapshot tank hourly 3"}
    assert cron_entries.reconcile_owned([DAILY, hourly], OWNED, apply=True)["changes"] == [
        "add pyinfra-zfs-snapshot-daily (root)", "add pyinfra-zfs-snapshot-hourly (root)"]
    assert cron_entries.reconcile_owned([DAILY, hourly], OWNED) == {"changes": [], "kept": [], "record": False}

    before = target.tab.read_text()
    expected = ["remove pyinfra-zfs-snapshot-hourly (root)"]
    assert cron_entries.reconcile_owned([DAILY], OWNED)["changes"] == expected
    assert target.tab.read_text() == before
    assert cron_entries.reconcile_owned([DAILY], OWNED, apply=True)["changes"] == expected
    cron_entries.reconcile_owned([], OWNED, apply=True)
    assert target.tab.read_text() == original
    assert not target.record.exists()


def test_owned_name_with_another_command_is_kept_unless_removed_explicitly(target):
    content = "# pyinfra-name=pyinfra-zfs-snapshot-daily\n0 2 * * * /usr/local/bin/my-snapshots\n"
    target.tab.write_text(content)
    assert cron_entries.reconcile_owned([], OWNED, apply=True) == {
        "changes": [], "kept": ["pyinfra-zfs-snapshot-daily (root)"], "record": False}
    assert target.tab.read_text() == content
    cron_entries.reconcile_owned([{**DAILY, "present": False}], OWNED, apply=True)
    assert target.tab.read_text() == ""


def test_recorded_and_owned_jobs_do_not_retire_each_other(target):
    target.run(BACKUP)
    cron_entries.reconcile_owned([DAILY], OWNED, apply=True)
    assert target.run(BACKUP, apply=False)["changes"] == []
    target.run()
    assert DAILY["line"] in target.tab.read_text()
    with pytest.raises(ValueError, match="must belong to root"):
        cron_entries.reconcile_owned([{**DAILY, "user": "other"}], OWNED)


@pytest.mark.parametrize(("owned", "record"), [(None, True), (OWNED, False)])
def test_command_selects_recorded_or_owned_jobs(target, monkeypatch, capsys, tmp_path, owned, record):
    monkeypatch.setattr(cron_entries.reconcile, "__defaults__", (False, target.record))
    (tmp_path / "input").write_text(json.dumps({"jobs": [DAILY], "owned": owned}))
    with open(tmp_path / "input", encoding="utf-8") as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        monkeypatch.setattr(sys, "argv", ["-c", "apply"])
        assert cron_entries.main() == 0
    assert json.loads(capsys.readouterr().out)["record"] is record
    assert target.record.exists() is record and DAILY["line"] in target.tab.read_text()


def test_missing_cron_package_or_user_has_no_entries(monkeypatch, tmp_path):
    monkeypatch.setattr(cron_entries, "CRONTAB", str(tmp_path / "missing"))
    assert not cron_entries.read_crontab(USER)
    assert not cron_entries.read_crontab("synthetic-missing-user")


@pytest.mark.parametrize(("content", "message"), [("not json", "Invalid cron job input"), ("[1]", "TypeError")])
def test_command_reports_failures_without_input(monkeypatch, capsys, tmp_path, content, message):
    (tmp_path / "input").write_text(content)
    with open(tmp_path / "input", encoding="utf-8") as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        monkeypatch.setattr(sys, "argv", ["-c", "status"])
        assert cron_entries.main() == 1
    captured = capsys.readouterr()
    assert message in captured.err and not captured.out


@pytest.mark.parametrize(("schedule", "expected"), [
    ({"minute": "*/15"}, "*/15 * * * * /bin/true"),
    ({"minute": 0, "hour": [1, "2"], "day_of_month": 3, "month": 4, "day_of_week": 5}, "0 1,2 3 4 5 /bin/true"),
    ({"special_time": "@daily"}, "@daily /bin/true"),
])
def test_rendered_schedule_fields(schedule, expected):
    _name, command, _user, _present, fields = normalize(
        [{"name": "job", "command": "/bin/true", "scope": "root", **schedule}], None)[0]
    assert render_line(command, fields) == expected


def load_task(harness, monkeypatch, status, jobs):
    """Load the task with fixed target states and return captured requests and warnings."""
    requests, warnings = [], []
    states = iter(status)

    def run(command, **kwargs):
        requests.append((shlex.split(command), kwargs))
        return True, SimpleNamespace(stdout=json.dumps(next(states)), stderr="")

    harness.host.run_shell_command = run
    monkeypatch.setattr(cron_deployment.pyinfra.logger, "warning", lambda message, *args: warnings.append(message % args))
    harness.load("cron.py", {"username": "deploy", "cron_jobs": jobs})
    return requests, warnings


CURRENT = {"changes": [], "kept": [], "record": False}


def test_task_sends_jobs_privately_and_rechecks_before_execution(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    requests, _ = load_task(harness, monkeypatch, [{**CURRENT, "changes": ["add cleanup (deploy)"]}, CURRENT], [
        {"name": "cleanup", "command": "/bin/cleanup synthetic-token", "minute": "*/15"},
        {"name": "maintenance", "command": "/bin/maintain", "scope": "root", "special_time": "@daily"},
    ])
    operation = next(kwargs for namespace, name, kwargs in harness.calls if (namespace, name) == ("server", "shell"))
    request = json.loads(operation["_stdin"])
    assert request["owned"] is None
    assert request["jobs"] == [
        {"name": "cleanup", "user": "deploy", "present": True, "line": "*/15 * * * * /bin/cleanup synthetic-token"},
        {"name": "maintenance", "user": "root", "present": True, "line": "@daily /bin/maintain"},
    ]
    assert operation["_sudo"] is True and "add cleanup (deploy)" in operation["name"]
    assert shlex.split(operation["commands"][0])[-1] == "apply"
    assert not operation["_if"]()
    for command, kwargs in requests:
        assert command[-1] == "status" and kwargs["_sudo"] is True
        assert kwargs["print_input"] is False and kwargs["print_output"] is False
        assert "synthetic-token" not in " ".join(command)
    assert "synthetic-token" not in operation["commands"][0] + operation["name"]


def test_task_without_jobs_only_checks_the_target(pyinfra_task_harness, monkeypatch):
    requests, warnings = load_task(pyinfra_task_harness, monkeypatch, [CURRENT], [])
    assert len(requests) == 1 and not pyinfra_task_harness.calls and not warnings


def test_task_without_jobs_removes_retired_jobs_without_installing_cron(pyinfra_task_harness, monkeypatch):
    status = {"changes": ["remove old (deploy)"], "kept": ["edited (deploy)"], "record": True}
    _, warnings = load_task(pyinfra_task_harness, monkeypatch, [status], [])
    assert [(namespace, name) for namespace, name, _ in pyinfra_task_harness.calls] == [("server", "shell")]
    assert len(warnings) == 1 and "edited (deploy)" in warnings[0]


def test_task_stops_when_the_target_cannot_be_inspected(pyinfra_task_harness):
    failure = SimpleNamespace(stdout="", stderr="Cannot read the crontab of deploy")
    pyinfra_task_harness.host.run_shell_command = lambda *_args, **_kwargs: (False, failure)
    with pytest.raises(ValueError, match="Cannot read the crontab of deploy"):
        pyinfra_task_harness.load("cron.py", {"cron_jobs": []})
    assert not pyinfra_task_harness.calls
