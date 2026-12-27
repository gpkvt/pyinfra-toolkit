"""Cover backup verification process supervision and executable trust decisions."""

from pathlib import Path
import signal
import stat
import subprocess
from types import SimpleNamespace

import pytest

from helpers import backup_verify


def sample_config(target="local"):
    """Build a minimal valid backup configuration for adapter tests."""
    return {
        "username": "fixture",
        "homedir": "/home/fixture",
        "backup": {
            "enabled": True,
            "backend": "restic",
            "target": target,
            "repository": "/srv/backup" if target == "local" else "rclone:fixture:backup",
        },
    }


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
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *_args, **_kwargs: process)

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
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *_args, **_kwargs: process)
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
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *_args, **_kwargs: process)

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
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *_args, **_kwargs: process)
    monkeypatch.setattr(backup_verify.os, "killpg", lambda pid, sig: signals.append((pid, sig)))

    assert backup_verify.execute(["borg", "check"], {}, 30) is None
    assert waits == [30, 15]
    assert signals == [(321, signal.SIGINT)]


def test_version_uses_bounded_noninteractive_subprocess(monkeypatch, tmp_path):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return SimpleNamespace(stdout="borg 2.0.0" + chr(10))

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
    ("file_mode", "directory_mode", "expected"),
    [
        (stat.S_IFREG | 0o755, stat.S_IFDIR | 0o755, True),
        (stat.S_IFREG | 0o775, stat.S_IFDIR | 0o755, False),
        (stat.S_IFREG | 0o644, stat.S_IFDIR | 0o755, False),
        (stat.S_IFREG | 0o755, stat.S_IFDIR | 0o777, False),
        (stat.S_IFLNK | 0o777, stat.S_IFDIR | 0o755, False),
    ],
)
def test_trusted_program_requires_root_owned_private_executable_ancestors(
    monkeypatch, file_mode, directory_mode, expected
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

def test_execute_tolerates_process_exit_during_sigkill_escalation(monkeypatch):
    waits = []
    signals = []

    class Process:
        pid = 654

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
    monkeypatch.setattr(backup_verify.subprocess, "Popen", lambda *_args, **_kwargs: process)

    def signal_group(pid, sig):
        signals.append((pid, sig))
        if sig == signal.SIGKILL:
            raise ProcessLookupError

    monkeypatch.setattr(backup_verify.os, "killpg", signal_group)

    assert backup_verify.execute(["restic", "check"], {}, 4) is None
    assert waits == [4, 15, None]
    assert signals == [(654, signal.SIGINT), (654, signal.SIGKILL)]


@pytest.mark.parametrize("enabled", [False, None])
def test_verification_request_rejects_disabled_or_unspecified_backup_with_credentials(enabled):
    selected = {
        "username": "fixture",
        "homedir": "/home/fixture",
        "backup": {"enabled": enabled, "backend": "restic", "target": "local", "repository": "/srv/backup"},
    }
    result = backup_verify.verify(
        selected,
        {"backup_secrets": {"restic_password": "synthetic-password"}},
        "access",
        options=backup_verify.VerificationOptions(
            uid=1000, username="fixture", home=Path("/home/fixture"),
            adapters=backup_verify.VerificationAdapters(
                run=lambda *_args: 0,
                program_check=lambda _path: True,
                local_check=lambda _path, _remote: True,
            ),
        ),
    )

    assert result["status"] == "unknown"


def test_borgmatic_verification_requires_root_before_any_backend_probe():
    selected = {
        "backup": {"enabled": True, "backend": "borgmatic", "target": "local"},
    }
    def forbidden(*_args):
        pytest.fail("non-root Borg verification must not probe executables")
    result = backup_verify.verify(
        selected,
        {"backup_secrets": {"borgmatic_passphrase": "synthetic-password"}},
        "access",
        options=backup_verify.VerificationOptions(
            uid=1000, username="fixture", home=Path("/home/fixture"),
            adapters=backup_verify.VerificationAdapters(
                run=forbidden, program_check=forbidden, version_query=forbidden,
                local_check=forbidden,
            ),
        ),
    )

    assert result["status"] == "unknown"


def test_existing_options_accept_explicit_timeout_override():
    calls = []
    selected = {
        "username": "fixture",
        "homedir": "/home/fixture",
        "backup": {"enabled": True, "backend": "restic", "target": "local", "repository": "/srv/backup"},
    }
    options = backup_verify.VerificationOptions(
        uid=1000, username="fixture", home=Path("/home/fixture"),
        adapters=backup_verify.VerificationAdapters(
            run=lambda _args, _environment, timeout: calls.append(timeout) or 0,
            program_check=lambda _path: True,
            local_check=lambda _path, _remote: True,
        ),
    )

    result = backup_verify.verify(
        selected, {"backup_secrets": {"restic_password": "synthetic-password"}},
        "access", options=options, timeout=45,
    )

    assert result["status"] == "verified"
    assert calls == [45]


def test_restic_remote_command_requires_private_rclone_config(monkeypatch, tmp_path):
    selected = sample_config("rclone")
    request = backup_verify.VerificationRequest(
        selected["backup"], tmp_path, "synthetic-password", "access", None,
        backup_verify.VerificationOptions(
            allow_remote=True, home=tmp_path,
            adapters=backup_verify.VerificationAdapters(
                program_check=lambda _path: True,
                local_check=lambda _path, _remote: True,
            ),
        ),
    )
    monkeypatch.setattr(backup_verify.local_files, "private_metadata", lambda *_args: False)
    assert backup_verify.restic_command(request) is None
    monkeypatch.setattr(backup_verify.local_files, "private_metadata", lambda *_args: True)

    command = backup_verify.restic_command(request)

    assert command[0][4:6] == ["-o", "rclone.program=/usr/local/bin/rclone"]
    assert command[0][-2:] == ["snapshots", "--json"]
    assert command[1]["RCLONE_CONFIG"] == str(tmp_path / ".config/rclone/rclone.conf")


def test_borg_integrity_mode_does_not_request_full_data_verification():
    selected = sample_config()
    selected["backup"]["backend"] = "borgmatic"
    calls = []
    result = backup_verify.verify(
        selected,
        {"backup_secrets": {"borgmatic_passphrase": "synthetic-password"}},
        "integrity",
        options=backup_verify.VerificationOptions(
            uid=0, username="root", home=Path("/root"),
            adapters=backup_verify.VerificationAdapters(
                run=lambda args, _environment, _timeout: calls.append(args) or 0,
                program_check=lambda _path: True,
                version_query=lambda *_args: "borg 2.0.0",
                local_check=lambda _path, _remote: True,
            ),
        ),
    )

    assert result["status"] == "verified"
    assert calls == [["/usr/bin/borg", "--repo", "/srv/backup", "check"]]
