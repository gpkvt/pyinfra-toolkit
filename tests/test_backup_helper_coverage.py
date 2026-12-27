"""Exercise backup helper entrypoints, private paths and concurrent changes."""

from dataclasses import dataclass
import grp
import io
import os
from pathlib import Path
import runpy
import sys

import pytest

from helpers import rclone_config, restic_password


GROUP = grp.getgrgid(os.getgid()).gr_name
PASSWORD = b"synthetic-private-password-83\n"
REMOTE = b"[custom]\ntype = protondrive\npassword = synthetic-private-token-32\n"


@dataclass(frozen=True)
class PrivateCliRequest:
    """One private backup helper CLI invocation for isolated test execution."""

    module: object
    path: Path
    mode: str
    payload: bytes = b""
    group: str = GROUP


def invoke(monkeypatch, capsys, request):
    """Run the real script entrypoint in-process so coverage sees the CLI branches."""
    args = [request.module.__file__, request.mode, str(request.path)]
    if request.module is rclone_config:
        args.append("custom")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "argv", [*args, request.group])
        patch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(request.payload), encoding="utf-8"))
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(request.module.__file__, run_name="__main__")
    output = capsys.readouterr()
    assert PASSWORD.decode().strip() not in output.out + output.err
    assert "synthetic-private-token-32" not in output.out + output.err
    return exit_info.value.code, output.out.strip(), output.err

@pytest.mark.parametrize("module,payload", [(rclone_config, REMOTE), (restic_password, PASSWORD)], ids=["rclone", "restic"])
def test_private_cli_lifecycle(monkeypatch, capsys, tmp_path, module, payload):
    path = tmp_path / "private" / "config"
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "status", payload))[:2] == (0, "needed")
    assert not path.parent.exists()
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "apply", payload)) == (0, "", "")
    assert path.read_bytes() == payload
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    original = path.stat()
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "status", payload))[:2] == (0, "current")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "apply", payload)) == (0, "", "")
    assert path.stat().st_mtime_ns == original.st_mtime_ns
    assert path.stat().st_ino == original.st_ino
    path.chmod(0o644)
    path.parent.chmod(0o755)
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "status", payload))[:2] == (0, "needed")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "apply", payload)) == (0, "", "")
    assert path.read_bytes() == payload
    assert path.stat().st_mtime_ns == original.st_mtime_ns
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "unknown", payload))[0] == 1
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "status", payload, group="invalid-group-coverage"))[:2] == (0, "invalid")


@pytest.mark.parametrize("module", [rclone_config, restic_password], ids=["rclone", "restic"])
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "directory", "foreign", "ancestor"])
def test_reject_unsafe_paths(monkeypatch, capsys, tmp_path, module, kind):
    path = tmp_path / "config" / "private" / "file"
    path.parent.mkdir(parents=True)
    target = tmp_path / "target"
    target.write_bytes(b"keep")
    if kind == "symlink":
        path.symlink_to(target)
    elif kind == "hardlink":
        os.link(target, path)
    elif kind == "directory":
        path.mkdir()
    elif kind == "foreign":
        path.write_bytes(b"keep")
        monkeypatch.setattr(os, "getuid", lambda: target.stat().st_uid + 1)
    else:
        path.parent.rmdir()
        path.parent.parent.rmdir()
        destination = tmp_path / "real"
        destination.mkdir()
        path.parent.parent.symlink_to(destination, target_is_directory=True)
    payload = REMOTE if module is rclone_config else PASSWORD
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "status", payload))[:2] == (0, "invalid")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(module, path, "apply", payload))[0] == 1
    assert target.read_bytes() == b"keep"
    if kind == "ancestor":
        assert not (destination / "private").exists()
    elif kind == "directory":
        assert path.is_dir()
    else:
        assert path.read_bytes() == b"keep"


@pytest.mark.parametrize("original", [b"[DEFAULT]\nkey = value\n", b"[custom]\ntype = local\n", b"not ini", b"\xff"],
                         ids=["defaults", "backend", "malformed", "encoding"])
def test_rclone_rejects_invalid_existing_config(monkeypatch, capsys, tmp_path, original):
    path = tmp_path / "rclone" / "config"
    path.parent.mkdir()
    path.write_bytes(original)
    assert invoke(monkeypatch, capsys, PrivateCliRequest(rclone_config, path, "status"))[:2] == (0, "invalid")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(rclone_config, path, "apply", REMOTE))[0] == 1
    assert path.read_bytes() == original


def test_rclone_appends_without_reformatting(tmp_path):
    path = tmp_path / "rclone" / "config"
    path.parent.mkdir()
    original = b"# keep\n[other]\ntype = local\n"
    path.write_bytes(original)
    rclone_config.seed_config(path, "custom", os.getgid(), REMOTE)
    assert path.read_bytes() == original + b"\n\n" + REMOTE
    assert not list(path.parent.glob(".rclone-*"))


@pytest.mark.parametrize("change", ["replace", "remove", "create"])
def test_rclone_refuses_concurrent_changes(monkeypatch, tmp_path, change):
    path = tmp_path / "rclone" / "config"
    path.parent.mkdir()
    if change != "create":
        path.write_bytes(b"[other]\ntype = local\n")
    fsync = os.fsync
    concurrent = b"[other]\ntype = local\n# concurrent edit\n"

    def update(fd):
        fsync(fd)
        if change == "remove":
            path.unlink()
        else:
            path.write_bytes(concurrent)

    monkeypatch.setattr(os, "fsync", update)
    with pytest.raises((ValueError, FileExistsError)):
        rclone_config.seed_config(path, "custom", os.getgid(), REMOTE)
    if change == "remove":
        assert not path.exists()
    else:
        assert path.read_bytes() == concurrent
    assert not list(path.parent.glob(".rclone-*"))


@pytest.mark.parametrize("payload", [b"", b"\n", b" \t\n", b"missing-newline", b"a\nb\n", b"a\r\n", b"a\0\n"],
                         ids=["empty", "blank", "whitespace", "newline", "multiline", "cr", "nul"])
def test_restic_refuses_invalid_payload(monkeypatch, capsys, tmp_path, payload):
    path = tmp_path / "restic" / "password"
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "status", payload))[:2] == (0, "invalid")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "apply", payload))[0] == 1
    assert not path.parent.exists()


def test_restic_manual_and_conflicting_password(monkeypatch, capsys, tmp_path):
    path = tmp_path / "restic" / "password"
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "manual-status"))[:2] == (0, "missing")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "manual-apply"))[0] == 1
    path.parent.mkdir()
    path.write_bytes(b"\n")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "manual-status"))[:2] == (0, "missing")
    path.write_bytes(PASSWORD)
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "status", b"different\n"))[:2] == (0, "mismatch")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "apply", b"different\n"))[0] == 1
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "manual-apply")) == (0, "", "")
    assert invoke(monkeypatch, capsys, PrivateCliRequest(restic_password, path, "manual-status"))[:2] == (0, "current")
    assert path.read_bytes() == PASSWORD


@pytest.mark.parametrize("change", ["replace", "remove"])
def test_restic_refuses_concurrent_password_changes(monkeypatch, tmp_path, change):
    path = tmp_path / "restic" / "password"
    path.parent.mkdir(mode=0o755)
    path.write_bytes(PASSWORD)
    chown = os.chown

    def update(target, uid, gid):
        chown(target, uid, gid)
        if Path(target) == path.parent:
            if change == "remove":
                path.unlink()
            else:
                path.write_bytes(b"different\n")

    monkeypatch.setattr(os, "chown", update)
    with pytest.raises(ValueError):
        restic_password.apply_password(path, os.getgid(), None if change == "remove" else PASSWORD)
    if change == "remove":
        assert not path.exists()
    else:
        assert path.read_bytes() == b"different\n"
    assert not list(path.parent.glob(".password-*"))
