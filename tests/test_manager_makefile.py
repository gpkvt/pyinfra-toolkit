"""Exercise desktop build shortcuts without Cargo or native COSMIC libraries."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps/pyinfra-manager"


@pytest.fixture(name="manager_checkout")
def manager_checkout_fixture(tmp_path, monkeypatch):
    """Use a disposable checkout, fake Cargo and a private home directory."""
    app = tmp_path / "apps/pyinfra-manager"
    app.mkdir(parents=True)
    shutil.copyfile(APP / "Makefile", app / "Makefile")
    shutil.copytree(APP / "resources", app / "resources")
    shutil.copyfile(ROOT / "Makefile", tmp_path / "Makefile")
    home = tmp_path / "home"
    home.mkdir()
    log = tmp_path / "cargo.log"
    cargo = tmp_path / "fake-cargo"
    cargo.write_text(
        '#!/bin/sh\nset -eu\nprintf "%s\\n" "$*" >> "$CARGO_LOG"\n'
        'if [ "${FAIL_BUILD:-}" = 1 ]; then exit 1; fi\n'
        'if [ "$*" = "build --locked --release" ]; then\n'
        '  mkdir -p "$CARGO_TARGET_DIR/release"\n'
        '  printf "binary\\n" > "$CARGO_TARGET_DIR/release/pyinfra-manager"\n'
        'fi\n', encoding="utf-8",
    )
    cargo.chmod(0o755)
    for key in ("MAKEFLAGS", "MFLAGS", "PREFIX", "DESTDIR", "CARGO_TARGET_DIR", "FAIL_BUILD"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CARGO_LOG", str(log))
    monkeypatch.setenv("CARGO", str(cargo))
    return app, home, log


def run_make(directory, *args, check=True):
    return subprocess.run(
        ["make", "--no-print-directory", "-C", str(directory), *args],
        capture_output=True, text=True, check=check,
    )


@pytest.mark.parametrize(("target", "commands"), [
    ("build", ["build --locked --release"]),
    ("debug", ["build --locked"]),
    ("run", ["run --locked"]),
    ("fmt", ["fmt --all"]),
    ("type-check", ["check --locked --all-targets"]),
    ("lint", ["clippy --locked --all-targets -- -D warnings"]),
    ("test", ["test --locked"]),
    ("check", ["fmt --all -- --check", "clippy --locked --all-targets -- -D warnings", "test --locked"]),
    ("clean", ["clean"]),
    ("upgrade", ["update"]),
])
def test_manager_targets(manager_checkout, target, commands):
    app, _, log = manager_checkout
    run_make(app, target)
    assert log.read_text(encoding="utf-8").splitlines() == commands


def test_default_target_and_root_shortcuts(manager_checkout):
    app, _, log = manager_checkout
    assert "Available targets:" in run_make(app).stdout
    assert not log.exists()
    root = app.parents[1]
    run_make(root, "manager")
    run_make(root, "manager-check")
    assert log.read_text(encoding="utf-8").splitlines() == [
        "build --locked --release", "fmt --all -- --check", "clippy --locked --all-targets -- -D warnings", "test --locked",
    ]


@pytest.mark.parametrize("staged", [False, True])
def test_install_and_uninstall_preserve_unrelated_files(manager_checkout, staged):
    app, home, _ = manager_checkout
    args = ["CARGO_TARGET_DIR=custom target"]
    prefix = home / ".local"
    if staged:
        stage = app / "staging"
        args.extend(["PREFIX=/usr", f"DESTDIR={stage}"])
        prefix = stage / "usr"
    files = {
        prefix / "bin/pyinfra-manager": (b"binary\n", 0o755),
        prefix / "share/applications/org.pyinfra.Manager.desktop": (
            (app / "resources/org.pyinfra.Manager.desktop").read_bytes(), 0o644,
        ),
        prefix / "share/metainfo/org.pyinfra.Manager.metainfo.xml": (
            (app / "resources/org.pyinfra.Manager.metainfo.xml").read_bytes(), 0o644,
        ),
        prefix / "share/icons/hicolor/scalable/apps/org.pyinfra.Manager.svg": (
            (app / "resources/org.pyinfra.Manager.svg").read_bytes(), 0o644,
        ),
    }
    backup = home / ".local/state/pyinfra-manager/backups/settings.bak"
    backup.parent.mkdir(parents=True)
    backup.write_text("preserve", encoding="utf-8")
    run_make(app, "install", *args)
    for file_path, (content, mode) in files.items():
        assert file_path.read_bytes() == content
        assert file_path.stat().st_mode & 0o777 == mode
    unrelated = prefix / "bin/unrelated"
    unrelated.write_text("keep", encoding="utf-8")
    unrelated_icon = prefix / "share/icons/hicolor/scalable/apps/unrelated.svg"
    unrelated_icon.write_text("keep", encoding="utf-8")
    timestamps = {file_path: file_path.stat().st_mtime_ns for file_path in files}
    run_make(app, "install", *args)
    assert all(file_path.stat().st_mtime_ns == stamp for file_path, stamp in timestamps.items())
    for _ in range(2):
        run_make(app, "uninstall", *args)
        assert all(not file_path.exists() for file_path in files)
        assert unrelated.read_text(encoding="utf-8") == "keep"
        assert unrelated_icon.read_text(encoding="utf-8") == "keep"
        assert backup.read_text(encoding="utf-8") == "preserve"
    if staged:
        assert not (home / ".local/bin/pyinfra-manager").exists()
        assert not (home / ".local/share/icons/hicolor/scalable/apps/org.pyinfra.Manager.svg").exists()


def test_failed_build_does_not_install(manager_checkout, monkeypatch):
    app, home, _ = manager_checkout
    monkeypatch.setenv("FAIL_BUILD", "1")
    assert run_make(app, "install", check=False).returncode != 0
    assert not (home / ".local/bin/pyinfra-manager").exists()
    assert not (home / ".local/share/icons/hicolor/scalable/apps/org.pyinfra.Manager.svg").exists()


def write_tool(directory, name, body):
    """Shadow a system tool, so that tests never touch real processes."""
    directory.mkdir(exist_ok=True)
    tool = directory / name
    tool.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    tool.chmod(0o755)
    return tool


def test_root_install_pulls_syncs_and_installs(manager_checkout, monkeypatch, tmp_path):
    app, home, _ = manager_checkout
    log = tmp_path / "tools.log"
    tools = tmp_path / "tools"
    for name in ("git", "uv"):
        write_tool(tools, name, f'echo "{name} $*" >> "{log}"\n')
    write_tool(tools, "pgrep", "exit 1\n")
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    for name in ("UPDATE", "UV"):
        monkeypatch.delenv(name, raising=False)
    root = app.parents[1]
    assert "Pyinfra Manager is not running." in run_make(root, "install").stdout
    assert log.read_text(encoding="utf-8").splitlines() == ["git pull --ff-only", "uv sync --extra dev"]
    assert (home / ".local/bin/pyinfra-manager").exists()
    log.unlink()
    run_make(root, "install", "UPDATE=0")
    assert log.read_text(encoding="utf-8").splitlines() == ["uv sync --extra dev"]


def test_restart_leaves_a_busy_manager_alone(manager_checkout, monkeypatch, tmp_path):
    app, _, _ = manager_checkout
    tools = tmp_path / "tools"
    # Report one Manager and one child. An invalid process ID keeps real processes safe.
    write_tool(tools, "pgrep", "echo not-a-pid\n")
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    result = run_make(app, "restart")
    assert "Pyinfra Manager is busy" in result.stdout
    assert "Restarting" not in result.stdout
