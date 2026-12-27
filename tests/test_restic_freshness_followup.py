"""Cover remaining Restic freshness validation and CLI failure branches."""

import json
import subprocess
from datetime import datetime, timezone

import pytest

from helpers import restic_freshness as restic


NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
GOOD = {"hostname": "fixture-host", "paths": ["/srv/data"], "time": "2026-12-27T11:00:00+00:00"}


@pytest.mark.parametrize("snapshots", ["invalid", {}, 1, (GOOD,)])
def test_fresh_rejects_non_list_snapshot_payload(snapshots):
    with pytest.raises(ValueError, match="Invalid snapshot list"):
        restic.fresh(snapshots, "fixture-host", ["/srv/data"], 24, NOW)


@pytest.mark.parametrize("entry", [
    {"hostname": "fixture-host", "paths": None, "time": GOOD["time"]},
    {"hostname": "fixture-host", "paths": ["/srv/data", 7], "time": GOOD["time"]},
    {"hostname": "fixture-host", "paths": ["/srv/data"], "time": None},
    {"hostname": "fixture-host", "paths": ["/srv/data"], "time": "2026-12-27T11:00:00"},
])
def test_fresh_rejects_malformed_matching_host_metadata(entry):
    sources = entry["paths"] if isinstance(entry["paths"], list) else ["/srv/data"]
    with pytest.raises((ValueError, TypeError)):
        restic.fresh([entry], "fixture-host", sources, 24, NOW)


def test_fresh_skips_valid_other_host_and_source_records_then_matches_exact_source_set():
    other = {**GOOD, "hostname": "other-host"}
    different = {**GOOD, "paths": ["/srv/other"]}
    assert restic.fresh([other, different, GOOD], "fixture-host", ["/srv/data"], 24, NOW)


@pytest.mark.parametrize("sources", [[], ["/srv/data", "/srv/data"], [None], [1]])
def test_fresh_rejects_invalid_source_argument_shapes(sources):
    with pytest.raises((TypeError, ValueError)):
        restic.fresh([GOOD], "fixture-host", sources, 24, NOW)


@pytest.mark.parametrize("argv", [
    ["freshness"], ["freshness", "not-int", '["/srv/data"]', "restic"],
    ["freshness", "24", "not-json", "restic"],
])
def test_main_invalid_arguments_return_fixed_unavailable_status(monkeypatch, capsys, argv):
    monkeypatch.setattr(restic.sys, "argv", argv)
    assert restic.main() == 2
    assert capsys.readouterr().err == "Restic freshness check unavailable: cannot verify snapshot metadata.\n"


def test_main_rejects_failed_repository_exit_and_non_list_json(monkeypatch, capsys):
    monkeypatch.setattr(restic.sys, "argv", ["freshness", "24", '["/srv/data"]', "restic"])
    monkeypatch.setattr(restic.subprocess, "run", lambda *args, **kwargs:
        (_ for _ in ()).throw(subprocess.CalledProcessError(1, "restic")))
    assert restic.main() == 2
    assert "unavailable" in capsys.readouterr().err
    monkeypatch.setattr(restic.subprocess, "run", lambda *args, **kwargs:
        type("Result", (), {"stdout": json.dumps({"snapshots": []}).encode()})())
    assert restic.main() == 2
    assert "unavailable" in capsys.readouterr().err
