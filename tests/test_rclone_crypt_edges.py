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


@pytest.mark.parametrize("actual,expected,matched", [
    ({}, {"filename_encryption": "standard", "directory_name_encryption": "true"}, True),
    ({"no_data_encryption": "0"}, {"filename_encryption": "standard"}, True),
    ({"no_data_encryption": "true"}, {}, False),
    ({"filename_encryption": "off"}, {"filename_encryption": "standard"}, False),
])
def test_definition_matches_respects_rclone_defaults(actual, expected, matched):
    assert crypt.definition_matches(actual, expected) is matched
