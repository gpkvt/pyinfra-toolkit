"""Behavioral checks for read-only local service drift."""

import os
from pathlib import Path

import pytest

from helpers import service_drift as sd


def test_named_cron_drift(monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    reads = []
    def read(account):
        reads.append(account)
        return "# pyinfra-name=backup\n5 * * * * echo selected\n10 * * * * echo unrelated\n"
    monkeypatch.setattr(sd, "read_crontab", read)
    job = {"name": "backup", "command": "echo selected", "minute": 5}
    assert sd.cron_current([job], Path("/"), "local", True) is True
    assert sd.cron_current([{**job, "minute": 6}], Path("/"), "local", True) is False
    assert sd.cron_current([{**job, "present": False}], Path("/"), "local", True) is False
    assert sd.cron_current([{**job, "scope": "root"}], Path("/"), "local", True) is None
    assert sd.cron_current([job], Path("/"), "local", False) is None
    assert reads == ["local"] * 3


def test_cron_ambiguous():
    with pytest.raises(ValueError):
        sd.named_jobs("# pyinfra-name=x\n# pyinfra-name=y\n@daily echo x\n")


def test_ssh_config_and_keys(tmp_path):
    directory = tmp_path / ".ssh"
    directory.mkdir()
    path = directory / "config"
    desired = {"example": "    HostName example.test"}
    assert sd.ssh_current(desired, tmp_path) is False
    path.write_text(sd.SSH_BASELINE + "\nHost example\n    HostName example.test\n", encoding="utf-8")
    path.chmod(0o600)
    assert sd.ssh_current(desired, tmp_path) is True
    assert sd.ssh_current({"example": "HostName other.test"}, tmp_path) is False
    key = "ssh-ed25519 AAAAC3Nza synthetic"
    authorized = directory / "authorized_keys"
    authorized.write_text(key + "\n", encoding="utf-8")
    authorized.chmod(0o600)
    assert sd.authorized_keys_current({"local": [key]}, tmp_path, "local") is True
    assert sd.authorized_keys_current({"local": []}, tmp_path, "local") is False
    assert sd.authorized_keys_current({"local": [key], "other": [key]}, tmp_path, "local") is None
    assert sd.authorized_keys_current({"local": ["keys.pub"]}, tmp_path, "local") is None
    assert authorized.read_text(encoding="utf-8") == key + "\n"


def test_bundled_static_profiles_match_deployment():
    root = Path(__file__).resolve().parents[1]
    assert (root / "templates/ssh_config.j2").read_text(encoding="utf-8").split("{% for")[0] == sd.SSH_BASELINE
    for name, content in sd.UFW_PROFILES.items():
        assert (root / "files/ufw" / name).read_text(encoding="utf-8") == content


def test_ufw_rule_comments_and_defaults():
    replies = {
        ("ufw", "status", "verbose"): "Status: active\nDefault: deny (incoming), allow (outgoing), disabled (routed)\n",
        ("ufw", "show", "added"): "Added user rules (see 'ufw status' for running firewall):\nufw allow 22/tcp comment 'ssh'\n",
    }
    def query(*args):
        return replies[args]
    assert sd.ufw_current({"ssh": "Allow"}, Path("/"), query) is True
    assert sd.ufw_current({"ssh": "Deny"}, Path("/"), query) is False
    replies[("ufw", "show", "added")] = replies[("ufw", "show", "added")].replace("'ssh'", "'old'")
    assert sd.ufw_current({"ssh": "Allow"}, Path("/"), query) is False
    replies[("ufw", "status", "verbose")] = "Status: inactive\n"
    assert sd.ufw_current({"ssh": "Allow"}, Path("/"), query) is False


def test_apt_sources_and_key_material(tmp_path):
    sources = tmp_path / "etc/apt/sources.list.d"
    sources.mkdir(parents=True)
    key = tmp_path / "etc/apt/keyrings/repo.gpg"
    key.parent.mkdir()
    key.write_bytes(b"synthetic")
    repo = {"repository": {"url": "https://example.test", "distribution": "stable", "components": ["main"]},
            "key": {"path": "/etc/apt/keyrings/repo.gpg", "public_data": key.read_bytes().hex()}}
    assert sd.apt_sources_current({"repo": repo}, tmp_path) is False
    (sources / "repo.list").write_text("deb [signed-by=/etc/apt/keyrings/repo.gpg] https://example.test stable main\n", encoding="utf-8")
    assert sd.apt_sources_current({"repo": repo}, tmp_path) is True
    assert sd.apt_sources_current({"repo": {**repo, "key": {"path": "/etc/apt/keyrings/repo.gpg", "url": "https://example.test/key"}}}, tmp_path) is None
    key.write_bytes(b"different")
    assert sd.apt_sources_current({"repo": repo}, tmp_path) is False


def test_syncthing_gui_and_get_only_sharing(tmp_path, monkeypatch):
    config = tmp_path / "config.xml"
    config.write_text("<configuration><gui><address>127.0.0.1:8384</address></gui></configuration>", encoding="utf-8")
    monkeypatch.setattr(sd.syncthing_config, "config_path", lambda: config)
    assert sd.syncthing_current({"gui_address": "127.0.0.1:8384"}, Path("/"), tmp_path) is True
    assert sd.syncthing_current({"gui_address": "127.0.0.1:9999"}, Path("/"), tmp_path) is False
    assert sd.syncthing_current({"gui_address": "127.0.0.1:8384"}, tmp_path, tmp_path) is None



def test_apt_disabled_and_deb822_indentation(tmp_path):
    sources = tmp_path / "etc/apt/sources.list.d"
    sources.mkdir(parents=True)
    repo = {"repository": {"url": "https://example.test", "distribution": "stable"},
            "inline_key": "-----BEGIN PGP PUBLIC KEY BLOCK-----\nSYNTHETIC\n-----END PGP PUBLIC KEY BLOCK-----"}
    assert sd.apt_sources_current({"repo": {"enabled": False}}, tmp_path) is None
    content = sd.apt_repository.deb822_text(repo)
    path = sources / "repo.sources"
    path.write_text(content, encoding="utf-8")
    assert sd.apt_sources_current({"repo": repo}, tmp_path) is True
    path.write_text(content.replace(" SYNTHETIC", "SYNTHETIC"), encoding="utf-8")
    assert sd.apt_sources_current({"repo": repo}, tmp_path) is False


def test_syncthing_selected_sharing_is_get_only(tmp_path, monkeypatch):
    config = tmp_path / "config.xml"
    config.write_text("<configuration><gui><address>127.0.0.1:8384</address></gui></configuration>", encoding="utf-8")
    monkeypatch.setattr(sd.syncthing_config, "config_path", lambda: config)
    own = "-".join(["AAAAAAA"] * 8)
    raw = ("B" * 13 + sd.syncthing_config.ALPHABET[-19 % 32]) * 4
    peer = "-".join(raw[i:i + 7] for i in range(0, 56, 7))
    calls = []

    class ReadOnly:
        """Reject every request except the three selected configuration reads."""

        def request(self, method, endpoint, data=None):
            assert method == "GET" and data is None
            calls.append(endpoint)
            return {"system/status": {"myID": own},
                    "config/devices": [{"deviceID": own}, {"deviceID": peer, "name": "selected"}],
                    "config/folders": []}[endpoint]

    monkeypatch.setattr(sd.syncthing_config, "LocalAPI", lambda _path: ReadOnly())
    desired = {"devices": {peer: {"name": "selected"}}}
    assert sd.syncthing_current(desired, Path("/"), tmp_path) is True
    assert sd.syncthing_current({"devices": {peer: {"name": "changed"}}}, Path("/"), tmp_path) is False
    assert calls == ["system/status", "config/devices", "config/folders"] * 2


def test_ufw_kernel_order_and_hooks(tmp_path):
    directory = tmp_path / "etc/ufw"
    directory.mkdir(parents=True)
    (tmp_path / "etc/default").mkdir()
    (tmp_path / "etc/default/ufw").write_text("IPV6=no\n", encoding="utf-8")
    saved = "*filter\n:ufw-user-input - [0:0]\n:ufw-user-output - [0:0]\n:ufw-user-forward - [0:0]\n-A ufw-user-input -p tcp --dport 22 -j ACCEPT\n-A ufw-user-input -j DROP\nCOMMIT\n"
    (directory / "user.rules").write_text(saved, encoding="utf-8")
    live = saved.replace("*filter\n", "*filter\n:INPUT DROP [0:0]\n:OUTPUT ACCEPT [0:0]\n:FORWARD DROP [0:0]\n")
    for direction in ("input", "output", "forward"):
        live = live.replace("COMMIT", f"-A {direction.upper()} -j ufw-before-{direction}\n-A ufw-before-{direction} -j ufw-user-{direction}\nCOMMIT")
    def query(*args):
        assert args == ("iptables-save",)
        return live
    assert sd.ufw_kernel_current(tmp_path, query) is True
    live = live.replace("--dport 22", "--dport 23")
    assert sd.ufw_kernel_current(tmp_path, query) is False
    live = live.replace("--dport 23", "--dport 22").replace("-A INPUT -j ufw-before-input\n", "")
    assert sd.ufw_kernel_current(tmp_path, query) is False


def test_apt_url_key_requires_authoritative_fingerprints(tmp_path):
    directory = tmp_path / "etc/apt/sources.list.d"
    directory.mkdir(parents=True)
    key = tmp_path / "etc/apt/keyrings/repo.gpg"
    key.parent.mkdir()
    key.write_bytes(b"fixture-public-key")
    repo = {"repository": {"url": "https://example.test", "distribution": "stable", "components": ["main"]},
            "key": {"path": "/etc/apt/keyrings/repo.gpg", "url": "https://example.test/key",
                    "fingerprints": ["A" * 40, "B" * 40]}}
    (directory / "repo.list").write_text("deb [signed-by=/etc/apt/keyrings/repo.gpg] https://example.test stable main\n",
                                       encoding="utf-8")
    records = ["pub:::::::::", "fpr:::::::::" + "A" * 40, "sub:::::::::", "fpr:::::::::" + "B" * 40]

    def read(*args):
        assert args == (*sd.flatpak_config.KEY_QUERY, str(key))
        return "\n".join(records)

    assert sd.apt_sources_current({"repo": repo}, tmp_path, read) is True
    records.extend(["pub:::::::::", "fpr:::::::::" + "C" * 40])
    assert sd.apt_sources_current({"repo": repo}, tmp_path, read) is False
    assert sd.apt_sources_current({"repo": repo}, tmp_path) is None
