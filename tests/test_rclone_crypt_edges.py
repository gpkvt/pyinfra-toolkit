"""Rclone crypt validation, trust-boundary and atomic-write regression tests."""

import base64
import configparser
import io
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from helpers import rclone_crypt as crypt

REMOTE = {"archive": {"remote": "/mnt/archive"}}
SETTINGS = {"remotes": REMOTE}
SECRETS = {"remotes": {"archive": {"password": "SYNTHETIC_PASSWORD"}}}


@pytest.mark.parametrize("settings", [
    None, [], {"unexpected": True}, {"program": "rclone"}, {"program": "/usr/bin/../rclone"},
    {"config_file": "../rclone.conf"}, {"config_file": "bad name.conf"},
    {"remotes": []}, {"encrypted": "yes"},
    {"remotes": {"DEFAULT": {"remote": "/data"}}},
    {"remotes": {"bad/name": {"remote": "/data"}}},
    {"remotes": {"archive": {"remote": "../escape"}}},
    {"remotes": {"archive": {"remote": "storage:../../escape"}}},
    {"remotes": {"archive": {"remote": "/data", "filename_encryption": "invalid"}}},
    {"remotes": {"archive": {"remote": "/data", "directory_name_encryption": "yes"}}},
    {"remotes": {"archive": {"remote": "/data", "password": "plaintext"}}},
])
def test_normalize_rejects_invalid_settings(settings):
    with pytest.raises(ValueError):
        crypt.normalize(settings)


def test_normalize_applies_defaults_and_explicit_program():
    assert crypt.normalize({"program": "/opt/bin/rclone", "config_file": "private.conf",
                            "remotes": {"archive": {"remote": "storage:archive", "directory_name_encryption": False}}}) == {
        "remotes": {"archive": {"type": "crypt", "remote": "storage:archive",
                                "filename_encryption": "standard", "directory_name_encryption": "false"}},
        "encrypted": False, "program": "/opt/bin/rclone", "config_file": "private.conf"}


@pytest.mark.parametrize("secrets", [
    None, [], {"remotes": []}, {"remotes": {"archive": "password"}},
    {"remotes": {"archive": {"password2": "only-secondary"}}},
    {"remotes": {"archive": {"password": "secret", "unknown": "field"}}},
    {"remotes": {"archive": {"password": " bad "}}},
    {"remotes": {"archive": {"password": "bad\\nvalue"}}},
    {"remotes": {"archive": {"password": "bad\\x00value"}}},
])
def test_credentials_reject_invalid_or_incomplete_vault_data(secrets):
    with pytest.raises(ValueError):
        crypt.credentials(crypt.normalize(SETTINGS), secrets)


def test_credentials_require_master_only_for_encrypted_config():
    desired = crypt.normalize({"encrypted": True, **REMOTE})
    with pytest.raises(ValueError, match="configuration password"):
        crypt.credentials(desired, SECRETS)
    passwords, master = crypt.credentials(
        desired, {"config_password": "SYNTHETIC_MASTER", **SECRETS})
    assert master == "SYNTHETIC_MASTER"
    assert passwords["archive"]["password"] == "SYNTHETIC_PASSWORD"
    assert crypt.credentials(crypt.normalize(SETTINGS), SECRETS)[1] == ""


def test_run_filters_rclone_environment_and_keeps_stdin_private(monkeypatch):
    captured = {}
    monkeypatch.setenv("RCLONE_CONFIG_PASS", "SYNTHETIC_ENV_SECRET")
    monkeypatch.setenv("_RCLONE_INTERNAL", "SYNTHETIC_INTERNAL")
    monkeypatch.setenv("NORMAL_ENV", "visible")
    def run(argv, **kwargs):
        captured.update(argv=argv, **kwargs)
        return SimpleNamespace(stdout=b"ok")
    monkeypatch.setattr(crypt.subprocess, "run", run)
    assert crypt.run(["rclone", "config", "dump"], b"SYNTHETIC_STDIN") == b"ok"
    assert captured["input"] == b"SYNTHETIC_STDIN"
    assert captured["capture_output"] and captured["check"] and captured["timeout"] == 60
    assert "RCLONE_CONFIG_PASS" not in captured["env"] and "_RCLONE_INTERNAL" not in captured["env"]
    assert captured["env"]["NORMAL_ENV"] == "visible"


def test_config_command_and_obscure_pass_passwords_via_stdin(monkeypatch):
    calls = []
    monkeypatch.setattr(crypt, "run", lambda argv, data=b"": calls.append((argv, data)) or b"opaque\\n")
    monkeypatch.setattr(crypt, "matches", lambda encoded, password: encoded == "opaque" and password == "SYNTHETIC_PASSWORD")
    assert crypt.config_command("/usr/bin/rclone", Path("/private/rclone.conf"), "SYNTHETIC_MASTER", "dump") == b"opaque\\n"
    assert calls[-1][1] == b"SYNTHETIC_MASTER\\n"
    assert crypt.obscure("/usr/bin/rclone", "SYNTHETIC_PASSWORD") == "opaque"
    assert calls[-1] == (["/usr/bin/rclone", "obscure", "-"], b"SYNTHETIC_PASSWORD\\n")


def test_obscure_refuses_unverifiable_output(monkeypatch):
    monkeypatch.setattr(crypt, "run", lambda *_args, **_kwargs: b"bad")
    monkeypatch.setattr(crypt, "matches", lambda *_args: False)
    with pytest.raises(ValueError, match="verify"):
        crypt.obscure("rclone", "SYNTHETIC_PASSWORD")


def test_matches_validates_base64_length_and_compares_cleartext(monkeypatch):
    raw = bytes(range(16)) + b"encrypted"
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    calls = []
    monkeypatch.setattr(crypt, "run", lambda argv, data=b"": calls.append((argv, data)) or b"SYNTHETIC_PASSWORD")
    assert crypt.matches(encoded, "SYNTHETIC_PASSWORD")
    assert calls[0][0][:4] == ["openssl", "enc", "-aes-256-ctr", "-d"]
    assert calls[0][1] == b"encrypted"
    assert not crypt.matches(base64.urlsafe_b64encode(b"short").decode(), "anything")
    with pytest.raises(ValueError):
        crypt.matches("not-base64!", "anything")


def test_parse_disables_interpolation_and_rejects_defaults_and_duplicate_sections():
    assert crypt.parse(b"[remote]\\ntype = crypt\\nvalue = 100%\\n")["remote"]["value"] == "100%"
    with pytest.raises(ValueError, match="DEFAULT"):
        crypt.parse(b"[DEFAULT]\\npassword = inherited\\n[remote]\\ntype = crypt\\n")
    with pytest.raises(configparser.DuplicateSectionError):
        crypt.parse(b"[remote]\\ntype = crypt\\n[remote]\\ntype = local\\n")


@pytest.mark.parametrize("actual,expected", [
    ({"type": "crypt"}, {"type": "crypt", "filename_encryption": "standard",
                         "directory_name_encryption": "true"}),
    ({"no_data_encryption": "0"}, {"type": "crypt"}),
    ({"no_data_encryption": "true"}, {"type": "crypt"}),
    ({"filename_encryption": "off"}, {"filename_encryption": "standard"}),
])
def test_definition_matches_respects_rclone_defaults(actual, expected):
    assert crypt.definition_matches(actual, expected) is (actual.get("no_data_encryption", "false").lower() in {"false", "0"}
        and all(actual.get(k, {"filename_encryption": "standard", "directory_name_encryption": "true"}.get(k)) == v
                for k, v in expected.items()))


def test_passwords_match_checks_both_keys_and_missing_values(monkeypatch):
    monkeypatch.setattr(crypt, "matches", lambda stored, clear: stored == "opaque" and clear == "expected")
    assert crypt.passwords_match({"password": "opaque"}, {"password": "expected"})
    assert crypt.passwords_match({}, {})
    assert not crypt.passwords_match({"password2": "opaque"}, {"password2": "expected"})
    assert not crypt.passwords_match({"password": "opaque"}, {"password": "different"})
    assert not crypt.passwords_match({"password": None}, {})


def test_validate_dependencies_accepts_local_backing_and_rejects_missing_or_cycles():
    crypt.validate_dependencies({"storage": {"type": "local"}}, {
        "archive": {"remote": "storage:archive"}})
    crypt.validate_dependencies({"alias": {"type": "alias", "remote": "storage:root"},
                                 "storage": {"type": "local"}}, {
        "archive": {"remote": "alias:archive"}})
    with pytest.raises(ValueError, match="Missing or cyclic"):
        crypt.validate_dependencies({}, {"archive": {"remote": "missing:archive"}})
    with pytest.raises(ValueError, match="Missing or cyclic"):
        crypt.validate_dependencies({"alias": {"type": "alias", "remote": "archive:loop"}},
                                    {"archive": {"remote": "alias:loop"}})


def test_additions_are_preview_only_and_existing_mismatches_require_migration(monkeypatch):
    desired = crypt.normalize(SETTINGS)["remotes"]
    passwords, _ = crypt.credentials(crypt.normalize(SETTINGS), SECRETS)
    assert crypt.additions({}, desired, passwords, "rclone", False) == [
        ("archive", {**desired["archive"], "password": "SYNTHETIC_PASSWORD"})]
    monkeypatch.setattr(crypt, "obscure", lambda _program, value: "opaque-" + value)
    applied = crypt.additions({}, desired, passwords, "rclone", True)
    assert applied[0][1]["password"] == "opaque-SYNTHETIC_PASSWORD"
    current = {"archive": {**desired["archive"], "password": "opaque-SYNTHETIC_PASSWORD"}}
    monkeypatch.setattr(crypt, "matches", lambda stored, clear: stored == "opaque-" + clear)
    assert crypt.additions(current, desired, passwords, "rclone", False) == []
    with pytest.raises(ValueError, match="definition differs"):
        crypt.additions({"archive": {"type": "crypt", "remote": "/different"}}, desired, passwords, "rclone", False)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "wrong-mode", "directory"])
def test_read_config_rejects_unsafe_existing_config(tmp_path, kind):
    folder = tmp_path / "rclone"
    folder.mkdir(mode=0o700)
    path = folder / "rclone.conf"
    source = folder / "source"
    source.write_text("[remote]\\ntype = local\\n", encoding="utf-8")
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
        crypt.read_config(path)


def test_read_config_rejects_writable_parent_and_symlink_ancestor(tmp_path):
    folder = tmp_path / "rclone"
    folder.mkdir(mode=0o700)
    folder.chmod(0o777)
    with pytest.raises(ValueError, match="directory"):
        crypt.read_config(folder / "rclone.conf")
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="parent"):
        crypt.read_config(alias / "rclone.conf")


def test_atomic_refuses_concurrent_replacement_and_preserves_original(tmp_path, monkeypatch):
    path = tmp_path / "rclone.conf"
    path.write_bytes(b"[storage]\\ntype = local\\n")
    path.chmod(0o600)
    original = path.read_bytes()
    monkeypatch.setattr(crypt, "read_config", lambda _path: b"concurrent-change")
    with pytest.raises(ValueError, match="concurrently"):
        crypt.atomic(path, original, b"new")
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("tmp*"))


def test_atomic_new_file_uses_exclusive_link_and_private_mode(tmp_path):
    path = tmp_path / "new/rclone.conf"
    crypt.atomic(path, None, b"[archive]\\ntype = crypt\\n")
    assert path.read_bytes().startswith(b"[archive]")
    assert path.stat().st_mode & 0o777 == 0o600
    assert not list(path.parent.glob("tmp*"))


def test_append_retains_existing_bytes_and_adds_only_missing_section():
    raw = b"# keep exact formatting\\n[storage]\\ntype = local\\n"
    updated = crypt.append(raw, [("archive", {"type": "crypt", "remote": "storage:archive"})])
    assert updated.startswith(raw)
    assert updated.count(b"[storage]") == 1
    assert b"[archive]\\ntype = crypt\\nremote = storage:archive\\n" in updated


def test_reconcile_rejects_encryption_mode_mismatch_without_writes(tmp_path):
    path = tmp_path / "rclone.conf"
    path.write_bytes(crypt.HEADER + b"synthetic-encrypted-data")
    path.chmod(0o600)
    with pytest.raises(ValueError, match="encryption state differs"):
        crypt.reconcile(path, SETTINGS, SECRETS, apply=True)
    assert path.read_bytes() == crypt.HEADER + b"synthetic-encrypted-data"


def test_main_invalid_input_reports_only_generic_status(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(crypt.sys, "argv", ["rclone-crypt", "bad", str(tmp_path / "config")])
    monkeypatch.setattr(crypt.sys, "stdin", io.StringIO('{"settings": {"remotes": {}}, "secrets": {}}'))
    assert crypt.main() == 1
    captured = capsys.readouterr()
    assert captured.out == "invalid\\n"
    assert "SYNTHETIC" not in captured.out + captured.err
