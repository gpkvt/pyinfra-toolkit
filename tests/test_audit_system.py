"""Exercise the unattended audit trust, identity and credential boundaries."""

import json
from pathlib import Path
import stat
import subprocess
from types import SimpleNamespace

import pytest

import audit_system
from helpers import config_drift


@pytest.mark.parametrize("bad_path", [None, "owner", "mode", "symlink"])
def test_trusted_path_checks_all_components(monkeypatch, bad_path):
    path = Path("/opt/fixture-audit/group_data/local.py")

    def metadata(part):
        assert part in (path, *path.parents)
        mode = stat.S_IFREG | 0o640 if part == path else stat.S_IFDIR | 0o755
        owner = 0
        if part == path.parent:
            if bad_path == "owner":
                owner = 1001
            elif bad_path == "mode":
                mode |= 0o020
            elif bad_path == "symlink":
                mode = stat.S_IFLNK | 0o777
        return SimpleNamespace(st_uid=owner, st_mode=mode)

    monkeypatch.setattr(Path, "lstat", metadata)
    if bad_path:
        with pytest.raises(ValueError, match="root-owned"):
            audit_system.trusted_path(path)
    else:
        assert audit_system.trusted_path(path) == path


def test_machine_credential_uses_fixed_noninteractive_decrypt(tmp_path, monkeypatch):
    credential = tmp_path / "audit.cred"
    credential.write_bytes(b"synthetic-encrypted-credential")
    credential.chmod(0o600)
    monkeypatch.setattr(audit_system, "trusted_path", lambda path: path)
    expected = {"wireguard": {"private_key": "synthetic-root-only-key"}}

    def run(command, **kwargs):
        assert command == ["/usr/bin/systemd-creds", "decrypt", "--name=pyinfra-audit", str(credential), "-"]
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["check"] and kwargs["capture_output"] and kwargs["timeout"] == 30
        assert kwargs["env"] == {"PATH": audit_system.SYSTEM_PATH, "LC_ALL": "C"}
        return subprocess.CompletedProcess(command, 0, json.dumps(expected).encode(), b"")

    monkeypatch.setattr(audit_system.subprocess, "run", run)
    assert audit_system.decrypt_credentials(credential) == expected
    assert credential.read_bytes() == b"synthetic-encrypted-credential"
    credential.chmod(0o644)
    with pytest.raises(ValueError, match="private encrypted"):
        audit_system.decrypt_credentials(credential)


@pytest.fixture(name="account")
def fixture_account():
    return SimpleNamespace(pw_name="tester", pw_uid=1234, pw_gid=1235, pw_dir="/home/tester")


@pytest.mark.parametrize("invalid", [False, True])
def test_user_pass_drops_privileges_and_filters_credentials(tmp_path, monkeypatch, account, invalid):
    inventory = tmp_path / "local.py"
    script = tmp_path / "audit-config.py"
    monkeypatch.setattr(config_drift, "FIELDS", ("hostname",))
    monkeypatch.setattr(audit_system.os, "getgrouplist", lambda name, gid: [gid, 4567] if name == "tester" else [])
    secrets = {
        "wireguard": {"private_key": "synthetic-root-only-key"},
        "notification_secrets": {"private": "synthetic-root-notification"},
        "crypttab_secrets": {"private": "synthetic-root-crypttab"},
        "backup_secrets": {"borgmatic_passphrase": "synthetic-root-backup", "restic_password": "synthetic-user-backup"},
        "docker": {"fixture": {"value": "synthetic-docker-value"}},
        "rclone_crypt_secrets": {"config_password": "synthetic-user-rclone"},
    }
    rows = [{"setting": "hostname", "status": "current"}]

    def run(command, **kwargs):
        assert command[1:8] == ["-E", "-s", "-B", str(script), "--drift", "--json", "--explain"]
        assert command[8:] == ["--user-credential-stdin", "--inventory", str(inventory), "--deep"]
        assert kwargs["user"] == 1234 and kwargs["group"] == 1235 and kwargs["extra_groups"] == [1235, 4567]
        assert kwargs["env"]["HOME"] == account.pw_dir and kwargs["env"]["USER"] == account.pw_name
        assert kwargs["env"]["XDG_RUNTIME_DIR"] == "/run/user/1234"
        assert kwargs["env"]["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/run/user/1234/bus"
        assert kwargs["cwd"] == tmp_path and kwargs["check"] and kwargs["capture_output"]
        assert kwargs["timeout"] == 42
        assert "synthetic-" not in repr(command) + repr(kwargs["env"])
        assert json.loads(kwargs["input"]) == {
            "docker": secrets["docker"], "rclone_crypt_secrets": secrets["rclone_crypt_secrets"],
            "backup_secrets": {"restic_password": "synthetic-user-backup"},
        }
        if invalid:
            return subprocess.CompletedProcess(command, 0, b'[{"setting":"hostname","status":"unknown","reason":"synthetic-private-output"}]')
        return subprocess.CompletedProcess(command, 0, json.dumps(rows).encode())

    monkeypatch.setattr(audit_system.subprocess, "run", run)
    if invalid:
        with pytest.raises(ValueError, match="Invalid audit reason"):
            audit_system.user_pass([inventory], account, secrets, True, 42, tmp_path, script)
    else:
        assert audit_system.user_pass([inventory], account, secrets, True, 42, tmp_path, script) == rows


@pytest.mark.parametrize("failure", [None, "user", "system"])
def test_system_audit_preserves_independent_evidence(tmp_path, monkeypatch, account, failure):
    repository = tmp_path / "repo"
    script = repository / "scripts/audit-config.py"
    script.parent.mkdir(parents=True)
    script.touch()
    inventory = repository / "local.py"
    inventory.touch()
    fields = ("hostname", "sudoers_rules", "wireguard_config", "mpd", "backup", "docker", "apt_packages",
              "crypttab", "failure_notifications")
    configured = {
        "username": "tester", "homedir": "/home/tester", "hostname": "test-host", "sudoers_rules": ["fixture"],
        "wireguard_config": {"fixture": {}}, "mpd": {"server": {"mode": "user"}},
        "backup": {"backend": "restic"}, "docker": {}, "crypttab": {"fixture": {}},
        "failure_notifications": {"fixture": {}},
    }
    credentials = {"wireguard": {"fixture": "synthetic-private-key"}, "docker": {"fixture": {}}}
    monkeypatch.setattr(audit_system.os, "geteuid", lambda: 0)
    monkeypatch.setenv("PATH", "/fixture-path")
    monkeypatch.setattr(audit_system, "trusted_path", lambda path: path)
    monkeypatch.setattr(audit_system.pwd, "getpwnam", lambda name: account if name == "tester" else None)
    monkeypatch.setattr(config_drift, "FIELDS", fields)

    def declarations(paths):
        assert paths == [inventory]
        return configured

    def unprivileged(paths, selected_account, secrets, deep, timeout, root, entry):
        assert paths == [inventory] and selected_account == account and secrets == credentials
        assert deep and timeout == 90 and root == repository and entry == script
        if failure == "user":
            raise subprocess.CalledProcessError(1, ["fixture-child"], stderr="synthetic-private-key")
        return [
            {"setting": field, "status": "unknown", "reason": "incomplete-evidence"}
            if field in {"sudoers_rules", "wireguard_config", "mpd", "backup", "crypttab", "failure_notifications"}
            else {"setting": field, "status": "not-declared" if field == "apt_packages" else "current"}
            for field in fields
        ]

    def system(paths, **kwargs):
        assert paths == [inventory] and kwargs["username"] == "tester" and kwargs["home"] == Path("/home/tester")
        assert kwargs["secrets"] == credentials and kwargs["repository"] == repository
        assert kwargs["privileged_fields"] == ["crypttab", "failure_notifications", "sudoers_rules", "wireguard_config"]
        assert kwargs["deep"] and kwargs["reasons"]
        if failure == "system":
            raise PermissionError("synthetic-private-key")
        return [{"setting": field, "status": "current"} for field in kwargs["privileged_fields"]]

    monkeypatch.setattr(config_drift, "declarations", declarations)
    monkeypatch.setattr(audit_system, "user_pass", unprivileged)
    monkeypatch.setattr(config_drift, "audit", system)
    rows = audit_system.system_audit([inventory], "tester", credentials, True, 90, repository, script)
    results = {row["setting"]: row for row in rows}
    assert results["hostname"]["status"] == ("unknown" if failure == "user" else "current")
    assert results["docker"]["status"] == ("unknown" if failure == "user" else "current")
    assert results["wireguard_config"]["status"] == ("unknown" if failure == "system" else "current")
    assert results["sudoers_rules"]["status"] == ("unknown" if failure == "system" else "current")
    assert results["mpd"]["status"] == results["backup"]["status"] == "unknown"
    assert results["apt_packages"]["status"] == "not-declared"
    assert "synthetic-private-key" not in repr(rows)
    if failure == "system":
        assert results["wireguard_config"]["reason"] == "privileged-pass-failed"
    if failure == "user":
        assert results["hostname"]["reason"] == "user-pass-failed"


def test_system_audit_requires_authorized_nonroot_identity(tmp_path, monkeypatch, account):
    repository = tmp_path / "repo"
    script = repository / "scripts/audit-config.py"
    script.parent.mkdir(parents=True)
    script.touch()
    inventory = repository / "local.py"
    inventory.touch()
    monkeypatch.setattr(audit_system, "trusted_path", lambda path: path)
    monkeypatch.setattr(audit_system.os, "geteuid", lambda: 1000)
    with pytest.raises(ValueError, match="root invocation"):
        audit_system.system_audit([inventory], "tester", None, False, 60, repository, script)
    monkeypatch.setattr(audit_system.os, "geteuid", lambda: 0)
    monkeypatch.setattr(audit_system.pwd, "getpwnam", lambda _name: account)
    monkeypatch.setattr(config_drift, "declarations", lambda _paths: {"username": "tester", "homedir": "/different"})
    with pytest.raises(ValueError, match="must match"):
        audit_system.system_audit([inventory], "tester", None, False, 60, repository, script)
