"""Verify audit credential provisioning without real host keys or plaintext files."""

import importlib.util
import json
from pathlib import Path
import stat
import subprocess

import pytest


def load_provision():
    path = Path(__file__).resolve().parents[1] / "scripts/provision-audit-credentials.py"
    spec = importlib.util.spec_from_file_location("provision_audit_credentials", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_select_only_supported_host_credentials(tmp_path):
    module = load_provision()
    inventory = tmp_path / "local.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    document = {
        "shared": {"docker": {"app": {"one": "synthetic-shared"}}, "unrelated": "not-selected"},
        "hosts": {"fixture": {
            "docker": {"app": {"two": "synthetic-host"}},
            "backup_secrets": {"restic_password": "synthetic-restic", "protondrive": {"password": "not-selected"}},
        }, "other": {"wireguard": {"private_key": "not-selected"}}},
    }
    assert module.selected_document(document, [inventory]) == {
        "docker": {"app": {"one": "synthetic-shared", "two": "synthetic-host"}},
        "backup_secrets": {"restic_password": "synthetic-restic"},
    }


def test_preview_write_rotation_and_noop(tmp_path, monkeypatch):
    module = load_provision()
    path = tmp_path / "audit.cred"
    document = {"wireguard": {"key": "synthetic-private-value"}}
    previous = {"wireguard": {"key": "synthetic-previous-value"}}
    encrypted = b"synthetic-ciphertext"
    monkeypatch.setattr(module, "trusted_path", lambda item: item)
    calls = []

    def encrypt(command, **kwargs):
        assert command == ["/usr/bin/systemd-creds", "encrypt", "--with-key=host", "--name=pyinfra-audit", "-", "-"]
        assert kwargs["check"] and kwargs["capture_output"] and kwargs["timeout"] == 30
        assert kwargs["env"] == {"PATH": module.SYSTEM_PATH, "LC_ALL": "C"}
        assert json.loads(kwargs["input"]) == document
        assert "synthetic-private-value" not in repr(command) + repr(kwargs["env"])
        calls.append("encrypt")
        return subprocess.CompletedProcess(command, 0, encrypted, b"")

    monkeypatch.setattr(module.subprocess, "run", encrypt)
    assert module.provision(path, document) == "needed"
    assert not path.exists() and not calls
    assert module.provision(path, document, write=True) == "updated"
    assert path.read_bytes() == encrypted and stat.S_IMODE(path.stat().st_mode) == 0o600
    before = path.stat().st_mtime_ns
    monkeypatch.setattr(module, "decrypt_credentials", lambda item: document if item == path else None)
    assert module.provision(path, document, write=True) == "current"
    assert path.stat().st_mtime_ns == before and calls == ["encrypt"]
    monkeypatch.setattr(module, "decrypt_credentials", lambda item: previous if item == path else None)
    assert module.provision(path, document) == "needed"
    assert path.stat().st_mtime_ns == before
    assert module.provision(path, document, write=True) == "updated"
    assert calls == ["encrypt", "encrypt"] and path.read_bytes() == encrypted
    assert sorted(tmp_path.iterdir()) == [path]


def test_encryption_failure_keeps_previous_credential(tmp_path, monkeypatch):
    module = load_provision()
    path = tmp_path / "audit.cred"
    path.write_bytes(b"old-ciphertext")
    monkeypatch.setattr(module, "trusted_path", lambda item: item)
    monkeypatch.setattr(module, "decrypt_credentials", lambda _item: {"wireguard": {}})

    def fail(command, **_kwargs):
        raise subprocess.CalledProcessError(1, command, stderr="synthetic-private-value")

    monkeypatch.setattr(module.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        module.provision(path, {"wireguard": {"key": "synthetic-private-value"}}, write=True)
    assert path.read_bytes() == b"old-ciphertext"
    assert sorted(tmp_path.iterdir()) == [path]


def test_provision_refuses_symlink_destination(tmp_path, monkeypatch):
    module = load_provision()
    real = tmp_path / "other"
    real.write_bytes(b"keep")
    path = tmp_path / "audit.cred"
    path.symlink_to(real)
    monkeypatch.setattr(module, "trusted_path", lambda item: item)
    with pytest.raises(ValueError, match="Unsafe"):
        module.provision(path, {"wireguard": {}}, write=True)
    assert path.is_symlink() and real.read_bytes() == b"keep"
