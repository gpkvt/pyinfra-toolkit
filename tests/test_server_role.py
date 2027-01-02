"""Regression tests for the opt-in server role."""

from pathlib import Path

import pytest

from helpers.task_selection import selectable_tasks


def test_server_role_is_disabled_by_default(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"enabled": False}})
    harness.load("server/deploy.py")
    assert "sshd" not in harness.host.data.get("portable_preferences", {})


@pytest.mark.parametrize("name", ["../outside", "bad/name", "bad name", ""])
def test_nginx_rejects_unsafe_site_names(pyinfra_task_harness, name):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"nginx": {"sites": {name: "server {}"}}}})
    with pytest.raises(ValueError, match="safe filenames"):
        harness.load("server/nginx.py")
    assert not harness.calls


def test_nginx_rejects_empty_site_content_before_package_changes(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"nginx": {"sites": {"example": "  "}}}})
    with pytest.raises(ValueError, match="non-empty text"):
        harness.load("server/nginx.py")
    assert not harness.calls


def test_nginx_validates_and_reconciles_sites(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"nginx": {"sites": {"example": "server { listen 80; }"}}}})
    harness.load("server/nginx.py")
    assert any(call[1] == "packages" and "nginx" in call[2]["packages"] for call in harness.calls)
    assert any(call[1] == "template" and call[2]["dest"] == "/etc/nginx/sites-available/pyinfra-toolkit-example" for call in harness.calls)
    assert any(call[1] == "link" and call[2]["path"] == "/etc/nginx/sites-enabled/pyinfra-toolkit-example" for call in harness.calls)
    assert any(call[1] == "shell" and call[2]["commands"] == ["nginx -t"] for call in harness.calls)
    reload = next(call for call in harness.calls if call[1] == "shell" and call[2]["commands"] == ["systemctl reload nginx"])
    assert reload[2]["_if"]() is False


def test_server_ssh_policy_uses_existing_validated_preferences(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"enabled": True, "ssh": {"enabled": True, "options": {"Port": 2222}}}})
    harness.load("server/deploy.py")
    options = harness.host.data["portable_preferences"]["sshd"]
    assert options["PermitRootLogin"] == "no"
    assert options["PasswordAuthentication"] == "no"
    assert options["Port"] == 2222


def test_server_ssh_rejects_conflicting_existing_sshd_preferences(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({
        "server": {"enabled": True, "ssh": {"enabled": True}},
        "portable_preferences": {"sshd": {"Port": 22}},
    })
    with pytest.raises(ValueError, match="conflicts"):
        harness.load("server/deploy.py")


def test_server_firewall_preserves_ssh_and_opens_nginx_ports(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"nginx": {"enabled": True}, "firewall": {"rules": {"custom": {"action": "Allow", "rule": "8443/tcp"}}}}})
    harness.load("server/firewall.py")
    assert harness.host.data["ufw"]["ssh"] == "Allow"
    assert harness.host.data["ufw"]["http"]["rule"] == "80/tcp"
    assert harness.host.data["ufw"]["https"]["rule"] == "443/tcp"
    assert harness.host.data["ufw"]["custom"]["rule"] == "8443/tcp"


@pytest.mark.parametrize(("ssh", "rules", "expected"), [
    ({"enabled": True, "options": {"Port": 2222}}, {}, {"action": "Allow", "rule": "2222/tcp"}),
    ({"enabled": True, "options": {"Port": 22}}, {}, "Allow"),
    ({"enabled": True}, {}, "Allow"),
    ({"enabled": False, "options": {"Port": 2222}}, {}, "Allow"),
    # An existing rule for the port may be restricted on purpose: do not widen it.
    ({"enabled": True, "options": {"Port": 2222}},
     {"admin": {"action": "Allow", "rule": "from 192.0.2.10 to any port 2222 proto tcp"}}, "Allow"),
    ({"enabled": True, "options": {"Port": 2222}}, {"admin": {"action": "Allow", "rule": "22220/tcp"}},
     {"action": "Allow", "rule": "2222/tcp"}),
    ({"enabled": True, "options": {"Port": 2222}}, {"ssh": {"action": "Allow", "rule": "from 192.0.2.10"}},
     {"action": "Allow", "rule": "from 192.0.2.10"}),
])
def test_server_firewall_follows_the_configured_ssh_port(pyinfra_task_harness, ssh, rules, expected):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"enabled": True, "ssh": ssh, "firewall": {"rules": rules}}})
    harness.load("server/firewall.py")
    assert harness.host.data["ufw"]["ssh"] == expected


def test_server_firewall_refuses_ambiguous_legacy_ufw_configuration(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"firewall": {"rules": {}}}, "ufw": {"ssh": "Allow"}})
    with pytest.raises(ValueError, match="server.firewall.rules"):
        harness.load("server/firewall.py")


def test_server_vpn_requires_wireguard_configuration_and_secrets(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({"server": {"vpn": {"enabled": True}}})
    with pytest.raises(ValueError, match="requires wireguard_config"):
        harness.load("server/vpn.py")
    assert not harness.included


def test_server_firewall_opens_configured_wireguard_listener(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.data.update({
        "server": {"vpn": {"enabled": True}, "firewall": {"rules": {}}},
        "wireguard_config": {"wg0": {"interface": {"ListenPort": 51820}}},
    })
    harness.load("server/firewall.py")
    assert harness.host.data["ufw"]["wireguard-wg0"] == {
        "action": "Allow", "rule": "51820/udp",
    }


def test_server_role_tasks_are_discoverable_for_partial_deployments():
    tasks = selectable_tasks(Path(__file__).resolve().parents[1])
    assert {"tasks/server/deploy.py", "tasks/server/firewall.py", "tasks/server/vpn.py",
            "tasks/server/ssh.py", "tasks/server/nginx.py", "tasks/ufw.py",
            "tasks/wireguard.py"} <= tasks


def test_server_vpn_deploys_config_and_enables_interface(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.toolkit_secrets = {"wireguard": {"wg0": {"privatekey": "synthetic-private-key", "peers": []}}}
    harness.host.data.update({
        "server": {"vpn": {"enabled": True}},
        "wireguard_config": {"wg0": {"interface": {"Address": ["10.0.0.1/24"], "ListenPort": 51820}}},
    })
    harness.load("server/vpn.py")
    assert harness.included == ["tasks/wireguard.py"]
    assert any(
        call[1] == "service"
        and call[2]["service"] == "wg-quick@wg0"
        and call[2]["enabled"] is True
        and call[2]["running"] is True
        for call in harness.calls
    )
