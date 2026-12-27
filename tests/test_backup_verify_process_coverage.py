"""Cover backup verification process supervision and executable trust decisions."""

from pathlib import Path
import signal
import stat
import subprocess
from types import SimpleNamespace

import pytest

from helpers import backup_verify


def test_execute_returns_process_exit_status(monkeypatch):
    calls = []

    class Process:
        pid = 123

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self, timeout=None):
            calls.append(timeout)
            return 0

    process = Process()
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *args, **kwargs: process)

    assert backup_verify.execute(["/usr/bin/restic", "check"], {"PATH": "/usr/bin"}, 17) == 0
    assert calls == [17]


def test_execute_timeout_escalates_to_sigkill_after_graceful_interrupt(monkeypatch):
    waits = []
    signals = []

    class Process:
        pid = 456

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self, timeout=None):
            waits.append(timeout)
            if len(waits) < 3:
                raise subprocess.TimeoutExpired("restic", timeout)
            return -signal.SIGKILL

    process = Process()
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(backup_verify.os, "killpg", lambda pid, sig: signals.append((pid, sig)))

    assert backup_verify.execute(["restic", "check"], {}, 5) is None
    assert waits == [5, 15, None]
    assert signals == [(456, signal.SIGINT), (456, signal.SIGKILL)]


def test_execute_handles_process_exit_during_timeout_signal(monkeypatch):
    waits = []

    class Process:
        pid = 789

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self, timeout=None):
            waits.append(timeout)
            if len(waits) == 1:
                raise subprocess.TimeoutExpired("borg", timeout)
            return -signal.SIGINT

    process = Process()
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *args, **kwargs: process)

    def exited(_pid, _sig):
        raise ProcessLookupError

    monkeypatch.setattr(backup_verify.os, "killpg", exited)

    assert backup_verify.execute(["borg", "check"], {}, 9) is None
    assert waits == [9, None]


def test_execute_keyboard_interrupt_uses_graceful_cleanup(monkeypatch):
    waits = []
    signals = []

    class Process:
        pid = 321

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self, timeout=None):
            waits.append(timeout)
            if len(waits) == 1:
                raise KeyboardInterrupt
            return 130

    process = Process()
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(backup_verify.os, "killpg", lambda pid, sig: signals.append((pid, sig)))

    assert backup_verify.execute(["borg", "check"], {}, 30) is None
    assert waits == [30, 15]
    assert signals == [(321, signal.SIGINT)]


def test_version_uses_bounded_noninteractive_subprocess(monkeypatch, tmp_path):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return SimpleNamespace(stdout="borg 2.0.0\\n")

    monkeypatch.setattr(backup_verify.subprocess, "run", fake_run)

    assert backup_verify.version(["/usr/bin/borg", "--version"], {"HOME": str(tmp_path)}) == "borg 2.0.0"
    assert captured["args"] == ["/usr/bin/borg", "--version"]
    assert captured["env"] == {"HOME": str(tmp_path)}
    assert captured["stdin"] == subprocess.DEVNULL
    assert captured["capture_output"] is True
    assert captured["text"] is True
    assert captured["timeout"] == 15
    assert captured["check"] is True


@pytest.mark.parametrize(
    ("file_mode", "directory_mode", "file_type", "expected"),
    [
        (stat.S_IFREG | 0o755, stat.S_IFDIR | 0o755, True, True),
        (stat.S_IFREG | 0o775, stat.S_IFDIR | 0o755, True, False),
        (stat.S_IFREG | 0o644, stat.S_IFDIR | 0o755, True, False),
        (stat.S_IFREG | 0o755, stat.S_IFDIR | 0o777, True, False),
        (stat.S_IFLNK | 0o777, stat.S_IFDIR | 0o755, True, False),
    ],
)
def test_trusted_program_requires_root_owned_private_executable_ancestors(
    monkeypatch, file_mode, directory_mode, file_type, expected
):
    program = Path("/usr/bin/restic")
    entries = {
        str(program): SimpleNamespace(st_mode=file_mode, st_uid=0),
        **{
            str(parent): SimpleNamespace(st_mode=directory_mode, st_uid=0)
            for parent in program.parents
        },
    }
    monkeypatch.setattr(Path, "lstat", lambda path: entries[str(path)])

    assert backup_verify.trusted_program(program) is expected


def test_trusted_program_rejects_missing_parent_metadata(monkeypatch):
    program = Path("/usr/bin/restic")

    def missing(path):
        if str(path) == str(program.parents[0]):
            raise FileNotFoundError
        return SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0)

    monkeypatch.setattr(Path, "lstat", missing)

    assert backup_verify.trusted_program(program) is False


def test_verification_identity_defaults_to_effective_account(monkeypatch):
    selected = {
        "username": "fixture",
        "homedir": "/home/fixture",
        "backup": {"enabled": True, "backend": "restic", "target": "local", "repository": "/srv/backup"},
    }
    credentials = {"backup_secrets": {"restic_password": "synthetic-password"}}
    looked_up = []
    monkeypatch.setattr(backup_verify.os, "geteuid", lambda: 1234)
    monkeypatch.setattr(
        backup_verify.pwd, "getpwuid",
        lambda uid: looked_up.append(uid) or SimpleNamespace(pw_name="fixture", pw_dir="/home/fixture"),
    )
    adapters = backup_verify.VerificationAdapters(
        run=lambda *_args: 0,
        program_check=lambda _path: True,
        local_check=lambda _path, _remote: True,
    )

    result = backup_verify.verify(
        selected, credentials, "access",
        options=backup_verify.VerificationOptions(adapters=adapters),
    )

    assert result["status"] == "verified"
    assert looked_up == [1234, 1234]
