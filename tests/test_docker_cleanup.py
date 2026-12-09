"""Regression tests for safe removal of unconfigured Compose services."""

import os
import shlex
import subprocess
from types import SimpleNamespace

import pytest


def _cleanup(pyinfra_task_harness, configured):
    pyinfra_task_harness.load("docker_cleanup.py", {"docker": configured})
    return next(kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
                if namespace == "server" and name == "shell"
                and kwargs["name"].startswith("Remove no-longer-configured"))


def test_cleanup_is_guarded_and_preserves_volumes(pyinfra_task_harness):
    task = _cleanup(pyinfra_task_harness, {"forgejo": {}, "mdmesh": {}})
    assert callable(task["_if"])
    assert task["_if"]() is False
    command = task["commands"][0]
    assert "down --remove-orphans" in command
    assert "--volumes" not in command
    assert "docker volume rm" not in command
    assert "rm -rf" not in command
    assert "|forgejo|mdmesh|" in command


@pytest.mark.parametrize("foreign", [False, True])
def test_cleanup_runtime_is_safe_idempotent_and_skips_unmanaged_units(
    pyinfra_task_harness, tmp_path, foreign,
):  # pylint: disable=R0914,R0915
    """Exercise the actual shell against fake Docker/systemctl executables."""
    task = _cleanup(pyinfra_task_harness, {"forgejo": {}})
    argv = shlex.split(task["commands"][0])
    home = tmp_path / "home"
    units = home / ".config/systemd/user"
    units.mkdir(parents=True)
    base = home / ".docker"
    (base / "grav/data").mkdir(parents=True)
    data_file = base / "grav/data/content.db"
    data_file.write_text("preserve me", encoding="utf-8")
    (base / "grav/docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (base / "forgejo").mkdir()
    unit_contents = (
        "[Service]\nType=oneshot\nRemainAfterExit=yes\n"
        "WorkingDirectory={base}/{service}\n"
        "ExecStart=/usr/bin/docker compose -f docker-compose.yml up -d\n"
        "ExecStop=/usr/bin/docker compose -f docker-compose.yml down\n"
    )
    for service in ("grav", "forgejo"):
        (units / f"{service}.service").write_text(
            unit_contents.format(base=base, service=service), encoding="utf-8"
        )
    (units / "unmanaged.service").write_text(
        "[Service]\nExecStart=/usr/bin/docker compose up -d\n", encoding="utf-8",
    )
    binaries = tmp_path / "bin"
    binaries.mkdir()
    log = tmp_path / "calls.log"
    docker = binaries / "docker"
    docker.write_text(
        '#!/bin/sh\nprintf "docker %s\\n" "$*" >> "$TEST_LOG"\n'
        'case "$1" in\n'
        'ps) if ! grep -q "down --remove-orphans" "$TEST_LOG"; then '
        'printf "test-container\\nsecond-container\\n"; fi;;\n'
        'inspect) case "$3" in *Paused*) printf "true\\n";; '
        '*Name*) printf "/%s\\n" "$4";; '
        '*) printf "%s\\n" "$TEST_PROJECT";; esac;;\n'
        'compose) case "$*" in *"config --format json") '
        'printf \'{"name":"grav"}\\n\';; esac;;\n'
        'esac\n',
        encoding="utf-8",
    )
    systemctl = binaries / "systemctl"
    systemctl.write_text(
        '#!/bin/sh\nprintf "systemctl %s\\n" "$*" >> "$TEST_LOG"\n',
        encoding="utf-8",
    )
    for binary in (docker, systemctl):
        binary.chmod(0o755)
    env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"],
               TEST_LOG=str(log), TEST_PROJECT=str(base / ("foreign" if foreign else "grav")))
    offset = argv.index("pyinfra-docker-cleanup")
    argv[offset + 1] = str(units)
    argv[offset + 2] = str(base)
    argv[-1] = "check"
    first = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)
    assert first.stdout.strip() == "stale"
    assert not log.exists()
    argv[-1] = "apply"
    result = subprocess.run(argv, env=env, capture_output=True, text=True, check=False)
    recorded = log.read_text(encoding="utf-8")
    assert data_file.read_text(encoding="utf-8") == "preserve me"
    assert (units / "forgejo.service").exists()
    assert (units / "unmanaged.service").exists()
    if foreign:
        assert result.returncode != 0
        assert (units / "grav.service").exists()
        assert "down --remove-orphans" not in recorded
        assert "systemctl" not in recorded
        assert "Removed Docker container:" not in result.stdout
        return
    assert result.returncode == 0, result.stderr
    assert not (units / "grav.service").exists()
    assert "docker unpause test-container" in recorded
    assert "down --remove-orphans" in recorded
    assert "--volumes" not in recorded
    assert "Removed Docker container: test-container" in result.stdout
    assert "Removed Docker container: second-container" in result.stdout
    assert f"Persistent data retained: {base}/grav/" in result.stdout
    log.unlink()
    argv[-1] = "check"
    second = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)
    assert "stale" not in second.stdout
    assert "Removed Docker container:" not in second.stdout
    assert not log.exists()


def test_cleanup_reports_only_confirmed_removals(pyinfra_task_harness, monkeypatch):
    """Normal deployments log container names without verbose shell output."""
    module = pyinfra_task_harness.load("docker_cleanup.py")
    messages = []
    monkeypatch.setattr(module.logger, "info", lambda fmt, *args: messages.append(fmt % args))
    report = next(kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
                  if namespace == "python" and name == "call")
    assert report["_if"]() is False
    report["function"](SimpleNamespace(stdout_lines=[
        "Removed Docker container: grav-web-1",
        "Removed Docker container: grav-db-1",
        "Persistent data retained: /home/tester/.docker/grav/",
        "unrelated output",
    ]))
    assert messages == [
        "[test-host] Removed Docker container: grav-web-1",
        "[test-host] Removed Docker container: grav-db-1",
        "[test-host] Persistent data retained: /home/tester/.docker/grav/",
    ]
