"""Run with the checksum-verified rclone binary in the isolated integration job."""

import json
import os

import pytest

from helpers import rclone_crypt as crypt


def test_real_encrypted_config_roundtrip(tmp_path):
    program = os.environ["PYINFRA_TEST_RCLONE"]
    path = tmp_path / "rclone" / "crypt.conf"
    settings = {"program": program, "encrypted": True,
                "remotes": {"archive": {"remote": str(tmp_path / "archive")}}}
    secrets = {"config_password": "fixture-master", "remotes": {"archive": {"password": "fixture-password"}}}
    assert crypt.reconcile(path, settings, secrets)
    assert not path.parent.exists()
    assert crypt.reconcile(path, settings, secrets, apply=True)
    before = path.read_bytes()
    assert crypt.HEADER in before.splitlines()
    assert b"fixture-password" not in before and b"fixture-master" not in before
    assert path.stat().st_mode & 0o777 == 0o600
    assert not crypt.reconcile(path, settings, secrets, apply=True)
    assert path.read_bytes() == before
    settings["remotes"]["second"] = {"remote": str(tmp_path / "second")}
    secrets["remotes"]["second"] = {"password": "fixture-second"}
    assert crypt.reconcile(path, settings, secrets, apply=True)
    decoded = json.loads(crypt.config_command(program, path, secrets["config_password"], "dump"))
    assert set(decoded) == {"archive", "second"}
    assert decoded["archive"]["remote"] == str(tmp_path / "archive")
    assert crypt.matches(decoded["archive"]["password"], "fixture-password")
    assert crypt.matches(decoded["second"]["password"], "fixture-second")
    before = path.read_bytes()
    secrets["remotes"]["archive"]["password"] = "wrong"
    with pytest.raises(ValueError):
        crypt.reconcile(path, settings, secrets, apply=True)
    assert path.read_bytes() == before
    assert not (tmp_path / "archive").exists()
    assert not (tmp_path / "second").exists()


def test_real_plaintext_preserves_unrelated(tmp_path):
    program = os.environ["PYINFRA_TEST_RCLONE"]
    path = tmp_path / "rclone.conf"
    original = b"# retain this\n[storage]\ntype = local\n"
    path.write_bytes(original)
    path.chmod(0o600)
    settings = {"program": program, "remotes": {"archive": {"remote": "storage:archive"}}}
    secrets = {"remotes": {"archive": {"password": "fixture-password", "password2": "fixture-salt"}}}
    assert crypt.reconcile(path, settings, secrets, apply=True)
    assert path.read_bytes().startswith(original)
    before = path.read_bytes()
    assert not crypt.reconcile(path, settings, secrets, apply=True)
    assert path.read_bytes() == before
