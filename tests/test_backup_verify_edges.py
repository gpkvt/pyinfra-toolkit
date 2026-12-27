"""Exercise backup verification trust boundaries and failure states without repository access."""

from pathlib import Path
import pytest

from helpers import backup_verify


SECRET = "synthetic-backup-verification-secret-918"


def restic_config():
    return {"username": "fixture", "homedir": "/home/fixture", "backup": {
        "enabled": True, "backend": "restic", "target": "local", "repository": "/srv/backup"}}


def opts(**values):
    adapters = {key: values.pop(key) for key in ("run", "program_check", "version_query", "local_check")
                if key in values}
    return backup_verify.VerificationOptions(
        username=values.pop("username", "fixture"), home=values.pop("home", Path("/home/fixture")),
        uid=values.pop("uid", 1000), adapters=backup_verify.VerificationAdapters(**adapters), **values)


def test_base_environment_does_not_inherit_backend_or_shell_overrides(tmp_path):
    environment = backup_verify.base_environment(tmp_path)
    assert environment == {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "LC_ALL": "C"}
    assert "RESTIC_PASSWORD" not in environment
    assert "BORG_PASSPHRASE" not in environment
    assert "BORG_RELOCATED_REPO_ACCESS_IS_OK" not in environment


def test_local_repository_remote_consent_short_circuits_path_inspection(tmp_path):
    assert backup_verify.local_repository_allowed(str(tmp_path / "not-created"), True, None)


@pytest.mark.parametrize("configured,secrets,mode", [
    ({}, {}, "access"),
    ({"backup": None}, {}, "access"),
    ({"backup": {"enabled": False}}, {}, "access"),
    ({"backup": {"enabled": True}}, {}, "access"),
    (restic_config(), {"backup_secrets": {}}, "unknown"),
])
def test_verify_returns_unknown_for_unconfigured_or_missing_credentials(configured, secrets, mode):
    result = backup_verify.verify(configured, secrets, mode, options=opts())
    assert result == {"setting": "backup-" + mode, "status": "unknown"}


def test_verify_rejects_invalid_modes_options_and_unknown_arguments():
    for result in (
        backup_verify.verify(restic_config(), {"backup_secrets": {"restic_password": SECRET}}, "repair",
                             options=opts()),
        backup_verify.verify(restic_config(), {"backup_secrets": {"restic_password": SECRET}}, "access",
                             options=opts(timeout=True)),
        backup_verify.verify(restic_config(), {"backup_secrets": {"restic_password": SECRET}}, "access",
                             options=opts(timeout=0)),
        backup_verify.verify(restic_config(), {"backup_secrets": {"restic_password": SECRET}}, "access",
                             options=opts(), unexpected=True),
    ):
        assert result["status"] == "unknown"
        assert SECRET not in repr(result)


def test_verify_rejects_wrong_account_and_unsupported_backend_without_subprocess():
    selected = restic_config()
    selected["username"] = "another-user"
    def forbidden(*_args):
        pytest.fail("unexpected process execution")
    options = opts(run=forbidden, program_check=forbidden)
    assert backup_verify.verify(selected, {"backup_secrets": {"restic_password": SECRET}},
                                "access", options=options)["status"] == "unknown"
    selected = restic_config()
    selected["backup"]["backend"] = "unknown"
    assert backup_verify.verify(selected, {"backup_secrets": {"restic_password": SECRET}},
                                "access", options=options)["status"] == "unknown"


def test_verify_converts_adapter_errors_to_unknown_without_leaking_details():
    def failed(*_args):
        raise OSError("private synthetic failure " + SECRET)
    result = backup_verify.verify(
        restic_config(), {"backup_secrets": {"restic_password": SECRET}}, "integrity",
        options=opts(run=failed, program_check=lambda _path: True,
                     local_check=lambda _path, _remote: True))
    assert result == {"setting": "backup-integrity", "status": "unknown"}
    assert SECRET not in repr(result)


def test_restic_command_refuses_untrusted_binary_and_remote_program():
    request = backup_verify.VerificationRequest(
        restic_config()["backup"], Path("/home/fixture"), SECRET, "access", None,
        opts(program_check=lambda _path: False))
    assert backup_verify.restic_command(request) is None
    remote = restic_config()["backup"].copy()
    remote.update({"target": "rclone", "repository": "rclone:fixture:backup"})
    request = backup_verify.VerificationRequest(
        remote, Path("/home/fixture"), SECRET, "access", None,
        opts(allow_remote=True, program_check=lambda _path: False))
    assert backup_verify.restic_command(request) is None


def test_borg_command_rejects_unrecognized_version_and_nonlocal_repository():
    selected = restic_config()["backup"].copy()
    selected["backend"] = "borgmatic"
    request = backup_verify.VerificationRequest(
        selected, Path("/root"), SECRET, "data", {},
        backup_verify.VerificationOptions(
            uid=0, username="root", home=Path("/root"),
            adapters=backup_verify.VerificationAdapters(
                program_check=lambda _path: True, local_check=lambda _path, _remote: True,
                version_query=lambda *_args: "borg unknown")))
    assert backup_verify.borg_command(request) is None
    request = backup_verify.VerificationRequest(
        selected, Path("/root"), SECRET, "data", None,
        backup_verify.VerificationOptions(
            uid=0, username="root", home=Path("/root"),
            adapters=backup_verify.VerificationAdapters(
                program_check=lambda _path: True, local_check=lambda _path, _remote: True,
                version_query=lambda *_args: "borg 3.0.0")))
    assert backup_verify.borg_command(request) is None
    request = backup_verify.VerificationRequest(
        selected, Path("/root"), SECRET, "data", None,
        backup_verify.VerificationOptions(
            uid=0, username="root", home=Path("/root"),
            adapters=backup_verify.VerificationAdapters(
                program_check=lambda _path: True, local_check=lambda _path, _remote: False,
                version_query=lambda *_args: "borg 2.0.0")))
    assert backup_verify.borg_command(request) is None


def test_verification_options_legacy_arguments_and_unknown_keywords():
    calls = []
    selected = restic_config()
    secrets = {"backup_secrets": {"restic_password": SECRET}}
    result = backup_verify.verify(
        selected, secrets, "access", True, 120,
        run=lambda _args, _environment, timeout: calls.append(timeout) or 0,
        program_check=lambda _path: True,
        local_check=lambda _path, _remote: True,
        username="fixture", home=Path("/home/fixture"), uid=1000)
    assert result["status"] == "verified" and calls == [120]
    result = backup_verify.verify(selected, secrets, "access", unexpected=True)
    assert result["status"] == "unknown"
    existing = opts(timeout=60)
    result = backup_verify.verify(
        selected, secrets, "access", options=existing, allow_remote=True,
        run=lambda _args, _environment, timeout: calls.append(timeout) or 0,
        program_check=lambda _path: True,
        local_check=lambda _path, remote: remote)
    assert result["status"] == "verified" and calls[-1] == 60


def test_trusted_program_rejects_missing_and_symlink_paths(tmp_path):
    assert not backup_verify.trusted_program(tmp_path / "missing")
    executable = tmp_path / "tool"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    link = tmp_path / "linked"
    link.symlink_to(executable)
    assert not backup_verify.trusted_program(link)
