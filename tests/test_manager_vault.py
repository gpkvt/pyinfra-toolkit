"""Isolated tests for the integrated encrypted vault."""
# pylint: disable=E1101
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from manager_support import secret_references

MODULE = Path(__file__).resolve().parents[1] / "apps/pyinfra-manager/backend/vault.py"
SPEC = importlib.util.spec_from_file_location("manager_vault", MODULE)
vault = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vault)


@pytest.mark.parametrize("source", ['{"x":1,"x":2}', '[]', '{"x":NaN}', '{"x":1e999}', '{'])
def test_invalid_document(source):
    """Reject ambiguous and invalid JSON."""
    with pytest.raises(vault.VaultError):
        vault.parse_document(source)


def test_discovery_does_not_read_values_or_execute_tasks(tmp_path):
    """Discover names while the encrypted vault is still locked."""
    (tmp_path / "secrets.json.example").write_text(
        '{"shared":{"api_token":"synthetic-private-821"}}', encoding="utf-8"
    )
    (tmp_path / "secrets.json.gpg").write_bytes(b"not a readable vault")
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "example.py").write_text(
        "value = secrets.get('docker', {}).get('example', {}).get('password')\n"
        "alias = secrets.get('docker', {}).get('example', {})\n"
        "other = alias.get('token')\n"
        "ordinary = host.data.get('timezone')\n"
        "raise RuntimeError('must not execute')\n", encoding="utf-8"
    )
    result = secret_references(tmp_path, ["tasks/example.py"])
    assert result["example"] == ["shared.api_token"]
    assert result["tasks"]["docker.example.password"] == ["tasks/example.py"]
    assert result["tasks"]["docker.example.token"] == ["tasks/example.py"]
    assert result["settings"]["timezone"] == ["tasks/example.py"]
    assert "synthetic-private-821" not in repr(result)


def test_real_gpg_roundtrip(monkeypatch, tmp_path):
    """Use a disposable GPG home and synthetic values, not the user's vault."""
    if shutil.which("gpg") is None:
        pytest.skip("GnuPG unavailable")
    home = tmp_path / "gnupg"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("GNUPGHOME", str(home))
    password = "synthetic-passphrase-819"
    source = b'{"shared":{"token":"synthetic-private-819"}}'
    target = tmp_path / "secrets.json.gpg"
    target.write_bytes(vault.crypt(source, password, encrypt=True))
    original = target.read_bytes()
    opened = vault.unlock(tmp_path, password)
    with pytest.raises(vault.VaultError):
        vault.unlock(tmp_path, "wrong-synthetic-password")
    assert not vault.save(tmp_path, password, opened["revision"], source)["changed"]
    assert target.read_bytes() == original
    updated = json.dumps({"shared": {"token": "synthetic-private-820"}})
    result = vault.save(tmp_path, password, opened["revision"], updated)
    assert result["changed"]
    assert vault.unlock(tmp_path, password)["document"] == json.loads(updated)
    assert target.stat().st_mode & 0o777 == 0o600
    assert b"synthetic-private" not in target.read_bytes()
    with pytest.raises(vault.VaultError, match="changed externally"):
        vault.save(tmp_path, password, opened["revision"], source)
    assert not (tmp_path / "secrets.json").exists()
    assert not list(tmp_path.glob(".vault-*"))


def test_refuse_plaintext_and_symlinks(tmp_path):
    """Never use a plaintext or redirected vault."""
    target = tmp_path / "secrets.json.gpg"
    target.write_bytes(b"encrypted")
    plain = tmp_path / "secrets.json"
    plain.write_text("{}", encoding="utf-8")
    with pytest.raises(vault.VaultError):
        vault.ciphertext(tmp_path)
    plain.unlink()
    target.unlink()
    target.symlink_to(tmp_path / "missing")
    with pytest.raises(vault.VaultError):
        vault.ciphertext(tmp_path)


def test_save_refuses_concurrent_writer(tmp_path):
    """A competing writer must not change the vault."""
    target = tmp_path / "secrets.json.gpg"
    target.write_bytes(b"unchanged")
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(vault.VaultError, match="Another vault writer"):
            vault.save(tmp_path, "synthetic", "revision", "{}")
        assert target.read_bytes() == b"unchanged"
    finally:
        os.close(fd)


def test_invalid_native_json_preserves_ciphertext(monkeypatch, tmp_path):
    """The editor must reject invalid or duplicate keys before writing."""
    target = tmp_path / "secrets.json.gpg"
    target.write_bytes(b"encrypted")
    monkeypatch.setattr(vault, "crypt", lambda *_args, **_kwargs: b"{}")
    for invalid in ('{"x":1,"x":2}', '{', '[]'):
        with pytest.raises(vault.VaultError):
            vault.save(tmp_path, "synthetic", vault.revision(b"encrypted"), invalid)
        assert target.read_bytes() == b"encrypted"


def test_create_refuses_concurrent_writer_and_existing_data(tmp_path):
    """Creation and save share the same lock and never overwrite an existing vault."""
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(vault.VaultError, match="Another vault writer"):
            vault.create_vault(tmp_path, "synthetic", "{}")
        assert not (tmp_path / "secrets.json.gpg").exists()
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    target = tmp_path / "secrets.json.gpg"
    target.write_bytes(b"existing")
    with pytest.raises(vault.VaultError, match="already exists"):
        vault.create_vault(tmp_path, "synthetic", "{}")
    assert target.read_bytes() == b"existing"


def test_external_editor_uses_private_runtime_and_preserves_noop(monkeypatch, tmp_path, capsys):
    """Use a fake editor and private GPG home; never touch a real vault."""
    if shutil.which("gpg") is None:
        pytest.skip("GnuPG unavailable")
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    home = tmp_path / "gnupg"
    home.mkdir(mode=0o700)
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("GNUPGHOME", str(home))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("VISUAL", "synthetic-editor")
    monkeypatch.setattr(vault.getpass, "getpass", lambda _prompt: "synthetic-password")
    original_run = subprocess.run
    actions = ["create", "unchanged", "fail"]

    def run(command, *, check, **kwargs):
        if command[0] != "synthetic-editor":
            return original_run(command, check=check, **kwargs)
        path = Path(command[1])
        assert path.is_relative_to(runtime)
        assert path.parent.stat().st_mode & 0o777 == 0o700
        assert path.stat().st_mode & 0o777 == 0o600
        action = actions.pop(0)
        if action == "create":
            path.write_text('{"token":"synthetic-private-external-821"}', encoding="utf-8")
        if action == "fail":
            path.write_text('{"token":"must-not-save"}', encoding="utf-8")
        return subprocess.CompletedProcess(command, int(action == "fail"))

    monkeypatch.setattr(vault.subprocess, "run", run)
    assert vault.external_editor(project, create=True)["changed"]
    target = project / "secrets.json.gpg"
    original = target.read_bytes()
    assert target.stat().st_mode & 0o777 == 0o600
    assert b"synthetic-private" not in original
    assert not list(runtime.iterdir())
    assert not vault.external_editor(project)["changed"]
    assert "unchanged" in capsys.readouterr().out
    assert target.read_bytes() == original
    with pytest.raises(vault.VaultError, match="editor failed"):
        vault.external_editor(project)
    assert not actions
    assert target.read_bytes() == original
    assert not list(runtime.iterdir())
    assert not (project / "secrets.json").exists()


def test_external_editor_refuses_relative_runtime_before_prompt(monkeypatch, tmp_path):
    """An invalid runtime path must not request a passphrase or write plaintext."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_RUNTIME_DIR", ".")
    monkeypatch.setattr(vault.getpass, "getpass", lambda _prompt: pytest.fail("unexpected prompt"))
    with pytest.raises(vault.VaultError, match="private user runtime"):
        vault.external_editor(tmp_path)
    assert not list(tmp_path.iterdir())


def test_external_failure_returns_nonzero_without_changing_private_protocol(monkeypatch, tmp_path, capsys):
    """Terminal failures are process errors; integrated errors retain their JSON contract."""
    monkeypatch.setattr(vault.sys, "argv", ["vault.py", str(tmp_path), "edit"])
    monkeypatch.setenv("XDG_RUNTIME_DIR", ".")
    assert vault.main() == 1
    assert "private user runtime" in capsys.readouterr().err
    monkeypatch.setattr(vault.sys, "argv", ["vault.py", str(tmp_path)])
    monkeypatch.setattr(vault.json, "load", lambda _stream: {"action": "unlock", "password": "synthetic"})
    assert vault.main() == 0
    assert json.loads(capsys.readouterr().out)["error"] == "Encrypted vault not found"
