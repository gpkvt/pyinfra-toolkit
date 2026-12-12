"""Exercise the piped installer with an isolated Git repository and fake uv/APT."""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install.sh"
ORIGIN = "https://github.com/gpkvt/pyinfra-toolkit.git"


def git(*args, cwd):
    """Use actual Git without network access."""
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def executable(path, body):
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o700)


@pytest.fixture(name="sandbox")
def sandbox_fixture(tmp_path, monkeypatch):
    """A minimal remote, private home and explicit executable allowlist."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    remote = tmp_path / "remote"
    remote.mkdir()
    git("init", "-b", "main", cwd=remote)
    git("config", "user.name", "Installer Test", cwd=remote)
    git("config", "user.email", "installer@example.invalid", cwd=remote)
    (remote / "group_data").mkdir()
    for name in ("pyproject.toml", "deploy.py", "inventory.py",
                 "group_data/@local.py.example", "group_data/workstation.py.example"):
        (remote / name).write_text(f"# {name}\n", encoding="utf-8")
    git("add", ".", cwd=remote)
    git("commit", "-m", "Fixture", cwd=remote)
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in ("git", "sh", "cat", "mkdir", "mktemp", "ln", "rm", "cp"):
        (bin_dir / command).symlink_to(shutil.which(command))
    executable(bin_dir / "id", 'printf "%s\\n" "${TEST_UID:-1000}"\n')
    uv = tmp_path / "fake-uv"
    executable(uv, 'printf "%s|%s\\n" "$PWD" "$*" >> "$TEST_LOG"\n'
                   '[ "${FAIL_UV:-0}" = 0 ]\n')
    (bin_dir / "uv").symlink_to(uv)
    executable(bin_dir / "sudo", 'printf "sudo %s\\n" "$*" >> "$TEST_LOG"\nexec "$@"\n')
    executable(bin_dir / "apt-get", 'case "$1" in\n'
               '  update) exit "${FAIL_APT:-0}" ;;\n'
               '  install) cp "$TEST_UV" "$TEST_BIN/uv" ;;\n'
               '  *) exit 99 ;;\nesac\n')
    log = tmp_path / "calls"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{remote.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", ORIGIN)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("TEST_LOG", str(log))
    monkeypatch.setenv("TEST_UV", str(uv))
    monkeypatch.setenv("TEST_BIN", str(bin_dir))
    return home, remote, bin_dir, log


def run_installer(*args, source=None):
    """Execute through stdin, just like curl | sh."""
    return subprocess.run(
        ["/bin/sh", "-s", "--", *args],
        input=SCRIPT.read_text(encoding="utf-8") if source is None else source,
        capture_output=True, text=True, check=False,
    )


def test_fresh_install_and_repeat_preserve_local_data(sandbox):
    home, remote, _, log = sandbox
    destination = home / "pyinfra-toolkit"
    result = run_installer()
    assert result.returncode == 0, result.stderr
    original_head = git("rev-parse", "HEAD", cwd=destination)
    for name in ("@local.py", "workstation.py"):
        path = destination / "group_data" / name
        assert path.read_bytes() == (remote / "group_data" / f"{name}.example").read_bytes()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    config = destination / "group_data" / "@local.py"
    config.write_text("# local settings\n", encoding="utf-8")
    vault = destination / "secrets.json.gpg"
    vault.write_bytes(b"synthetic encrypted fixture")
    git("commit", "--allow-empty", "-m", "New remote revision", cwd=remote)
    second = run_installer()
    assert second.returncode == 0, second.stderr
    assert config.read_text(encoding="utf-8") == "# local settings\n"
    assert vault.read_bytes() == b"synthetic encrypted fixture"
    assert git("rev-parse", "HEAD", cwd=destination) == original_head
    assert log.read_text(encoding="utf-8").splitlines() == [
        f"{destination}|sync --inexact", f"{destination}|sync --inexact",
    ]


def test_custom_directory_and_dev(sandbox):
    home, _, _, log = sandbox
    destination = home / "custom path"
    result = run_installer("--dir", str(destination), "--dev", "--no-apt")
    assert result.returncode == 0, result.stderr
    assert (destination / "group_data" / "workstation.py").is_file()
    assert log.read_text(encoding="utf-8").strip() == f"{destination}|sync --inexact --extra dev"


def test_missing_prerequisite_installs_only_missing_package(sandbox):
    _, _, bin_dir, log = sandbox
    (bin_dir / "uv").unlink()
    result = run_installer()
    assert result.returncode == 0, result.stderr
    assert log.read_text(encoding="utf-8").splitlines()[:2] == [
        "sudo apt-get update", "sudo apt-get install -y -- uv",
    ]


def test_no_apt_missing_prerequisite_has_no_side_effects(sandbox):
    home, _, bin_dir, log = sandbox
    (bin_dir / "uv").unlink()
    result = run_installer("--no-apt")
    assert result.returncode != 0
    assert not (home / "pyinfra-toolkit").exists()
    assert not log.exists()


def test_apt_failure_stops_before_clone(sandbox, monkeypatch):
    home, _, bin_dir, log = sandbox
    (bin_dir / "uv").unlink()
    monkeypatch.setenv("FAIL_APT", "1")
    assert run_installer().returncode != 0
    assert not (home / "pyinfra-toolkit").exists()
    assert log.read_text(encoding="utf-8").splitlines() == ["sudo apt-get update"]


def test_uv_failure_does_not_seed_config_and_retry_works(sandbox, monkeypatch):
    home, _, _, _ = sandbox
    monkeypatch.setenv("FAIL_UV", "1")
    assert run_installer().returncode != 0
    destination = home / "pyinfra-toolkit"
    assert (destination / ".git").exists()
    assert not (destination / "group_data" / "@local.py").exists()
    monkeypatch.delenv("FAIL_UV")
    assert run_installer().returncode == 0
    assert (destination / "group_data" / "@local.py").exists()


@pytest.mark.parametrize("foreign_git", [False, True])
def test_unrelated_destination_is_not_modified(sandbox, foreign_git):
    home, _, _, log = sandbox
    destination = home / "pyinfra-toolkit"
    destination.mkdir()
    marker = destination / "keep"
    marker.write_text("untouched", encoding="utf-8")
    if foreign_git:
        git("init", cwd=destination)
        git("remote", "add", "origin", "https://example.invalid/other.git", cwd=destination)
    assert run_installer().returncode != 0
    assert marker.read_text(encoding="utf-8") == "untouched"
    assert not log.exists()


def test_root_help_invalid_and_truncated_input_are_safe(sandbox, monkeypatch):
    home, _, _, log = sandbox
    assert run_installer("--help").returncode == 0
    assert run_installer("--unknown").returncode != 0
    assert run_installer("--dir").returncode != 0
    source = SCRIPT.read_text(encoding="utf-8")
    assert run_installer(source=source.rsplit("}", 1)[0]).returncode != 0
    monkeypatch.setenv("TEST_UID", "0")
    assert run_installer().returncode != 0
    assert not (home / "pyinfra-toolkit").exists()
    assert not log.exists()


def test_clone_failure_does_not_sync(sandbox, monkeypatch):
    home, _, _, log = sandbox
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "none")
    result = run_installer()
    assert result.returncode != 0
    assert not (home / "pyinfra-toolkit" / "group_data" / "@local.py").exists()
    assert not log.exists()
