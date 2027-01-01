"""Verify backup deployment fails closed and never wakes an unchanged backup."""

import shlex
from types import SimpleNamespace

import pytest


IDENTITY = {"username": "tester", "usergroup": "tester", "homedir": "/home/tester"}
BACKUP = {"enabled": True, "backend": "restic", "target": "protondrive",
          "repository": "rclone:custom:repo", "install_rclone": False}


@pytest.mark.parametrize("overrides, identity, message", [
    ({}, {"homedir": "relative"}, "absolute homedir"),
    ({"target": "local", "repository": "/"}, {}, "local repository must be an absolute path"),
    ({"target": "unknown"}, {}, "target must be local"),
    ({"rclone_version": "unstable"}, {}, "Invalid Restic rclone_version"),
    ({"rclone_program": "/usr/bin/rclone", "install_rclone": True}, {}, "disable installation for custom paths"),
    ({"configure_rclone": "yes"}, {}, "configure_rclone must be a bool"),
    ({"target": "rclone", "configure_rclone": True}, {}, "requires target protondrive"),
    ({"repository": "rclone:DEFAULT:repo", "configure_rclone": True}, {}, "Unsupported Proton Drive remote name"),
    ({}, {"username": ""}, "requires username and usergroup"),
], ids=["home", "repository", "target", "version", "custom-program", "configure-type",
        "configure-target", "default-remote", "identity"])
def test_invalid_backup_settings_fail_before_discovery(pyinfra_task_harness, monkeypatch, overrides, identity, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr(harness.host, "run_shell_command", lambda *_args, **_kwargs: pytest.fail("Unexpected discovery"))
    with pytest.raises(ValueError, match=message):
        harness.load("workstation/backup.py", {**IDENTITY, **identity, "backup": {**BACKUP, **overrides}})
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize("secret", [[], {"restic_password": ""}, {"restic_password": " x "},
                                   {"restic_password": "bad\nsecret"}, {"restic_password": 123}],
                         ids=["mapping", "empty", "padding", "newline", "type"])
def test_backup_rejects_malformed_password_before_discovery(pyinfra_task_harness, monkeypatch, secret):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"backup_secrets": secret})
    monkeypatch.setattr(harness.host, "run_shell_command", lambda *_args, **_kwargs: pytest.fail("Unexpected discovery"))
    with pytest.raises(ValueError, match="secrets.backup_secrets"):
        harness.load("workstation/backup.py", {**IDENTITY, "backup": BACKUP})
    assert not harness.calls
    assert not harness.fact_requests


def test_disabled_backup_never_queries_or_schedules_operations(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr(harness.host, "run_shell_command", lambda *_args, **_kwargs: pytest.fail("Unexpected discovery"))
    harness.load("workstation/backup.py", {"backup": {"enabled": False}})
    assert not harness.calls
    assert not harness.fact_requests


def current_password(command, **kwargs):
    """Respond only to the configured user's manual password check."""
    assert shlex.split(command)[3:] == ["manual-status", "/home/tester/.config/pyinfra-restic/password", "tester"]
    assert kwargs["_stdin"] is None
    assert kwargs["_sudo"] and kwargs["_sudo_user"] == "tester"
    assert not kwargs["print_input"] and not kwargs["print_output"]
    return True, SimpleNamespace(stdout="current")


@pytest.mark.parametrize("status", ["current", "invalid"])
def test_rclone_configuration_is_not_rewritten_without_confirmed_drift(pyinfra_task_harness, monkeypatch, status):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    values = {key: f"synthetic-private-{key}-856" for key in
              ("username", "password", "2fa", "mailbox_password", "client_uid",
               "client_access_token", "client_refresh_token", "client_salted_key_pass")}
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"backup_secrets": {"protondrive": values}})
    monkeypatch.setattr(harness.host, "run_shell_command", current_password)
    checks = []

    def fact(fact_type, command, **kwargs):
        assert fact_type.__name__ == "Command"
        assert shlex.split(command)[3:] == ["status", "/home/tester/.config/rclone/rclone.conf", "custom", "tester"]
        assert kwargs == {"_sudo": True, "_sudo_user": "tester"}
        checks.append(command)
        return status

    monkeypatch.setattr(harness.host, "get_fact", fact)
    data = {**IDENTITY, "backup": {**BACKUP, "configure_rclone": True}}
    if status == "invalid":
        with pytest.raises(ValueError, match="Cannot safely inspect rclone"):
            harness.load("workstation/backup.py", data)
    else:
        harness.load("workstation/backup.py", data)
        wrapper = next(kwargs["src"].getvalue() for namespace, name, kwargs in harness.calls
                       if (namespace, name) == ("files", "put") and kwargs["dest"].endswith("/run"))
        assert "export RCLONE_CONFIG=/home/tester/.config/rclone/rclone.conf" in wrapper
    assert len(checks) == 1
    assert not any(namespace == "server" for namespace, _, _ in harness.calls)
    assert all(value not in str(harness.calls) + str(checks) for value in values.values())


@pytest.mark.parametrize("version, installed, expected_lookup", [
    ("v1.99.0", "rclone v1.99.0", False),
    ("latest", "rclone v1.99.0", True),
])
def test_upstream_rclone_already_installed_is_noop(pyinfra_task_harness, monkeypatch, version, installed, expected_lookup):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr(harness.host, "run_shell_command", current_password)
    lookup = "curl -fsSL --max-time 20 https://downloads.rclone.org/version.txt"
    installed_query = " /usr/local/bin/rclone version 2>/dev/null | head -n 1"
    harness.explicit_facts[("Command", lookup)] = "rclone v1.99.0"
    harness.explicit_facts[("Command", installed_query)] = installed
    harness.load("workstation/backup.py", {**IDENTITY, "backup": {**BACKUP, "install_rclone": True,
                                                               "rclone_version": version}})
    assert harness.fact_requests == (
        [("Command", lookup), ("Command", installed_query)] if expected_lookup else [("Command", installed_query)]
    )
    assert not any(namespace == "server" for namespace, _, _ in harness.calls)


def test_failed_rclone_release_discovery_never_schedules_binary_install(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    monkeypatch.setattr(harness.host, "run_shell_command", current_password)
    lookup = "curl -fsSL --max-time 20 https://downloads.rclone.org/version.txt"
    harness.explicit_facts[("Command", lookup)] = ""
    with pytest.raises(ValueError, match="Unable to resolve stable upstream"):
        harness.load("workstation/backup.py", {**IDENTITY, "backup": {**BACKUP, "install_rclone": True}})
    assert harness.fact_requests == [("Command", lookup)]
    assert not any(namespace == "server" for namespace, _, _ in harness.calls)
