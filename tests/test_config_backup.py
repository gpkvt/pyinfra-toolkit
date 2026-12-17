"""Exercise the independent plain-file Proton Drive inventory workflow."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/config-backup.py"
SPEC = importlib.util.spec_from_file_location("config_backup", SCRIPT)
backup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backup)
VAULT = b"-----BEGIN PGP MESSAGE-----\nsynthetic ciphertext only\n"


def git(root, *args):
    """Use isolated Git repositories without a network or global configuration."""
    return subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                           *args], cwd=root, check=True, capture_output=True).stdout


@pytest.fixture(name="project")
def project_fixture(tmp_path, monkeypatch):
    """A clean checkout, then a configured source with a fake encrypted vault."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-b", "main")
    (root / "group_data").mkdir()
    (root / "group_data/@local.py.example").write_text("username = 'example'\n", encoding="utf-8")
    (root / "inventory.py").write_text("workstation = []\n", encoding="utf-8")
    (root / "deploy.py").write_text("# fixture\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "Fixture")
    (root / "inventory.py").write_text("workstation = ['@local']\n", encoding="utf-8")
    (root / "group_data/@local.py").write_text("username = 'fixture'\n", encoding="utf-8")
    (root / "group_data/workstation.py").write_text("desktop = {}\n", encoding="utf-8")
    (root / "group_data/apt-sync-exclude.txt").write_text("fixture\n", encoding="utf-8")
    (root / "host_data").mkdir()
    (root / "host_data/fixture.py").write_text("hostname = 'fixture'\n", encoding="utf-8")
    (root / "secrets.json.gpg").write_bytes(VAULT)
    return root


@pytest.fixture(name="drive")
def drive_fixture(tmp_path, monkeypatch):
    """Fake rclone implements only the exact allowed file operations."""
    remote = tmp_path / "drive"
    remote.mkdir()
    program = tmp_path / "rclone"
    real_run = subprocess.run

    def run(command, **kwargs):
        if command[0] != str(program):
            return real_run(command, check=kwargs.pop("check", False), **kwargs)
        assert command[1:2] == ["--config"] and command[3:5] == ["--log-level", "ERROR"]
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["stderr"] == subprocess.DEVNULL
        assert not any(key.startswith("RCLONE_") for key in kwargs["env"])
        args = command[5:]

        def target(value):
            assert value.startswith("proton:Configs/")
            return remote / value.split(":", 1)[1]

        with (remote / "calls").open("a", encoding="utf-8") as log:
            log.write(args[0] + "\n")
        output = b""
        code = 0
        try:
            if args[0] == "mkdir":
                target(args[1]).mkdir(parents=True, exist_ok=True)
            elif args[:2] == ["lsf", "--files-only"]:
                output = "".join(child.name + "\n" for child in sorted(target(args[2]).iterdir())
                                 if child.is_file()).encode()
            elif args[:2] == ["cat", "--count"]:
                output = target(args[3]).read_bytes()[:int(args[2])]
            elif args[:2] == ["copy", "--immutable"]:
                destination = target(args[3])
                shutil.copytree(args[2], destination)
                if os.environ.get("CORRUPT_UPLOAD"):
                    (destination / "inventory.py").write_bytes(b"corrupt")
                if os.environ.get("FAIL_UPLOAD"):
                    code = 7
            elif args[:2] == ["copyto", "--immutable"]:
                destination = target(args[3])
                assert not destination.exists()
                shutil.copyfile(args[2], destination)
            else:
                pytest.fail("Unexpected rclone command")
        except OSError:
            code = 7
        return subprocess.CompletedProcess(command, code, output)

    monkeypatch.setattr(backup.subprocess, "run", run)
    config = tmp_path / "rclone.conf"
    config.write_text("[proton]\ntype = protondrive\n", encoding="utf-8")
    config.chmod(0o600)
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"remote": "proton:Configs", "profile": "fixture", "rclone_config": str(config),
                                    "rclone_program": str(program)}), encoding="utf-8")
    settings.chmod(0o600)
    return settings, remote / "Configs/fixture"


def invoke(root, settings, *args):
    """Run the actual command, with the fake backend and no real credentials."""
    output, errors = StringIO(), StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        code = backup.main(["--root", str(root), "--settings", str(settings), *args])
    return subprocess.CompletedProcess(args, code, output.getvalue(), errors.getvalue())


def fresh_clone(project, name):
    """Clone only committed, nonprivate project content."""
    target = project.parent / name
    git(project.parent, "clone", str(project), str(target))
    return target


def initial_backup(project, drive):
    settings, remote = drive
    assert invoke(project, settings, "init").returncode == 0
    result = invoke(project, settings, "backup")
    assert result.returncode == 0, result.stderr
    return next((remote / "commits").iterdir()).stem


def test_plain_files_versioning_and_restore(project, drive):
    settings, remote = drive
    revision = initial_backup(project, drive)
    files = backup.collect(project)
    for name, data in files.items():
        assert (remote / "versions" / revision / name).read_bytes() == data
    assert not list(remote.rglob("secrets.json"))
    result = invoke(project, settings, "backup")
    assert result.returncode == 0 and "unchanged" in result.stdout
    assert len(list((remote / "commits").iterdir())) == 1
    (project / "group_data/@local.py").write_text("username = 'updated'\n", encoding="utf-8")
    assert invoke(project, settings, "backup").returncode == 0
    assert len(list((remote / "commits").iterdir())) == 2
    target = fresh_clone(project, "restore")
    result = invoke(target, settings, "restore")
    assert result.returncode == 0, result.stderr
    assert backup.collect(target) == backup.collect(project)
    assert stat.S_IMODE((target / "secrets.json.gpg").stat().st_mode) == 0o600
    assert invoke(target, settings, "restore").returncode == 0
    old = fresh_clone(project, "old")
    assert invoke(old, settings, "restore", "--revision", revision).returncode == 0
    assert backup.collect(old) == files


@pytest.mark.parametrize("failure", ["FAIL_UPLOAD", "CORRUPT_UPLOAD"])
def test_incomplete_upload_is_not_published(project, drive, monkeypatch, failure):
    settings, remote = drive
    revision = initial_backup(project, drive)
    (project / "group_data/@local.py").write_text("username = 'updated'\n", encoding="utf-8")
    monkeypatch.setenv(failure, "1")
    assert invoke(project, settings, "backup").returncode != 0
    assert {path.stem for path in (remote / "commits").iterdir()} == {revision}
    target = fresh_clone(project, "restore")
    assert invoke(target, settings, "restore").returncode == 0
    assert (target / "group_data/@local.py").read_text(encoding="utf-8") == "username = 'fixture'\n"


def test_restore_validates_all_files_and_preserves_existing(project, drive):
    settings, remote = drive
    revision = initial_backup(project, drive)
    target = fresh_clone(project, "restore")
    marker = target / "group_data/@local.py"
    marker.write_text("# existing\n", encoding="utf-8")
    assert invoke(target, settings, "restore").returncode != 0
    assert marker.read_text(encoding="utf-8") == "# existing\n"
    assert not (target / "secrets.json.gpg").exists()
    marker.unlink()
    (remote / "versions" / revision / "secrets.json.gpg").write_bytes(b"wrong")
    assert invoke(target, settings, "restore").returncode != 0
    assert not marker.exists() and not (target / "secrets.json.gpg").exists()


def test_plaintext_and_unsafe_paths_are_never_uploaded(project, drive):
    settings, remote = drive
    assert invoke(project, settings, "init").returncode == 0
    plaintext = project / "secrets.json"
    secret = "synthetic-private-value-6e7c12"
    plaintext.write_text(secret, encoding="utf-8")
    result = invoke(project, settings, "backup")
    assert result.returncode != 0 and secret not in result.stdout + result.stderr
    assert not list((remote / "commits").iterdir())
    plaintext.unlink()
    (project / "group_data/link.py").symlink_to(project / "inventory.py")
    assert invoke(project, settings, "backup").returncode != 0
    assert not list((remote / "commits").iterdir())
    with pytest.raises(backup.ConfigError):
        backup.parse_manifest(json.dumps({**backup.manifest({name: VAULT if name.endswith(".gpg") else b"x = 1\n"
                                                              for name in backup.REQUIRED}),
                                         "../escape": "0" * 64}).encode())


def test_remote_only_stages_and_publishes_without_local_inventory(project, drive, tmp_path, monkeypatch):
    settings, remote = drive
    initial_backup(project, drive)
    target = fresh_clone(project, "remote-only")
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    result = invoke(target, settings, "remote-only")
    assert result.returncode == 0, result.stderr
    assert (target / backup.MARKER).exists()
    assert not (target / "secrets.json.gpg").exists()
    assert not (target / "group_data/@local.py").exists()
    command = [sys.executable, "-c", "from pathlib import Path; assert Path('secrets.json.gpg').is_file()"]
    assert invoke(target, settings, "run", "--", *command).returncode == 0
    assert not list(runtime.iterdir())
    edit = [sys.executable, "-c", "from pathlib import Path; Path('group_data/@local.py').write_text('x = 42\\n')"]
    result = invoke(target, settings, "run", "--publish", "--", *edit)
    assert result.returncode == 0, result.stderr
    assert len(list((remote / "commits").iterdir())) == 2
    assert not list(runtime.iterdir())
    assert not (target / "group_data/@local.py").exists()
    assert not (target / "secrets.json.gpg").exists()
    edit[-1] = edit[-1].replace("42", "43")
    assert invoke(target, settings, "run", "--", *edit).returncode != 0
    assert len(list((remote / "commits").iterdir())) == 2
    assert len(list(runtime.iterdir())) == 1  # explicit recovery for unpublished edits


def test_timer_only_mutates_changed_state(project, drive, tmp_path, monkeypatch):
    settings, _ = drive
    config = tmp_path / "systemd-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    calls = []
    state = {"enabled": False, "active": False}

    def run(command, **_kwargs):
        assert command[:2] == ["systemctl", "--user"]
        action = command[2]
        calls.append(action)
        if action == "show":
            output = "LoadState=loaded\nUnitFileState=" + ("enabled" if state["enabled"] else "disabled")
            output += "\nActiveState=" + ("active" if state["active"] else "inactive")
            return subprocess.CompletedProcess(command, 0, output)
        if action in ("enable", "disable"):
            state.update(enabled=action == "enable", active=action == "enable")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(backup.subprocess, "run", run)
    backup.timer(project, settings, "fixture", True)
    assert calls == ["daemon-reload", "show", "enable"]
    calls.clear()
    backup.timer(project, settings, "fixture", True)
    assert calls == ["show"]
    calls.clear()
    backup.timer(project, settings, "fixture", False)
    assert calls == ["show", "disable"]
    calls.clear()
    backup.timer(project, settings, "fixture", False)
    assert calls == ["show"]
    assert (config / "systemd/user/pyinfra-config-backup-fixture.timer").is_file()
