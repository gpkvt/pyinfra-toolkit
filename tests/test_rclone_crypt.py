"""Isolated crypt configuration behavior."""
import pytest

from helpers import rclone_crypt as crypt


def test_preview_apply_noop_and_conflict(tmp_path, monkeypatch):
    folder = tmp_path / "rclone"
    path = folder / "rclone.conf"
    settings = {"remotes": {"archive": {"remote": "/mnt/archive"}}}
    secrets = {"remotes": {"archive": {"password": "fixture-password"}}}
    monkeypatch.setattr(crypt, "obscure", lambda *_: "opaque")
    monkeypatch.setattr(crypt, "matches", lambda encoded, clear: encoded == "opaque" and clear == "fixture-password")
    assert crypt.reconcile(path, settings, secrets)
    assert not folder.exists()
    assert crypt.reconcile(path, settings, secrets, True)
    original = path.read_bytes()
    assert b"fixture-password" not in original
    assert path.stat().st_mode & 0o777 == 0o600
    assert not crypt.reconcile(path, settings, secrets, True)
    with pytest.raises(ValueError):
        crypt.reconcile(path, settings, {"remotes": {"archive": {"password": "wrong"}}}, True)
    assert path.read_bytes() == original


def test_dependency_and_preservation(tmp_path, monkeypatch):
    path = tmp_path / "rclone.conf"
    settings = {"remotes": {"archive": {"remote": "storage:archive"}}}
    secrets = {"remotes": {"archive": {"password": "fixture"}}}
    with pytest.raises(ValueError):
        crypt.reconcile(path, settings, secrets, True)
    raw = b"# retain comment\n[storage]\ntype = local\n"
    path.write_bytes(raw)
    path.chmod(0o600)
    monkeypatch.setattr(crypt, "obscure", lambda *_: "opaque")
    assert crypt.reconcile(path, settings, secrets, True)
    assert path.read_bytes().startswith(raw)


def test_refuse_plaintext_conversion(tmp_path):
    path = tmp_path / "rclone.conf"
    path.write_text("[storage]\ntype = local\n")
    path.chmod(0o600)
    settings = {"encrypted": True, "remotes": {"archive": {"remote": "storage:archive"}}}
    with pytest.raises(ValueError):
        crypt.reconcile(path, settings, {"config_password": "master", "remotes": {"archive": {"password": "fixture"}}})
