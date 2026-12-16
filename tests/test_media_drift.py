"""Read-only Samba and MPD comparisons against the actual deployment templates."""

import json
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

from helpers import media_drift

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=False)


def render(root, path, template, **values):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(TEMPLATES.get_template(template).render(**values) + "\n", encoding="utf-8")
    return target


def test_samba_saved_policy(tmp_path):
    desired = {"enabled": True, "allowed_networks": ["192.0.2.2/24"], "idle_timeout": 60}
    path = render(tmp_path, "etc/samba/smb.conf", "samba/smb.conf.j2", workgroup="WORKGROUP",
                  server_string="On-demand file exchange", interface="lo", network_mode="auto",
                  upload_path="/srv/samba/upload", download_path="/srv/samba/download")
    networks = render(tmp_path, "etc/samba/allowed-networks", "samba/allowed-networks.j2", networks=["192.0.2.0/24"])
    timeout = render(tmp_path, "usr/local/sbin/samba-idle-check", "samba/samba-idle-check.j2", idle_timeout=60)
    original = path.read_bytes()
    assert media_drift.samba_current(desired, tmp_path) is None
    assert path.read_bytes() == original
    path.write_text(original.decode().replace("read only = yes", "read only = no"), encoding="utf-8")
    assert media_drift.samba_current(desired, tmp_path) is False
    path.write_bytes(original)
    timeout.unlink()
    assert media_drift.samba_current(desired, tmp_path) is False
    networks.unlink()
    assert media_drift.samba_current({"enabled": False}, tmp_path) is None


def test_mpd_system_saved_policy(tmp_path):
    settings = media_drift.mpd_settings({"music_directory": "/srv/music", "port": 6601}, None)
    path = render(tmp_path, "etc/pyinfra-mpd.conf", "mpd/mpd.conf.j2", **settings)
    render(tmp_path, "etc/systemd/system/mpd.socket.d/99-pyinfra.conf", "mpd/socket.conf.j2", **settings)
    render(tmp_path, "etc/default/pyinfra-mpd", "mpd/mpd.env.j2")
    render(tmp_path, "etc/systemd/system/mpd.service.d/99-pyinfra.conf", "mpd/service.conf.j2")
    assert media_drift.mpd_saved_current(settings, tmp_path, tmp_path, "tester", True) is True
    path.write_text(path.read_text().replace('device "default"', 'device "other"'), encoding="utf-8")
    assert media_drift.mpd_saved_current(settings, tmp_path, tmp_path, "tester", True) is False


def test_mpd_desktop_saved_policy(tmp_path):
    home = tmp_path / "home"
    settings = media_drift.mpd_settings({"mode": "user"}, str(home))
    path = render(home, ".config/pyinfra-mpd/mpd.conf", "mpd/user-mpd.conf.j2",
                  state_directory=str(home / ".local/state/pyinfra-mpd"), **settings)
    render(home, ".config/systemd/user/pyinfra-mpd.service", "mpd/user.service.j2")
    marker = tmp_path / "etc/pyinfra-mpd-user-mode"
    marker.parent.mkdir()
    marker.write_text("tester\n", encoding="utf-8")
    for unit in ("mpd.socket", "mpd.service"):
        render(tmp_path, f"etc/systemd/system/{unit}.d/98-pyinfra-desktop.conf", "mpd/desktop-guard.conf.j2")
    assert media_drift.mpd_saved_current(settings, tmp_path, home, "tester", False) is None
    assert media_drift.mpd_saved_current(settings, tmp_path, home, "tester", True) is True
    path.unlink()
    assert media_drift.mpd_saved_current(settings, tmp_path, home, "tester", True) is False


@pytest.mark.parametrize("installed", [True, False])
def test_mpd_client_only_checks_packages(tmp_path, installed):
    def packages_current(packages):
        assert packages == ["mpc", "ncmpcpp"]
        return installed
    assert media_drift.mpd_current({"client": {"enabled": True}}, tmp_path, tmp_path, "tester", True, packages_current) is installed


def test_samba_on_demand_lifecycle():
    """Never mark a requested Samba session as drift."""
    assert media_drift.samba_lifecycle_current(True, {"ActiveState": "active"}, {}) is None
    assert media_drift.samba_lifecycle_current(False, {"UnitFileState": "enabled"}, {}) is False
    assert media_drift.samba_lifecycle_current(False, {"UnitFileState": "masked"}, {"ActiveState": "active"}) is False
    assert media_drift.samba_lifecycle_current(False, {"UnitFileState": "masked", "ActiveState": "inactive"},
                                                {"ActiveState": "inactive"}) is None


def test_mpd_scan_marker_and_lifecycle(tmp_path):
    """Inspect a saved marker and explicit lifecycle, without querying MPD."""
    import hashlib  # pylint: disable=import-outside-toplevel
    settings = media_drift.mpd_settings({"music_directory": "/srv/music"}, None)
    marker = tmp_path / "var/lib/pyinfra-mpd/library.scan"
    marker.parent.mkdir(parents=True)
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, None) is False
    marker.write_text(hashlib.sha256(b"/srv/music").hexdigest() + "\n", encoding="utf-8")
    def lifecycle(scope, unit, entry, root):
        assert scope == "system" and root == tmp_path
        assert entry == {"enabled": True, "running": True}
        return unit != "mpd.socket"
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, lifecycle) is False
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, None) is None


def test_deep_local_mount_policy_refuses_network_and_nested_mounts():
    mount = "1 0 8:1 / / rw - ext4 /dev/example rw\n"
    assert media_drift.local_tree_allowed(Path("/srv/music"), mount)
    assert not media_drift.local_tree_allowed(Path("/srv/music"), mount + "2 1 0:42 / /srv/music rw - nfs remote:/music rw\n")
    assert not media_drift.local_tree_allowed(Path("/srv/music"), mount + "2 1 8:2 / /srv/music/nested rw - ext4 /dev/other rw\n")
    assert not media_drift.local_tree_allowed(Path("/"), mount)


def test_deep_upload_and_acl_use_read_only_checks():
    config = {"enabled": True, "allowed_networks": ["192.0.2.0/24"]}
    def find(*args):
        assert args[0:3] == ("/usr/bin/find", "/srv/samba/upload", "-xdev")
        assert "-exec" not in args and "-delete" not in args
        return "drift"
    assert media_drift.samba_upload_current(config, find, lambda _: True) is False
    assert media_drift.samba_upload_current(config, lambda *_: pytest.fail("No traversal"), lambda _: False) is None
    settings = media_drift.mpd_settings({"music_directory": "/srv/music", "manage_acl": True}, None)
    def acl(*args):
        assert args[:3] == ("/usr/bin/python3", "-I", "-c")
        assert args[-2:] == ("check", "/srv/music")
        return "current\n"
    assert media_drift.mpd_acl_current(settings, ROOT, acl, lambda _: True) is True


def test_samba_session_firewall_comparison():
    config = {"enabled": True, "allowed_networks": ["192.0.2.0/24"], "idle_timeout": 60, "network_mode": "fixed"}
    replies = {("ufw", "show", "added"): "Added user rules (see 'ufw status'):\nufw allow from 192.0.2.0/24 to any port 445 proto tcp\n",
               ("nft", "-j", "list", "tables"): '{"nftables":[{"table":{"family":"inet","name":"samba_idle"}}]}'}
    def query(*args):
        return replies[args]
    assert media_drift.samba_firewall_current(config, True, query) is True
    assert media_drift.samba_firewall_current(config, False, query) is False


def test_auto_samba_audit_detects_missing_or_stale_session_table():
    config = {"enabled": True, "allowed_networks": ["192.0.2.0/24"]}
    tables = {"nftables": [{"table": {"family": "inet", "name": "pyinfra_samba_" + "a" * 32}}]}

    def query(*args):
        assert args == ("nft", "-j", "list", "tables")
        return json.dumps(tables)

    assert media_drift.samba_firewall_current(config, True, query) is None
    assert media_drift.samba_firewall_current(config, False, query) is False
    tables["nftables"] = []
    assert media_drift.samba_firewall_current(config, True, query) is False
    assert media_drift.samba_firewall_current(config, False, query) is None
