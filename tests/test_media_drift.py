"""Read-only Samba and MPD comparisons against the actual deployment templates."""

import hashlib
import json
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

from helpers import config_drift, media_drift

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
    assert media_drift.samba_current(desired, tmp_path) is True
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
                                                {"ActiveState": "inactive"}) is True


def test_mpd_scan_marker_and_lifecycle(tmp_path):
    """Inspect a saved marker and explicit lifecycle, without querying MPD."""
    settings = media_drift.mpd_settings({"music_directory": "/srv/music"}, None)
    marker = tmp_path / "var/lib/pyinfra-mpd/library.scan"
    marker.parent.mkdir(parents=True)
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, None) is False
    marker.write_text(hashlib.sha256(b"/srv/music").hexdigest() + "\n", encoding="utf-8")
    database = tmp_path / "var/lib/mpd/tag_cache"
    database.parent.mkdir(parents=True)
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, None) is False
    database.write_bytes(b"fixture database")
    def lifecycle(scope, unit, entry, root):
        assert scope == "system" and root == tmp_path
        assert entry == {"enabled": True, "running": True}
        return unit != "mpd.socket"
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, lifecycle) is False
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, None) is None

    def current(scope, unit, entry, root):
        assert scope == "system" and root == tmp_path
        assert unit in {"mpd.service", "mpd.socket"}
        assert entry == {"enabled": True, "running": True}
        return True

    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, current) is True
    assert database.read_bytes() == b"fixture database"
    database.write_bytes(b"")
    assert media_drift.mpd_aux_current(settings, tmp_path, tmp_path, True, None, current) is False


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
    assert media_drift.samba_firewall_current(config, False, query) is True


def test_mpd_desktop_positive_evidence_requires_activation_marker(tmp_path, monkeypatch):
    home = tmp_path / "home"
    desired = {"server": {"enabled": True, "mode": "user"}, "client": {"enabled": True}}
    settings = media_drift.mpd_settings(desired["server"], str(home))
    state = home / ".local/state/pyinfra-mpd"
    state.mkdir(parents=True)
    config = render(home, ".config/pyinfra-mpd/mpd.conf", "mpd/user-mpd.conf.j2",
                    state_directory=str(state), **settings)
    unit = render(home, ".config/systemd/user/pyinfra-mpd.service", "mpd/user.service.j2")
    user_marker = tmp_path / "etc/pyinfra-mpd-user-mode"
    user_marker.parent.mkdir()
    user_marker.write_text("tester\n", encoding="utf-8")
    for name in ("mpd.service", "mpd.socket"):
        render(tmp_path, f"etc/systemd/system/{name}.d/98-pyinfra-desktop.conf", "mpd/desktop-guard.conf.j2")
    (state / "library.scan").write_text(hashlib.sha256(settings["music_directory"].encode()).hexdigest() + "\n",
                                       encoding="utf-8")
    (state / "tag_cache").write_bytes(b"fixture database")
    marker = state / "service.config.sha256"
    expected = {
        ("system", "mpd.service"): {"enabled": False, "running": False},
        ("system", "mpd.socket"): {"enabled": False, "running": False},
        ("user", "pyinfra-mpd.service"): {"enabled": True, "running": True},
    }
    states = dict.fromkeys(expected, True)

    def lifecycle(scope, name, policy, root):
        assert root == tmp_path and policy == expected[scope, name]
        return states[scope, name]

    def packages_current(packages):
        assert packages == ["mpd", "mpc", "ncmpcpp"]
        return True

    monkeypatch.setattr(config_drift, "apt_current", packages_current)
    monkeypatch.setattr(config_drift, "unit_lifecycle_current", lifecycle)

    def current(repository=ROOT):
        return config_drift.mpd_audit_current(desired, tmp_path, home, "tester", True, repository)

    assert current() is False
    marker.write_text("".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path}\n"
                              for path in (config, unit)), encoding="utf-8")
    before = marker.read_bytes(), marker.stat().st_mtime_ns
    assert current() is True
    assert current(None) is None
    states["user", "pyinfra-mpd.service"] = None
    assert current() is None
    states["user", "pyinfra-mpd.service"] = False
    assert current() is False
    states["user", "pyinfra-mpd.service"] = True
    assert (marker.read_bytes(), marker.stat().st_mtime_ns) == before
    config.write_text("changed", encoding="utf-8")
    assert current() is False


@pytest.mark.parametrize(("deep", "aux", "acl", "expected"), [
    (False, True, None, None),
    (True, True, True, True),
    (True, True, None, None),
    (True, None, True, None),
    (True, None, False, False),
    (True, False, None, False),
])
def test_mpd_managed_acl_needs_positive_deep_evidence(monkeypatch, deep, aux, acl, expected):
    desired = {"server": {"enabled": True, "manage_acl": True, "music_directory": "/srv/music"}}
    root, home = Path("/"), Path("/home/tester")

    def saved(config, selected_root, selected_home, username, same_user, packages_current):
        assert (config, selected_root, selected_home, username, same_user, packages_current) == (
            desired, root, home, "tester", True, config_drift.apt_current,
        )
        return True

    def auxiliary(settings, selected_root, selected_home, same_user, repository, lifecycle):
        assert settings["manage_acl"] and settings["music_directory"] == "/srv/music"
        assert (selected_root, selected_home, same_user, repository, lifecycle) == (
            root, home, True, ROOT, config_drift.unit_lifecycle_current,
        )
        return aux

    calls = []

    def acl_current(settings, repository, query):
        assert settings["manage_acl"] and repository == ROOT and query is config_drift.query
        calls.append(True)
        return acl

    monkeypatch.setattr(media_drift, "mpd_current", saved)
    monkeypatch.setattr(media_drift, "mpd_aux_current", auxiliary)
    monkeypatch.setattr(media_drift, "mpd_acl_current", acl_current)
    result = config_drift.mpd_audit_current(desired, root, home, "tester", True, ROOT, deep=deep)
    assert result is expected
    assert bool(calls) is (deep and aux is not False)


def test_stopped_samba_needs_complete_positive_deep_evidence(monkeypatch):
    desired = {"enabled": True, "allowed_networks": ["192.0.2.0/24"]}
    root = Path("/")
    values = {"permissions": True, "markers": (False, False, False)}

    def saved(config, selected_root):
        assert config == desired and selected_root == root
        return True

    def auxiliary(config, selected_root, repository, packages):
        assert config == desired and selected_root == root and repository == ROOT and packages is config_drift.apt_current
        return True

    def upload(config, query):
        assert config == desired and query is config_drift.query
        return values["permissions"]

    def apparmor(selected_root):
        assert selected_root == root
        return True

    def markers(selected_root):
        assert selected_root == root
        return values["markers"]

    replies = {
        ("systemctl", "show", "--property=UnitFileState,ActiveState", "--", "smbd.service"):
            "UnitFileState=masked\nActiveState=inactive\n",
        ("systemctl", "show", "--property=UnitFileState,ActiveState", "--", "samba-idle.timer"):
            "ActiveState=inactive\n",
        ("nft", "-j", "list", "tables"): '{"nftables":[]}',
    }

    monkeypatch.setattr(media_drift, "samba_current", saved)
    monkeypatch.setattr(media_drift, "samba_aux_current", auxiliary)
    monkeypatch.setattr(media_drift, "samba_upload_current", upload)
    monkeypatch.setattr(media_drift, "samba_apparmor_current", apparmor)
    monkeypatch.setattr(config_drift, "samba_session_markers", markers)
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    assert config_drift.samba_audit_current(desired, root, ROOT, deep=True) is True
    assert config_drift.samba_audit_current(desired, root, ROOT) is None
    values["permissions"] = False
    assert config_drift.samba_audit_current(desired, root, ROOT, deep=True) is False
    values["permissions"] = True
    values["markers"] = (False, True, False)
    assert config_drift.samba_audit_current(desired, root, ROOT, deep=True) is None
