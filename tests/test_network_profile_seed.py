"""Private NetworkManager keyfile seeding safety boundary tests."""

import io
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import network_profile_seed as seed_module

PAYLOAD = b"[connection]\nid=synthetic\n"


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    path.chmod(0o700)
    return path


def test_inspect_rejects_symlinked_ancestor(tmp_path):
    real = private_directory(tmp_path / "real")
    private_directory(real / "profiles")
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="ancestor"):
        seed_module.inspect(alias / "profiles" / "profile.nmconnection", PAYLOAD)


@pytest.mark.parametrize("mode", [0o777, 0o775, 0o702, 0o720])
def test_inspect_rejects_group_or_other_writable_profile_directory(tmp_path, mode):
    parent = private_directory(tmp_path / "profiles")
    parent.chmod(mode)
    with pytest.raises(ValueError, match="directory"):
        seed_module.inspect(parent / "profile.nmconnection", PAYLOAD)


def test_inspect_rejects_directory_owned_by_another_uid(tmp_path, monkeypatch):
    parent = private_directory(tmp_path / "profiles")
    real_getuid = os.getuid
    monkeypatch.setattr(seed_module.os, "getuid", lambda: real_getuid() + 1)
    with pytest.raises(ValueError, match="directory"):
        seed_module.inspect(parent / "profile.nmconnection", PAYLOAD)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "wrong-mode", "directory"])
def test_inspect_rejects_unsafe_existing_profile_files(tmp_path, kind):
    parent = private_directory(tmp_path / "profiles")
    path = parent / "profile.nmconnection"
    source = parent / "source"
    source.write_bytes(PAYLOAD)
    source.chmod(0o600)
    if kind == "symlink":
        path.symlink_to(source)
    elif kind == "hardlink":
        os.link(source, path)
    elif kind == "wrong-mode":
        source.chmod(0o640)
        path = source
    else:
        path.mkdir()
    with pytest.raises(ValueError, match="Unsafe"):
        seed_module.inspect(path, PAYLOAD)


def test_inspect_detects_changed_content_without_mutating_target(tmp_path):
    parent = private_directory(tmp_path / "profiles")
    path = parent / "profile.nmconnection"
    path.write_bytes(b"existing")
    path.chmod(0o600)
    before = path.stat().st_mtime_ns
    with pytest.raises(ValueError, match="Conflicting"):
        seed_module.inspect(path, PAYLOAD)
    assert path.read_bytes() == b"existing"
    assert path.stat().st_mtime_ns == before


def test_seed_handles_concurrent_creation_without_overwriting(tmp_path, monkeypatch):
    parent = private_directory(tmp_path / "profiles")
    path = parent / "profile.nmconnection"

    def concurrent_link(_temporary, destination):
        Path(destination).write_bytes(b"created-by-another-process")
        raise FileExistsError(destination)

    monkeypatch.setattr(seed_module.os, "link", concurrent_link)
    with pytest.raises(FileExistsError):
        seed_module.seed(path, PAYLOAD)
    assert path.read_bytes() == b"created-by-another-process"
    assert not list(parent.glob(".pyinfra-network-*"))


def run_main(monkeypatch, capsys, tmp_path, mode, payload=PAYLOAD):
    path = tmp_path / "profiles" / "profile.nmconnection"
    private_directory(path.parent)
    monkeypatch.setattr(seed_module.sys, "argv", ["network-profile-seed", mode, str(path)])
    monkeypatch.setattr(seed_module.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(payload)))
    result = seed_module.main()
    return result, capsys.readouterr(), path


def test_main_status_is_read_only_and_apply_is_idempotent(tmp_path, monkeypatch, capsys):
    result, output, path = run_main(monkeypatch, capsys, tmp_path, "status")
    assert result == 0 and output.out == "needed\n" and not path.exists()
    result, output, path = run_main(monkeypatch, capsys, tmp_path, "apply")
    assert result == 0 and output.out == "" and path.read_bytes() == PAYLOAD
    before = path.stat().st_mtime_ns
    result, output, path = run_main(monkeypatch, capsys, tmp_path, "apply")
    assert result == 0 and output.out == "" and path.stat().st_mtime_ns == before


@pytest.mark.parametrize("mode,payload", [("status", b""), ("status", b"bad\0payload")])
def test_main_status_reports_invalid_payload_without_leaking_it(tmp_path, monkeypatch, capsys, mode, payload):
    result, output, path = run_main(monkeypatch, capsys, tmp_path, mode, payload)
    assert result == 0 and output.out == "invalid\n" and output.err == ""
    assert not path.exists()


def test_main_apply_failure_uses_generic_error_and_preserves_no_secret(tmp_path, monkeypatch, capsys):
    result, output, path = run_main(monkeypatch, capsys, tmp_path, "invalid", b"SYNTHETIC_SECRET")
    assert result == 1 and output.out == ""
    assert output.err == "Cannot safely create NetworkManager profile; inspect privately.\n"
    assert "SYNTHETIC_SECRET" not in output.err
    assert not path.exists()
