"""Validation tests for WireGuard interface configuration."""

from pathlib import Path

from jinja2 import Environment, StrictUndefined
import pytest


@pytest.mark.parametrize("interface", ["../escape", "interface/name", "way-too-long-interface"])
def test_wireguard_rejects_invalid_interface_names(
    pyinfra_task_harness, monkeypatch, interface,
):
    monkeypatch.setattr(
        pyinfra_task_harness.host, "toolkit_secrets",
        {"wireguard": {interface: {"privatekey": "private", "peers": []}}},
        raising=False,
    )
    with pytest.raises(ValueError, match="Invalid WireGuard interface name"):
        pyinfra_task_harness.load("wireguard.py", {
            "wireguard_config": {interface: {"interface": {"Address": ["10.0.0.2/32"]}}},
        })


def test_wireguard_rejects_missing_interface_secrets(pyinfra_task_harness, monkeypatch):
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {"wireguard": {}}, raising=False)
    with pytest.raises(ValueError, match="Missing WireGuard secrets"):
        pyinfra_task_harness.load("wireguard.py", {
            "wireguard_config": {
                "wg0": {"interface": {"Address": ["10.0.0.2/32"]}},
            },
        })


def test_wireguard_rejects_missing_private_key(pyinfra_task_harness, monkeypatch):
    monkeypatch.setattr(
        pyinfra_task_harness.host, "toolkit_secrets",
        {"wireguard": {"wg0": {"peers": []}}},
        raising=False,
    )
    with pytest.raises(ValueError, match="requires a privatekey"):
        pyinfra_task_harness.load("wireguard.py", {
            "wireguard_config": {
                "wg0": {"interface": {"Address": ["10.0.0.2/32"]}},
            },
        })


def test_wireguard_deploys_valid_interface_with_matching_secret(
    pyinfra_task_harness, monkeypatch,
):
    monkeypatch.setattr(
        pyinfra_task_harness.host, "toolkit_secrets",
        {"wireguard": {"wg0": {"privatekey": "private", "peers": []}}},
        raising=False,
    )
    pyinfra_task_harness.load("wireguard.py", {
        "wireguard_config": {
            "wg0": {"interface": {"Address": ["10.0.0.2/32"]}},
        },
    })
    operation = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "template"
        and kwargs.get("dest") == "/etc/wireguard/wg0.conf"
    )
    assert operation["secrets"] == {"privatekey": "private", "peers": []}
    assert operation["config"] == {"interface": {"Address": ["10.0.0.2/32"]}}
    assert operation["user"] == operation["group"] == "root"
    assert operation["mode"] == "640"
    assert operation["_sudo"] is True


@pytest.mark.parametrize("mtu,private_key,peer_key", [
    (1420, "SYNTHETIC_PRIVATE_KEY", "SYNTHETIC_PEER"),
    (1400, "SYNTHETIC_OTHER_PRIVATE", "SYNTHETIC_OTHER_PEER"),
])
def test_wireguard_template_renders_all_addresses_and_peers(mtu, private_key, peer_key):
    """Check the actual deployment template rather than a second config parser."""
    template = Path(__file__).resolve().parents[1] / "templates/wireguard.conf.j2"
    config = {"interface": {"Address": ["192.0.2.1/32", "2001:db8::1/128"], "MTU": mtu}}
    credentials = {"privatekey": private_key, "peers": [{"PublicKey": peer_key, "AllowedIPs": "192.0.2.0/24"}]}
    environment = Environment(undefined=StrictUndefined, keep_trailing_newline=True)
    rendered = environment.from_string(template.read_text(encoding="utf-8")).render(
        config=config, secrets=credentials,
    )
    assert [line for line in rendered.splitlines() if line.strip()] == [
        "[Interface]", f"PrivateKey = {private_key}", "Address = 192.0.2.1/32",
        "Address = 2001:db8::1/128", f"MTU = {mtu}", "[Peer]",
        f"PublicKey = {peer_key}", "AllowedIPs = 192.0.2.0/24",
    ]
