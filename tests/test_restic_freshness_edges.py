"""Cover Restic snapshot freshness policy, metadata errors and safe CLI status."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from helpers import restic_freshness as restic


NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
SNAPSHOT = {"hostname": "fixture-host", "paths": ["/srv/data", "/etc"], "time": "2026-12-27T11:00:00+00:00"}


def test_fresh_accepts_exact_host_paths_and_recent_timezone_aware_snapshot():
    assert restic.fresh([SNAPSHOT], "fixture-host", ["/etc", "/srv/data"], 2, NOW)


@pytest.mark.parametrize("snapshots", [None, []])
def test_fresh_reports_missing_snapshot_list_as_stale(snapshots):
    assert not restic.fresh(snapshots, "fixture-host", ["/etc"], 24, NOW)


@pytest.mark.parametrize("hostname,sources,max_hours,stamp", [
    ("other-host", ["/etc", "/srv/data"], 2, "2026-12-27T11:00:00+00:00"),
    ("fixture-host", ["/etc"], 2, "2026-12-27T11:00:00+00:00"),
    ("fixture-host", ["/etc", "/srv/data"], 1, "2026-12-27T08:00:00+00:00"),
    ("fixture-host", ["/etc", "/srv/data"], 2, "2026-12-27T12:01:00+00:00"),
])
def test_fresh_rejects_host_source_or_age_mismatch(hostname, sources, max_hours, stamp):
    entry = {**SNAPSHOT, "hostname": hostname, "paths": sources, "time": stamp}
    assert not restic.fresh([entry], "fixture-host", ["/etc", "/srv/data"], max_hours, NOW)


def test_fresh_normalizes_equivalent_paths_and_accepts_age_boundary():
    entry = {**SNAPSHOT, "paths": ["/srv/data", "/etc"], "time": (NOW - timedelta(hours=2)).isoformat()}
    assert restic.fresh([entry], "fixture-host", ["/etc", "/srv/data"], 2, NOW)


@pytest.mark.parametrize("entry", ["not-a-record", {"hostname": "fixture-host", "paths": "not-list"},
                                 {"hostname": "fixture-host", "paths": [1]},
                                 {**SNAPSHOT, "time": 10},
                                 {**SNAPSHOT, "time": "not-a-timestamp"},
                                 {**SNAPSHOT, "time": "2026-12-27T11:00:00"}])
def test_fresh_rejects_malformed_snapshot_metadata(entry):
    paths = entry.get("paths", SNAPSHOT["paths"]) if isinstance(entry, dict) else SNAPSHOT["paths"]
    with pytest.raises((ValueError, TypeError)):
        restic.fresh([entry], "fixture-host", paths, 24, NOW)


def test_main_reports_only_generic_status_and_handles_unavailable_repository(monkeypatch, capsys):
    monkeypatch.setattr(restic.sys, "argv", ["freshness", "24", '["/etc"]', "restic", "-r", "repo"])
    monkeypatch.setattr(restic.socket, "gethostname", lambda: "private-host")
    monkeypatch.setattr(restic.subprocess, "run", lambda *args, **kwargs:
        type("Result", (), {"stdout": json.dumps([SNAPSHOT]).encode()})())
    monkeypatch.setattr(restic, "fresh", lambda *_: True)
    assert restic.main() == 0
    assert capsys.readouterr().out == "Restic freshness check passed.\n"
    monkeypatch.setattr(restic, "fresh", lambda *_: False)
    assert restic.main() == 1
    assert capsys.readouterr().err == "Restic freshness check failed: no recent matching snapshot.\n"
    monkeypatch.setattr(restic.subprocess, "run", lambda *args, **kwargs:
        (_ for _ in ()).throw(subprocess.TimeoutExpired("restic", 600)))
    assert restic.main() == 2
    output = capsys.readouterr().err
    assert "unavailable" in output and "private-host" not in output and "repo" not in output


@pytest.mark.parametrize("error", [OSError("missing executable"), subprocess.CalledProcessError(1, "restic"),
                                  ValueError("invalid JSON"), TypeError("invalid snapshot list")])
def test_main_handles_repository_command_and_metadata_errors(monkeypatch, capsys, error):
    monkeypatch.setattr(restic.sys, "argv", ["freshness", "24", '["/etc"]', "restic"])
    monkeypatch.setattr(restic.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(error))
    assert restic.main() == 2
    assert capsys.readouterr().err == "Restic freshness check unavailable: cannot verify snapshot metadata.\n"
