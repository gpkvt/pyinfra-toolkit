"""Validation tests for WireGuard interface configuration."""

import builtins

import pytest

from helpers import wireguard_config


@pytest.mark.parametrize("interface", ["../escape", "interface/name", "way-too-long-interface"])
def test_wireguard_rejects_invalid_interface_names(
    pyinfra_task_harness, monkeypatch, interface,
):
    monkeypatch.setattr(
        builtins,
        "secrets",
        {"wireguard": {interface: {"privatekey": "private", "peers": []}}},
        raising=False,
    )
    with pytest.raises(ValueError, match="Invalid WireGuard interface name"):
        pyinfra_task_harness.load("wireguard.py", {
            "wireguard_config": {interface: {"interface": {"Address": ["10.0.0.2/32"]}}},
        })


def test_wireguard_rejects_missing_interface_secrets(pyinfra_task_harness, monkeypatch):
    monkeypatch.setattr(builtins, "secrets", {"wireguard": {}}, raising=False)
    with pytest.raises(ValueError, match="Missing WireGuard secrets"):
        pyinfra_task_harness.load("wireguard.py", {
            "wireguard_config": {
                "wg0": {"interface": {"Address": ["10.0.0.2/32"]}},
            },
        })


def test_wireguard_rejects_missing_private_key(pyinfra_task_harness, monkeypatch):
    monkeypatch.setattr(
        builtins,
        "secrets",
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
        builtins,
        "secrets",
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


def test_saved_wireguard_public_and_secret_comparison():
    desired = {"interface": {"Address": ["192.0.2.1/32", "2001:db8::1/128"], "MTU": 1420}}
    credentials = {"privatekey": "SYNTHETIC_PRIVATE_KEY", "peers": [{"PublicKey": "SYNTHETIC_PEER", "AllowedIPs": "192.0.2.0/24"}]}
    saved = ("[Interface]\nPrivateKey = SYNTHETIC_PRIVATE_KEY\nAddress = 192.0.2.1/32\n"
             "Address = 2001:db8::1/128\nMTU = 1420\n\n"
             "[Peer]\nPublicKey = SYNTHETIC_PEER\nAllowedIPs = 192.0.2.0/24\n")
    assert wireguard_config.content_current(desired, saved) is None
    assert wireguard_config.content_current(desired, saved, credentials) is True
    assert wireguard_config.content_current(desired, saved.replace("1420", "1400")) is False
    assert wireguard_config.content_current(desired, saved.replace("SYNTHETIC_PRIVATE_KEY", "OTHER"), credentials) is False
    assert wireguard_config.content_current(desired, saved.replace("SYNTHETIC_PEER", "OTHER"), credentials) is False
    assert wireguard_config.content_current(desired, saved.replace("PrivateKey = SYNTHETIC_PRIVATE_KEY\n", "")) is False


@pytest.mark.parametrize("text", ["[Peer]\nPublicKey = example", "[Interface]\n[Interface]\n", "malformed"])
def test_saved_wireguard_ambiguous_format_is_unknown(text):
    with pytest.raises(ValueError) as error:
        wireguard_config.content_current({"interface": {}}, text)
    assert text not in str(error.value)
