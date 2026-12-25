"""Exercise the piped installer with an isolated Git repository and fake uv/APT."""

import errno
import fcntl
import os
import pty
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
                 "group_data/@local.py.example", "group_data/workstation.py.example",
                 "group_data/server.py.example",
                 "group_data/apt-sync-exclude.txt.example"):
        (remote / name).write_text(f"# {name}\n", encoding="utf-8")
    (remote / "secrets.json.gpg.example").write_text(
        '{"shared": {}, "hosts": {"@local": {"example": "REPLACE_ME"}}}\n', encoding="utf-8",
    )
    git("add", ".", cwd=remote)
    git("commit", "-m", "Fixture", cwd=remote)
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in ("git", "sh", "cat", "mkdir", "mktemp", "ln", "rm", "cp", "flock", "tr"):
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
    for name in ("@local.py", "workstation.py", "server.py", "apt-sync-exclude.txt"):
        path = destination / "group_data" / name
        assert path.read_bytes() == (remote / "group_data" / f"{name}.example").read_bytes()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    config = destination / "group_data" / "@local.py"
    config.write_text("# local settings\n", encoding="utf-8")
    server_config = destination / "group_data" / "server.py"
    server_config.write_text("# server settings\n", encoding="utf-8")
    exclusions = destination / "group_data" / "apt-sync-exclude.txt"
    exclusions.write_text("custom-package\n", encoding="utf-8")
    plaintext = destination / "secrets.json"
    assert plaintext.read_bytes() == (remote / "secrets.json.gpg.example").read_bytes()
    assert stat.S_IMODE(plaintext.stat().st_mode) == 0o600
    assert not (destination / "secrets.json.gpg").exists()
    assert "REPLACE_ME" not in result.stdout + result.stderr
    plaintext.unlink()
    vault = destination / "secrets.json.gpg"
    vault.write_bytes(b"synthetic encrypted fixture")
    git("commit", "--allow-empty", "-m", "New remote revision", cwd=remote)
    second = run_installer()
    assert second.returncode == 0, second.stderr
    assert config.read_text(encoding="utf-8") == "# local settings\n"
    assert server_config.read_text(encoding="utf-8") == "# server settings\n"
    assert vault.read_bytes() == b"synthetic encrypted fixture"
    assert not plaintext.exists()
    assert exclusions.read_text(encoding="utf-8") == "custom-package\n"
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
    assert (destination / "group_data" / "server.py").is_file()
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
    assert not (destination / "group_data" / "server.py").exists()
    assert not (destination / "secrets.json").exists()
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


@pytest.mark.parametrize("encrypted", [False, True])
def test_existing_plaintext_is_preserved_without_disclosure(sandbox, encrypted):
    home, _, _, _ = sandbox
    assert run_installer().returncode == 0
    destination = home / "pyinfra-toolkit"
    plaintext = destination / "secrets.json"
    marker = "synthetic-private-value-6e7c12"
    plaintext.write_text(marker, encoding="utf-8")
    vault = destination / "secrets.json.gpg"
    if encrypted:
        vault.write_bytes(b"existing ciphertext")
    result = run_installer()
    assert result.returncode == 0, result.stderr
    assert plaintext.read_text(encoding="utf-8") == marker
    assert marker not in result.stdout + result.stderr
    assert vault.exists() == encrypted
    if encrypted:
        assert vault.read_bytes() == b"existing ciphertext"


def test_missing_secrets_example_fails_before_initialization(sandbox):
    home, remote, _, log = sandbox
    git("rm", "secrets.json.gpg.example", cwd=remote)
    git("commit", "-m", "Missing example", cwd=remote)
    result = run_installer()
    assert result.returncode != 0
    destination = home / "pyinfra-toolkit"
    assert not (destination / "secrets.json").exists()
    assert not (destination / "group_data" / "@local.py").exists()
    assert not log.exists()


def test_active_vault_writer_blocks_template_creation(sandbox):
    home, _, _, _ = sandbox
    assert run_installer().returncode == 0
    destination = home / "pyinfra-toolkit"
    (destination / "secrets.json").unlink()
    descriptor = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = run_installer()
        assert result.returncode != 0
        assert not (destination / "secrets.json").exists()
        assert not (destination / "secrets.json.gpg").exists()
    finally:
        os.close(descriptor)
    assert run_installer().returncode == 0


def test_dangling_vault_symlink_is_not_replaced(sandbox):
    home, _, _, _ = sandbox
    assert run_installer().returncode == 0
    destination = home / "pyinfra-toolkit"
    (destination / "secrets.json").unlink()
    vault = destination / "secrets.json.gpg"
    vault.symlink_to(destination / "missing-vault")
    assert run_installer().returncode != 0
    assert vault.is_symlink()
    assert not (destination / "secrets.json").exists()


def test_plain_progress_and_next_steps_reflect_state(sandbox, monkeypatch):
    home, _, _, _ = sandbox
    monkeypatch.setenv("TERM", "xterm-256color")
    result = run_installer()
    assert result.returncode == 0, result.stderr
    assert "\x1b" not in result.stdout + result.stderr
    assert all(f"[{number}/5]" in result.stdout for number in range(1, 6))
    assert "NEW      group_data/@local.py" in result.stdout
    assert "bash files/scripts/gpg-vault encrypt" in result.stdout
    assert "Installation complete" in result.stdout
    assert "No deployment has been run." in result.stdout
    destination = home / "pyinfra-toolkit"
    (destination / "secrets.json").unlink()
    (destination / "secrets.json.gpg").write_bytes(b"synthetic ciphertext")
    second = run_installer()
    assert second.returncode == 0, second.stderr
    assert "KEEP     group_data/@local.py" in second.stdout
    assert "KEEP     secrets.json.gpg" in second.stdout
    assert "bash files/scripts/gpg-vault edit" in second.stdout
    assert "bash files/scripts/gpg-vault encrypt" not in second.stdout
    assert "NEW " not in second.stdout


def test_failed_stage_never_reports_completion(sandbox, monkeypatch):
    home, _, _, _ = sandbox
    monkeypatch.setenv("FAIL_UV", "1")
    result = run_installer()
    assert result.returncode != 0
    assert "ERROR" in result.stderr
    assert "Python environment setup failed" in result.stderr
    assert "[3/5]" in result.stdout
    assert "[4/5]" not in result.stdout
    assert "Installation complete" not in result.stdout
    destination = home / "pyinfra-toolkit"
    assert not (destination / "group_data" / "@local.py").exists()
    assert not (destination / "secrets.json").exists()


@pytest.mark.parametrize(("term", "no_color", "args", "colored"), [
    ("xterm-256color", None, (), True),
    ("xterm-256color", "1", (), False),
    ("xterm-256color", None, ("--no-color",), False),
    ("dumb", None, (), False),
])
def test_terminal_colors(sandbox, monkeypatch, term, no_color, args, colored):
    home, _, _, _ = sandbox
    monkeypatch.setenv("TERM", term)
    monkeypatch.delenv("NO_COLOR", raising=False)
    if no_color is not None:
        monkeypatch.setenv("NO_COLOR", no_color)
    # Use an unrelated destination to keep the PTY output small and avoid side effects.
    destination = home / "unrelated"
    destination.mkdir()
    master, slave = pty.openpty()
    try:
        try:
            result = subprocess.run(
                ["/bin/sh", "-s", "--", "--dir", str(destination), *args],
                input=SCRIPT.read_bytes(), stdout=slave, stderr=slave,
                check=False, timeout=10,
            )
        finally:
            os.close(slave)
        output = bytearray()
        while True:
            try:
                chunk = os.read(master, 4096)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                break
            if not chunk:
                break
            output.extend(chunk)
    finally:
        os.close(master)
    assert result.returncode != 0
    assert (b"\x1b[" in output) == colored
    assert b"ERROR" in output


def test_displayed_destination_escapes_control_characters(sandbox):
    home, _, _, log = sandbox
    destination = home / "unexpected\x1b[2J\npath"
    destination.mkdir()
    result = run_installer("--dir", str(destination))
    assert result.returncode != 0
    assert "\x1b" not in result.stdout + result.stderr
    assert "unexpected?[2J?path" in result.stdout + result.stderr
    assert not log.exists()


@pytest.mark.parametrize("remote_only", [False, True])
def test_proton_recovery_precedes_placeholder_creation(sandbox, tmp_path, remote_only):
    home, _, bin_dir, _ = sandbox
    settings = tmp_path / "proton settings.json"
    settings.touch()
    executable(bin_dir / "uv", r'''
if [ "$1" = sync ]; then exit 0; fi
[ "$#" -eq 7 ] && [ "$1" = run ] && [ "$2" = --no-sync ] &&
    [ "$3" = python ] && [ "$4" = scripts/config-backup.py ] &&
    [ "$5" = --settings ] && [ -f "$6" ] || exit 99
[ ! -e group_data/@local.py ] && [ ! -e secrets.json ] || exit 98
case "$7" in
    restore)
        printf 'username = "recovered"\n' > group_data/@local.py
        printf 'desktop = {}\n' > group_data/workstation.py
        printf 'encrypted fixture\n' > secrets.json.gpg
        ;;
    remote-only)
        printf '%s\n' "$6" > .pyinfra-remote-inventory
        ;;
    *) exit 97 ;;
esac
''')
    flags = ["--proton-inventory", str(settings)]
    if remote_only:
        flags.append("--remote-only")
    result = run_installer(*flags)
    assert result.returncode == 0, result.stderr
    destination = home / "pyinfra-toolkit"
    assert not (destination / "secrets.json").exists()
    assert (destination / ".pyinfra-remote-inventory").exists() is remote_only
    assert (destination / "secrets.json.gpg").exists() is not remote_only
    assert (destination / "group_data/@local.py").exists() is not remote_only
    assert not (destination / "group_data/apt-sync-exclude.txt").exists()
    if remote_only:
        assert "INVENTORY=protondrive" in result.stdout
        assert "gpg-vault encrypt" not in result.stdout
    else:
        assert (destination / "group_data/@local.py").read_text(encoding="utf-8") == 'username = "recovered"\n'


def test_failed_proton_recovery_never_seeds_placeholders(sandbox, tmp_path):
    home, _, bin_dir, _ = sandbox
    settings = tmp_path / "settings.json"
    settings.touch()
    executable(bin_dir / "uv", '[ "$1" = sync ] || exit 7\n')
    result = run_installer("--proton-inventory", str(settings))
    assert result.returncode != 0
    assert "Proton Drive configuration recovery failed" in result.stderr
    destination = home / "pyinfra-toolkit"
    assert not (destination / "group_data/@local.py").exists()
    assert not (destination / "secrets.json").exists()
    assert not (destination / "secrets.json.gpg").exists()
    assert "Installation complete" not in result.stdout


def test_repeated_remote_only_install_does_not_seed_local_configuration(sandbox):
    home, _, bin_dir, _ = sandbox
    assert run_installer().returncode == 0
    destination = home / "pyinfra-toolkit"
    for name in ("group_data/@local.py", "group_data/workstation.py", "group_data/server.py",
                 "group_data/apt-sync-exclude.txt", "secrets.json"):
        (destination / name).unlink()
    (destination / ".pyinfra-remote-inventory").write_text("/fixture/settings.json\n", encoding="utf-8")
    executable(bin_dir / "uv", r'''
if [ "$1" = sync ]; then exit 0; fi
[ "$*" = "run --no-sync python scripts/config-backup.py remote-only" ]
''')
    result = run_installer()
    assert result.returncode == 0, result.stderr
    assert not (destination / "group_data/@local.py").exists()
    assert not (destination / "group_data/server.py").exists()
    assert not (destination / "secrets.json").exists()
    assert "INVENTORY=protondrive" in result.stdout
