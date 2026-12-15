"""Exercise explicit verification with synthetic credentials and strict command fixtures."""

from pathlib import Path

import pytest

from helpers import backup_verify


SECRET = "synthetic-verification-password-231"


def config(target="local"):
    return {"username": "fixture", "homedir": "/home/fixture", "backup": {
        "enabled": True, "backend": "restic", "target": target,
        "repository": "/srv/backup" if target == "local" else "rclone:fixture:backup",
    }}


@pytest.mark.parametrize("mode,action", [("access", ["snapshots", "--json"]), ("integrity", ["check"]),
                                         ("data", ["check", "--read-data"])])
def test_restic_verify_modes_do_not_expose_credentials_or_mutate_data(mode, action):
    def run(args, env, timeout):
        assert args == ["/usr/bin/restic", "--no-cache", "--repo", "/srv/backup", *action]
        assert SECRET not in repr(args)
        assert env["RESTIC_PASSWORD"] == SECRET and timeout == 300
        assert set(env) == {"HOME", "PATH", "LC_ALL", "RESTIC_PASSWORD"}
        return 0
    row = backup_verify.verify(config(), {"backup_secrets": {"restic_password": SECRET}}, mode,
                               username="fixture", home=Path("/home/fixture"), uid=1000,
                               run=run, program_check=lambda path: path == "/usr/bin/restic")
    assert row == {"setting": "backup-" + mode, "status": "verified"}


def test_remote_and_wrong_account_refused():
    def forbidden(*_args):
        pytest.fail("unexpected verification subprocess")
    vault = {"backup_secrets": {"restic_password": SECRET}}
    for selected, user in [(config("rclone"), "fixture"), (config(), "other")]:
        result = backup_verify.verify(selected, vault, "access", username=user, home=Path("/home/fixture"),
                                      uid=1000, run=forbidden, program_check=lambda _: True)
        assert result["status"] == "unknown"


@pytest.mark.parametrize("major,expected", [("1.4.5", ["/usr/bin/borg", "check", "--verify-data", "/srv/backup"]),
                                            ("2.0.0b25", ["/usr/bin/borg", "--repo", "/srv/backup", "check", "--verify-data"])])
def test_borg_version_specific_commands(major, expected):
    selected = config()
    selected["backup"]["backend"] = "borgmatic"
    def run(args, env, timeout):
        assert args == expected
        assert env["BORG_PASSPHRASE"] == SECRET
        assert timeout == 60
        return 1
    result = backup_verify.verify(selected, {"backup_secrets": {"borgmatic_passphrase": SECRET}}, "data",
                                  timeout=60, uid=0, home=Path("/root"), username="root", run=run,
                                  program_check=lambda _: True, version_query=lambda *_: "borg " + major)
    assert result["status"] == "verification-failed"
    assert SECRET not in repr(result)


def test_missing_credentials_and_timeout():
    selected = config()
    kwargs = {"username": "fixture", "home": Path("/home/fixture"), "uid": 1000, "program_check": lambda _: True}
    assert backup_verify.verify(selected, {}, "access", **kwargs)["status"] == "unknown"
    vault = {"backup_secrets": {"restic_password": SECRET}}
    assert backup_verify.verify(selected, vault, "access", run=lambda *_: None, **kwargs)["status"] == "timed-out"


def test_remote_verification_requires_owned_config_and_trusted_program(tmp_path):
    selected = config("rclone")
    selected["homedir"] = str(tmp_path)
    rclone = tmp_path / ".config/rclone/rclone.conf"
    rclone.parent.mkdir(parents=True)
    rclone.write_text("[fixture]\ntype = local\n")
    vault = {"backup_secrets": {"restic_password": SECRET}}
    def run(args, env, timeout):
        assert args == ["/usr/bin/restic", "--no-cache", "--repo", "rclone:fixture:backup",
                        "-o", "rclone.program=/usr/local/bin/rclone", "snapshots", "--json"]
        assert env["RCLONE_CONFIG"] == str(rclone) and env["RESTIC_PASSWORD"] == SECRET and timeout == 300
        return 0
    kwargs = {"username": "fixture", "home": tmp_path, "uid": 1000, "run": run, "program_check": lambda _: True}
    rclone.chmod(0o644)
    assert backup_verify.verify(selected, vault, "access", True, **kwargs)["status"] == "unknown"
    rclone.chmod(0o600)
    assert backup_verify.verify(selected, vault, "access", True, **kwargs)["status"] == "verified"
    selected["backup"]["install_rclone"] = False
    selected["backup"]["rclone_program"] = "/home/fixture/custom-rclone"
    assert backup_verify.verify(selected, vault, "access", True, **kwargs)["status"] == "unknown"
