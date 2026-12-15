"""Exercise storage drift without reading real keys, devices or remote storage."""

import json
from pathlib import Path
import subprocess

import pytest

from helpers import config_drift, rclone_crypt, storage_drift

UUID = "11111111-2222-3333-4444-555555555555"


def test_crypttab_saved_records(tmp_path):
    path = tmp_path / "etc/crypttab"
    path.parent.mkdir()
    wanted = {"archive": {"uuid": UUID}}
    assert storage_drift.crypttab_current(wanted, tmp_path) is False
    path.write_text(f"# keep\narchive UUID={UUID} none nofail,luks,noauto\n", encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert storage_drift.crypttab_current(wanted, tmp_path) is True
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    path.write_text(f"archive UUID={UUID} none luks\n", encoding="utf-8")
    assert storage_drift.crypttab_current(wanted, tmp_path) is False
    path.write_text(f"archive UUID={UUID} /etc/cryptsetup-keys.d/archive.key luks,noauto,nofail\n", encoding="utf-8")
    assert storage_drift.crypttab_current({"archive": {"uuid": UUID, "keyfile": True}}, tmp_path) is None
    path.write_text(f"archive UUID={UUID} none luks,noauto,nofail\nother UUID={UUID} none luks\n", encoding="utf-8")
    assert storage_drift.crypttab_current(wanted, tmp_path) is False


def test_rclone_partial_and_explicit_password(tmp_path, monkeypatch):
    folder = tmp_path / ".config/rclone"
    folder.mkdir(parents=True)
    path = folder / "rclone.conf"
    wanted = {"remotes": {"archive": {"remote": "/mnt/archive"}}}
    assert storage_drift.rclone_current(wanted, tmp_path) is False
    path.write_text("[archive]\ntype = crypt\nremote = /mnt/archive\npassword = fixture-obscured\n", encoding="utf-8")
    path.chmod(0o600)
    def matches(encoded, password):
        assert encoded == "fixture-obscured"
        return password == "fixture-private-18"
    monkeypatch.setattr(rclone_crypt, "matches", matches)
    assert storage_drift.rclone_current(wanted, tmp_path) is None
    secret = {"remotes": {"archive": {"password": "fixture-private-18"}}}
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert storage_drift.rclone_current(wanted, tmp_path, secret) is True
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    secret["remotes"]["archive"]["password"] = "wrong"
    assert storage_drift.rclone_current(wanted, tmp_path, secret) is False
    assert storage_drift.rclone_current({**wanted, "encrypted": True}, tmp_path) is False


def test_encrypted_config_never_uses_inventory_program(tmp_path, monkeypatch):
    folder = tmp_path / ".config/rclone"
    folder.mkdir(parents=True)
    path = folder / "crypt.conf"
    path.write_bytes(b"# header\nRCLONE_ENCRYPT_V0:\nfixture-ciphertext\n")
    path.chmod(0o600)
    desired = {"encrypted": True, "config_file": "crypt.conf", "program": "/tmp/untrusted-rclone",
               "remotes": {"archive": {"remote": "/mnt/archive"}}}
    calls = []

    def config_command(program, selected, master, *args):
        assert (program, selected, master, args) == ("/usr/bin/rclone", path, "fixture-master", ("dump",))
        calls.append(True)
        return b'{"archive":{"type":"crypt","remote":"/mnt/archive","password":"fixture-obscured"}}'

    monkeypatch.setattr(rclone_crypt, "config_command", config_command)
    monkeypatch.setattr(rclone_crypt, "matches", lambda encoded, password: (encoded, password) == ("fixture-obscured", "fixture-password"))
    assert storage_drift.rclone_current(desired, tmp_path) is None
    assert not calls
    assert storage_drift.rclone_current(desired, tmp_path, {"config_password": "fixture-master", "remotes": {"archive": {"password": "fixture-password"}}}) is True
    assert calls == [True]
    assert b"fixture-ciphertext" in path.read_bytes()


def test_audit_private_output_and_permission_failure(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\n"
                         f"crypttab = {{'archive': {{'uuid': '{UUID}'}}}}\n"
                         "rclone_crypt = {'remotes': {'archive': {'remote': '/mnt/private-fixture'}}}\n",
                         encoding="utf-8")

    def denied(_path):
        raise PermissionError("fixture-private-value")

    monkeypatch.setattr(storage_drift, "regular_bytes", denied)
    monkeypatch.setattr(rclone_crypt, "read_config", denied)
    rows = config_drift.audit([inventory], root=tmp_path, home=home, username="tester")
    actual = {row["setting"]: row["status"] for row in rows}
    assert actual["crypttab"] == actual["rclone_crypt"] == "unknown"
    assert "private-fixture" not in json.dumps(rows)
    assert "fixture-private-value" not in json.dumps(rows)


def test_ssh_key_metadata_never_reads_private_file(tmp_path, monkeypatch):
    directory = tmp_path / ".ssh"
    directory.mkdir()
    private = directory / "fixture"
    public = directory / "fixture.pub"
    private.write_bytes(b"fixture-private-key")
    public.write_bytes(b"fixture-public-key")
    private.chmod(0o600)
    public.chmod(0o644)

    def prohibited(*_args, **_kwargs):
        pytest.fail("SSH key contents must not be read")

    monkeypatch.setattr(Path, "read_bytes", prohibited)
    monkeypatch.setattr(Path, "read_text", prohibited)
    desired = [{"name": "fixture"}]
    assert config_drift.ssh_keys_current(desired, tmp_path) is True
    private.chmod(0o644)
    assert config_drift.ssh_keys_current(desired, tmp_path) is False
    private.unlink()
    assert config_drift.ssh_keys_current(desired, tmp_path) is False


def test_apparmor_enforcement_read_only(tmp_path, monkeypatch):
    desired = [{"path": "/etc/apparmor.d/example", "names": ["fixture"]}]

    def read(*args):
        assert args == ("aa-status", "--json")
        return '{"profiles":{"fixture":"enforce"}}'

    monkeypatch.setattr(config_drift, "query", read)
    assert config_drift.apparmor_current(desired, tmp_path) is None
    assert config_drift.apparmor_current(desired, Path("/")) is True

    def denied(*_args):
        raise subprocess.CalledProcessError(1, ["aa-status"])

    monkeypatch.setattr(config_drift, "query", denied)
    with pytest.raises(subprocess.CalledProcessError):
        config_drift.apparmor_current(desired, Path("/"))


def test_boot_drift_checks_saved_policy_only(tmp_path, monkeypatch):
    from helpers import systemd_boot  # pylint: disable=import-outside-toplevel
    esp = tmp_path / "esp"
    boot = tmp_path / "boot"
    loader = esp / "loader/loader.conf"
    loader.parent.mkdir(parents=True)
    entry = boot / "loader/entries/test.conf"
    entry.parent.mkdir(parents=True)
    loader.write_text("default test.conf\ntimeout 5\n")
    entry.write_text("title Linux\nlinux /vmlinuz\noptions root=UUID=fixture-private\n")
    monkeypatch.setattr(systemd_boot, "boot_paths", lambda: (esp, boot))
    wanted = {"loader": {"timeout": 12}, "entries": {"test.conf": {"title": "Linux"}}}
    before = loader.read_bytes(), entry.read_bytes()
    assert storage_drift.boot_current(wanted, tmp_path) is None
    assert storage_drift.boot_current(wanted, Path("/")) is False
    assert (loader.read_bytes(), entry.read_bytes()) == before
    loader.write_text("default test.conf\ntimeout 12\n")
    assert storage_drift.boot_current(wanted, Path("/")) is True
    entry.unlink()
    assert storage_drift.boot_current(wanted, Path("/")) is False


def test_rclone_detects_missing_dependency(tmp_path):
    folder = tmp_path / ".config/rclone"
    folder.mkdir(parents=True)
    path = folder / "rclone.conf"
    path.write_text("[archive]\ntype = crypt\nremote = backing:data\npassword = fixture-obscured\n")
    path.chmod(0o600)
    desired = {"remotes": {"archive": {"remote": "backing:data"}}}
    assert storage_drift.rclone_current(desired, tmp_path) is False


def test_borgmatic_invariant_policy_does_not_expose_credentials():
    """Only compare selected invariant public fields in a credential-bearing file."""
    content = b"exclude_patterns:\n  - /home/*/.cache\nexclude_caches: true\ncompression: zstd\nencryption_passphrase: fixture-private-password\n"
    actual = storage_drift.borgmatic_static_policy(content)
    assert actual == {"exclude_patterns": ["", "- /home/*/.cache"],
                      "exclude_caches": ["true"], "compression": ["zstd"]}
    assert "fixture-private-password" not in repr(actual)
    assert storage_drift.borgmatic_static_policy(content + b"compression: other\n") is None


def test_borgmatic_metadata_and_opt_in_policy(tmp_path, monkeypatch):
    """Use synthetic files; default audit must not read the credential-bearing config."""
    import stat  # pylint: disable=import-outside-toplevel
    from types import SimpleNamespace  # pylint: disable=import-outside-toplevel
    path = tmp_path / "etc/borgmatic/config.yaml"
    path.parent.mkdir(parents=True)
    public = b"exclude_patterns:\n  - /home/*/.cache\nexclude_caches: true\ncompression: zstd\n"
    path.write_bytes(public + b"encryption_passphrase: fixture-private-password\n")
    repository = tmp_path / "repository"
    template = repository / "templates/workstation/borgmatic.yml.j2"
    template.parent.mkdir(parents=True)
    template.write_bytes(public + b"encryption_passphrase: different-fixture\n")
    original_stat = Path.lstat
    def lstat(candidate):
        if candidate == path:
            return SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=0, st_gid=0, st_nlink=1)
        return original_stat(candidate)
    monkeypatch.setattr(Path, "lstat", lstat)
    original_read = storage_drift.regular_bytes
    def forbidden(candidate):
        pytest.fail(f"Default audit unexpectedly read {candidate.name}")
    monkeypatch.setattr(storage_drift, "regular_bytes", forbidden)
    assert storage_drift.borgmatic_current(tmp_path, repository) is None
    monkeypatch.setattr(storage_drift, "regular_bytes", original_read)
    assert storage_drift.borgmatic_current(tmp_path, repository, True) is None
    path.write_bytes(public.replace(b"zstd", b"none") + b"encryption_passphrase: fixture-private-password\n")
    assert storage_drift.borgmatic_current(tmp_path, repository, True) is False
