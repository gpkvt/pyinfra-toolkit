"""Test Restic freshness without accessing real repositories."""

from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys

import pytest

from helpers import restic_freshness


NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
SOURCES = ["/home/tester", "/srv/data"]


def record(hours=1, host="tester", paths=None):
    """Return one synthetic snapshot."""
    return {"hostname": host, "paths": SOURCES if paths is None else paths,
            "time": (NOW - timedelta(hours=hours)).isoformat()}


@pytest.mark.parametrize("snapshots,expected", [
    (None, False), ([], False), ([record()], True), ([record(36)], True),
    ([record(37)], False), ([record(-1)], False), ([record(host="other")], False),
    ([record(paths=["/home/tester"])], False), ([record(paths=[*SOURCES, "/extra"])], False),
    ([record(paths=list(reversed(SOURCES)))], True),
    ([record(48), record(2)], True),
])
def test_exact_snapshot_freshness(snapshots, expected):
    assert restic_freshness.fresh(snapshots, "tester", SOURCES, 36, NOW) is expected


@pytest.mark.parametrize("snapshot", [{}, {"hostname": "tester", "paths": SOURCES, "time": "invalid"},
                                      {"hostname": "tester", "paths": SOURCES, "time": "2026-12-15T12:00:00"}])
def test_malformed_snapshot_metadata(snapshot):
    if not snapshot:
        assert not restic_freshness.fresh([snapshot], "tester", SOURCES, 36, NOW)
    else:
        with pytest.raises(ValueError):
            restic_freshness.fresh([snapshot], "tester", SOURCES, 36, NOW)


@pytest.mark.parametrize("failure", [False, True])
def test_cli_privacy_and_command(monkeypatch, capsys, failure):
    monkeypatch.setattr(sys, "argv", ["freshness", "36", json.dumps(SOURCES), "/usr/bin/restic", "--repo", "/private"])
    monkeypatch.setattr(restic_freshness.socket, "gethostname", lambda: "tester")
    def run(command, **kwargs):
        assert command == ["/usr/bin/restic", "--repo", "/private", "snapshots", "--json", "--host", "tester"]
        assert kwargs["capture_output"] and kwargs["check"] and kwargs["timeout"] == 600
        if failure:
            raise subprocess.CalledProcessError(1, command, stderr=b"SYNTHETIC_ABC123")
        return subprocess.CompletedProcess(command, 0, stdout=b"[]")
    monkeypatch.setattr(restic_freshness.subprocess, "run", run)
    assert restic_freshness.main() == (2 if failure else 1)
    output = capsys.readouterr()
    assert "SYNTHETIC_ABC123" not in output.err and "/private" not in output.err
