"""Verify standalone task initialization and security-sensitive configuration."""

import builtins
import sys

import pytest

from conftest import load_module


@pytest.mark.parametrize(("task", "namespace", "operation", "field", "expected"), [
    ("git.py", "files", "put", "dest", "/home/standalone/.gitconfig"),
    ("mc.py", "files", "put", "dest", "/home/standalone/.config/mc/solarized.ini"),
    ("powerline.py", "files", "put", "dest", "/home/standalone/.p10k.zsh"),
    ("scripts.py", "files", "sync", "dest", "/home/standalone/scripts/"),
    ("ssh_config.py", "files", "template", "dest", "/home/standalone/.ssh/config"),
    ("syncthing.py", "systemd", "service", "service", "syncthing@standalone"),
    ("tmux.py", "files", "put", "dest", "/home/standalone/.tmux.conf"),
    ("vpn.py", "server", "service", "service", "wg-quick@wg0"),
    ("zsh.py", "files", "put", "dest", "/home/standalone/.local/bin/hyfetch-song"),
    ("dehydrated.py", "files", "template", "dest", "/etc/dehydrated/config"),
    ("apparmor.py", "server", "service", "service", "apparmor"),
    ("flatpak.py", "apt", "packages", "packages", ["flatpak"]),
    ("wireguard.py", "apt", "packages", "packages", ["wireguard"]),
    ("ssh_keys.py", "server", "user_authorized_keys", "user", "standalone"),
], ids=["git", "mc", "powerline", "scripts", "ssh-config", "syncthing", "tmux", "vpn", "zsh",
        "dehydrated", "apparmor", "flatpak", "wireguard", "ssh-keys"])
def test_standalone_task_uses_initialized_host_context(
    pyinfra_task_harness, monkeypatch, tmp_path, task, namespace, operation, field, expected,
):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    common = load_module("common.py", "test_standalone_common")
    initialization = []

    def initialize(host, **kwargs):
        assert host is harness.host
        initialization.append(kwargs)
        monkeypatch.setattr(builtins, "homedir", host.data["homedir"], raising=False)
        monkeypatch.setattr(builtins, "secrets", {})
    monkeypatch.setattr(common, "initialize", initialize)
    monkeypatch.setitem(sys.modules, "common", common)
    monkeypatch.delattr(builtins, "homedir")
    scripts = tmp_path / "files" / "scripts" / "nested"
    scripts.mkdir(parents=True)
    (scripts / "example").touch()
    monkeypatch.chdir(tmp_path)
    harness.explicit_facts[("Ipv4Addrs", None)] = {}
    harness.load(task, {
        "homedir": "/home/standalone", "username": "standalone", "usergroup": "standalone",
        "wireguard_interface": "wg0", "local_network_cidr": "192.0.2.0/24",
        "ssh_keys": [], "ssh_authorized_keys_enabled": True, "ssh_authorized_keys": {"standalone": "ssh-ed25519 synthetic"},
    })
    assert initialization == ([{"check_flatpak": True}] if task == "flatpak.py" else [{}])
    assert any(entry[:2] == (namespace, operation) and entry[2].get(field) == expected for entry in harness.calls)
    if task == "scripts.py":
        links = [entry[2] for entry in harness.calls if entry[:2] == ("files", "link")]
        assert [(link["path"], link["target"]) for link in links] == [
            ("/usr/local/bin/example", "/home/standalone/scripts/nested/example"),
        ]
    assert harness.fact_requests == ([("Ipv4Addrs", None)] if task == "vpn.py" else [])


@pytest.mark.parametrize(("key", "message"), [
    ({"name": "../bad"}, "Invalid SSH key name"),
    ({"name": "example", "type": "dsa"}, "Unsupported SSH key type"),
    ({"name": "example", "type": "rsa", "bits": 2048}, "at least 3072 bits"),
], ids=["path", "algorithm", "weak-rsa"])
def test_ssh_key_validation_precedes_generation(pyinfra_task_harness, key, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("ssh_keys.py", {"ssh_keys": [key], "ssh_authorized_keys": {}})
    assert not any(entry[0] == "server" for entry in harness.calls)
    assert not any(entry[:2] == ("files", "file") for entry in harness.calls)
    assert not harness.fact_requests


@pytest.mark.parametrize(("private", "public"), [(False, False), (True, False), (True, True)])
def test_rsa_key_generation_preserves_existing_keys(pyinfra_task_harness, monkeypatch, private, public):
    harness = pyinfra_task_harness
    monkeypatch.setattr(builtins, "secrets", {"ssh": {"default_passphrase": "synthetic-passphrase"}})
    requests = []

    def fact(fact_type, **kwargs):
        assert fact_type.__name__ == "File"
        requests.append(kwargs["path"])
        return {"/home/tester/.ssh/example": private, "/home/tester/.ssh/example.pub": public}[kwargs["path"]]
    harness.host.get_fact = fact
    harness.load("ssh_keys.py", {
        "ssh_keys": [{"name": "example", "type": "rsa", "bits": 3072}],
        "ssh_authorized_keys": {},
    })
    generate = next(entry[2] for entry in harness.calls if entry[:2] == ("server", "shell"))
    assert generate["_if"][0]() == (not (private and public))
    assert "-t rsa" in generate["commands"][0]
    assert "-b 3072" in generate["commands"][0]
    assert "-N synthetic-passphrase" in generate["commands"][0]
    assert requests == ["/home/tester/.ssh/example", "/home/tester/.ssh/example.pub"]
    assert {entry[2]["path"]: entry[2]["mode"] for entry in harness.calls if entry[:2] == ("files", "file")} == {
        "/home/tester/.ssh/example": "600", "/home/tester/.ssh/example.pub": "644",
    }


@pytest.mark.parametrize(("options", "message"), [
    ({"interface": ""}, "valid Linux interface name"),
    ({"interface": "eth 0"}, "valid Linux interface name"),
    ({"interface": 1}, "valid Linux interface name"),
    ({"upload": {"path": "relative"}}, "must be an absolute path"),
    ({"upload": {"path": 123}}, "must be an absolute path"),
    ({"upload": {"path": "/srv/samba/download"}}, "paths must be different"),
    ({"allowed_networks": []}, "at least one LAN/VPN CIDR"),
    ({"allowed_networks": "192.0.2.0/24"}, "at least one LAN/VPN CIDR"),
], ids=["empty-interface", "interface-syntax", "interface-type", "relative", "path-type",
        "same-path", "empty-network", "network-type"])
def test_samba_rejects_unsafe_configuration(pyinfra_task_harness, options, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("samba.py", {"samba": {"enabled": True, "allowed_networks": ["192.0.2.0/24"], **options}})
    assert not harness.calls
    assert not harness.fact_requests
