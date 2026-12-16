"""Tests for the opt-in Samba dropbox task and its scripts."""
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_samba_is_not_configured_when_disabled(pyinfra_task_harness):
    pyinfra_task_harness.load("samba.py", {"samba": {"enabled": False}})
    assert pyinfra_task_harness.calls == []


def test_samba_configures_two_distinct_shares(pyinfra_task_harness):
    pyinfra_task_harness.load("samba.py", {
        "samba": {
            "enabled": True,
            "allowed_networks": ["192.168.1.0/24"],
            "upload": {"path": "/srv/samba/incoming"},
            "download": {"path": "/srv/samba/outgoing"},
        },
    })
    rendered = [
        call[2] for call in pyinfra_task_harness.calls
        if call[0] == "files" and call[1] == "template"
        and call[2].get("dest") == "/etc/samba/smb.conf"
    ]
    assert len(rendered) == 1
    assert rendered[0]["upload_path"] == "/srv/samba/incoming"
    assert rendered[0]["download_path"] == "/srv/samba/outgoing"


@pytest.mark.parametrize(
    "smbd_masked,smbd_reload_required,idle_reload_required,expected",
    [
        (True, True, False, False),
        (True, True, True, True),
        (False, True, False, True),
        (False, False, False, False),
    ],
)
def test_samba_systemd_reload_ignores_only_intentional_smbd_mask(
    pyinfra_task_harness, smbd_masked, smbd_reload_required,
    idle_reload_required, expected,
):
    fact_calls = []

    def get_fact(fact, *args, **kwargs):
        fact_calls.append((fact, args, kwargs))
        command = kwargs["command"]
        if "NeedDaemonReload" in command:
            return ["yes"] if (
                idle_reload_required or (smbd_reload_required and not smbd_masked)
            ) else []
        if "samba-started" in command:
            return []
        if "systemctl is-enabled smbd.service" in command:
            return ["masked"]
        if "is-active" in command:
            return ["inactive"]
        return []

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("samba.py", {
        "samba": {
            "enabled": True,
            "allowed_networks": ["192.168.1.0/24"],
        },
    })

    shell_operations = {
        kwargs["name"]: kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
    }
    reload_operation = shell_operations["Reload systemd unit definitions when needed"]
    assert reload_operation["_if"]() is expected
    assert any(
        "is-enabled smbd.service" in kwargs["command"]
        and "NeedDaemonReload" in kwargs["command"]
        for _, _, kwargs in fact_calls
    )
    assert shell_operations["Protect existing Samba upload contents from deletion"]["_if"]() is False
    assert shell_operations["Keep Samba stopped until requested"]["_if"]() is False
    assert fact_calls
    assert all(fact.__name__ == "Command" for fact, _, _ in fact_calls)



@pytest.mark.parametrize("state,expected", [
    ("started", False), ("stopped", False), ("active", True), ("unmasked", True),
    ("timer", True), ("counter", True), ("idle-state", True),
])
def test_samba_checks_lifecycle_in_one_read(pyinfra_task_harness, tmp_path, state, expected):
    """Run the real read-only probe with an isolated Samba and systemd state."""
    pyinfra_task_harness.load("samba.py", {
        "samba": {
            "enabled": True,
            "allowed_networks": ["192.168.1.0/24"],
        },
    })
    keep_stopped = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Keep Samba stopped until requested"
    )
    scripts = {
        "systemctl": (
            'case "$*" in\n'
            '"is-active smbd.service") [ "$TEST_STATE" != active ] || echo active;;\n'
            '"is-enabled smbd.service")\n'
            '    if [ "$TEST_STATE" = unmasked ]; then echo enabled; else echo masked; exit 1; fi;;\n'
            '"is-active samba-idle.timer") [ "$TEST_STATE" != timer ] || echo active;;\n'
            '*) exit 42;;\n'
            'esac\n'
        ),
        "nft": '[ "$*" = "list table inet samba_idle" ] || exit 42\n'
               '[ "$TEST_STATE" != counter ] || echo "table inet samba_idle"\n',
    }
    for name, body in scripts.items():
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
    if state == "started":
        (tmp_path / "samba-started").touch()
    if state == "idle-state":
        (tmp_path / "samba-idle.state").touch()
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", TEST_STATE=state)
    reads = []

    def get_fact(fact, *, command, _sudo):
        assert fact.__name__ == "Command" and _sudo
        reads.append(command)
        result = subprocess.run(
            ["sh", "-c", command.replace("/run/", f"{tmp_path}/")],
            env=env, capture_output=True, text=True, check=True, timeout=10,
        )
        return result.stdout.splitlines()

    pyinfra_task_harness.host.get_fact = get_fact
    assert keep_stopped["_if"]() is expected
    assert len(reads) == 1

@pytest.mark.parametrize("network", ["not-a-network", "192.168.1.1/99"])
def test_samba_rejects_invalid_networks(pyinfra_task_harness, network):
    with pytest.raises(ValueError, match="Invalid samba.allowed_networks"):
        pyinfra_task_harness.load("samba.py", {
            "samba": {"enabled": True, "allowed_networks": [network]},
        })


def test_samba_upload_permission_migration_is_conditional(pyinfra_task_harness):
    pyinfra_task_harness.host.get_fact = lambda fact, *args, **kwargs: (
        ["yes"] if "find " in kwargs["command"] else []
    )
    pyinfra_task_harness.load("samba.py", {
        "samba": {
            "enabled": True,
            "allowed_networks": ["192.168.1.0/24"],
        },
    })
    migration = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Protect existing Samba upload contents from deletion"
    )
    assert migration["_if"]() is True
    assert "chown -R root:nogroup" in migration["commands"][0]
    assert "chmod +t" in migration["commands"][1]


def test_samba_share_security_and_lifecycle_are_explicit():
    config = (ROOT / "templates/samba/smb.conf.j2").read_text()
    assert "[Upload]" in config and "guest ok = yes" in config
    assert "inherit owner = yes" in config
    assert "force directory mode = 1000" in config
    assert "[Download]" in config and "read only = yes" in config
    assert "server min protocol = SMB2" in config
    start = (ROOT / "templates/samba/samba-start.j2").read_text()
    stop = (ROOT / "templates/samba/samba-stop.j2").read_text()
    assert "systemctl unmask --quiet smbd.service" in start
    assert "touch /run/samba-started" in start
    assert "ufw show added" in start
    assert "systemctl mask smbd.service" in stop
    assert "rm -f /run/samba-started" in stop
    assert "ufw --force delete" in stop
    assert "samba-idle.timer" in stop
    assert "nft delete table inet samba_idle" in stop
    checker = (ROOT / "templates/samba/samba-idle-check.j2").read_text()
    timer = (ROOT / "templates/samba/samba-idle.timer.j2").read_text()
    assert "CURRENT_BYTES" in checker and "TIMEOUT" in checker
    assert "OnUnitActiveSec=60s" in timer


@pytest.mark.parametrize("timeout", [-1, 1.5, True])
def test_samba_rejects_invalid_idle_timeout(pyinfra_task_harness, timeout):
    with pytest.raises(ValueError, match="samba.idle_timeout"):
        pyinfra_task_harness.load("samba.py", {
            "samba": {
                "enabled": True,
                "allowed_networks": ["192.168.1.0/24"],
                "idle_timeout": timeout,
            },
        })


@pytest.mark.parametrize("timeout", [0, 1, 60, 1799, 1800])
def test_samba_accepts_non_negative_integer_idle_timeout(pyinfra_task_harness, timeout):
    pyinfra_task_harness.load("samba.py", {
        "samba": {
            "enabled": True,
            "allowed_networks": ["192.168.1.0/24"],
            "idle_timeout": timeout,
        },
    })


@pytest.mark.parametrize("available, expected", [(True, True), (False, False)])
def test_samba_apparmor_hook_is_enabled_only_when_supported(
    pyinfra_task_harness, available, expected,
):
    fact_commands = []

    def get_fact(_fact, *_args, **kwargs):
        fact_commands.append(kwargs["command"])
        if "update-apparmor-samba-profile" in kwargs["command"]:
            return ["yes"] if available else []
        return []

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("samba.py", {
        "samba": {
            "enabled": True,
            "allowed_networks": ["192.168.1.0/24"],
        },
    })

    hook_directory = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "directory"
        and kwargs.get("path") == "/etc/systemd/system/smbd.service.d"
    )
    assert hook_directory["_if"]() is expected
    assert any("update-apparmor-samba-profile" in command for command in fact_commands)


@pytest.mark.parametrize("mode,expected", [("auto", True), ("fixed", False)])
def test_samba_deploys_network_policy_without_activating_network(pyinfra_task_harness, mode, expected):
    pyinfra_task_harness.load("samba.py", {"samba": {
        "enabled": True, "allowed_networks": ["192.168.4.0/24"], "network_mode": mode, "ap_ssid": "Offline Dropbox"}})
    calls = pyinfra_task_harness.calls
    packages = next(kwargs["packages"] for namespace, name, kwargs in calls if namespace == "apt" and name == "packages")
    assert ("dnsmasq-base" in packages) is expected
    assert "network-manager" not in packages
    data = next(kwargs for namespace, name, kwargs in calls if namespace == "files" and name == "template"
                and kwargs.get("dest") == "/etc/samba/pyinfra-network.json")
    assert json.loads(data["policy_json"])["network_mode"] == mode
    assert json.loads(data["policy_json"])["ap_ssid"] == "Offline Dropbox"
    assert data["mode"] == "0600"
    assert not any("nmcli" in str(kwargs.get("commands", [])) or "systemctl start pyinfra-samba-session" in str(kwargs.get("commands", []))
                   for _, _, kwargs in calls)


def test_samba_rejects_mode_change_during_live_session(pyinfra_task_harness):
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: ["fixed"]
    with pytest.raises(ValueError, match="Stop the current Samba session"):
        pyinfra_task_harness.load("samba.py", {"samba": {"enabled": True, "allowed_networks": ["192.168.4.0/24"]}})
    assert not pyinfra_task_harness.calls
