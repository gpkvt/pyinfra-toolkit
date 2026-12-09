"""Regression tests for the standalone paused-container maintenance script."""

import os
import subprocess

import pytest

from conftest import ROOT


SCRIPT = ROOT / "scripts/stop-paused-containers.sh"


@pytest.fixture(name="fake_docker")
def docker_fixture(tmp_path, monkeypatch):
    """Provide a stateful fake Docker CLI and record every invocation."""
    docker = tmp_path / "docker"
    docker.write_text(
        """#!/usr/bin/env bash
set -eu
echo "$*" >> "$DOCKER_LOG"
case "$1" in
    ps)
        [[ "${FAIL_PS:-0}" == 0 ]] || exit 1
        cat "$DOCKER_STATE"
        ;;
    unpause)
        [[ "$2" != "${FAIL_UNPAUSE:-}" ]] || exit 1
        sed -i "/^$2 /d" "$DOCKER_STATE"
        ;;
    stop)
        [[ "$2" != "${FAIL_STOP:-}" ]] || exit 1
        ;;
    *) exit 99 ;;
esac
""",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    state = tmp_path / "state"
    state.write_text("", encoding="utf-8")
    log = tmp_path / "log"
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("DOCKER_STATE", str(state))
    monkeypatch.setenv("DOCKER_LOG", str(log))
    return state, log


def run_script():
    """Execute the actual maintenance script against the fake CLI."""
    return subprocess.run(
        [str(SCRIPT)], capture_output=True, text=True, check=False
    )


def test_stops_only_paused_and_is_idempotent(fake_docker):
    state, log = fake_docker
    state.write_text("aaa grav\nbbb timetagger\n", encoding="utf-8")
    result = run_script()
    assert result.returncode == 0
    assert "Stopped: grav" in result.stdout
    assert "Stopped: timetagger" in result.stdout
    assert "Stopped containers: 2" in result.stdout
    second = run_script()
    assert second.returncode == 0
    assert "No paused Docker containers found." in second.stdout
    assert log.read_text(encoding="utf-8").splitlines() == [
        "ps --filter status=paused --format {{.ID}} {{.Names}}",
        "unpause aaa",
        "stop aaa",
        "unpause bbb",
        "stop bbb",
        "ps --filter status=paused --format {{.ID}} {{.Names}}",
    ]


@pytest.mark.parametrize("failure", ["FAIL_UNPAUSE", "FAIL_STOP"])
def test_continues_after_failure(fake_docker, monkeypatch, failure):
    state, log = fake_docker
    state.write_text("aaa grav\nbbb timetagger\n", encoding="utf-8")
    monkeypatch.setenv(failure, "aaa")
    result = run_script()
    assert result.returncode == 1
    assert "Failed to stop grav" in result.stderr
    assert "Stopped: timetagger" in result.stdout
    assert "Stopped containers: 1" in result.stdout
    if failure == "FAIL_UNPAUSE":
        assert "stop aaa" not in log.read_text(encoding="utf-8").splitlines()


def test_discovery_failure_is_not_reported_as_empty(fake_docker, monkeypatch):
    _, log = fake_docker
    monkeypatch.setenv("FAIL_PS", "1")
    result = run_script()
    assert result.returncode != 0
    assert "No paused" not in result.stdout
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
