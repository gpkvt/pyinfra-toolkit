"""Exercise privacy-safe local comparisons on disposable fixtures."""

import json
from pathlib import Path
import subprocess

import pytest

from helpers import apt_periodic, config_drift, cups_preferences, systemd_settings, wireguard_config


def test_literal_drift_and_unknown(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        f"username = 'tester'\nhomedir = {str(home)!r}\n"
        "hostname = 'configured'\napt_packages = ['curl']\n"
        "supplementary_groups = ['audio']\nflatpak_packages = ['org.example.App']\n"
        "git_settings = get_settings()\nraise RuntimeError('must never execute')\n",
        encoding="utf-8",
    )
    def read(*args):
        replies = {
            ("hostnamectl", "--static"): "other\n",
            ("dpkg-query", "-W", "-f=${Package}\\t${Architecture}\\t${db:Status-Status}\\n"): "curl\tamd64\tinstalled\n",
            ("id", "-Gn", "--", "tester"): "tester audio\n",
            ("flatpak", "list", "--user", "--columns=application"): "org.example.App\n",
        }
        return replies[args]
    monkeypatch.setattr(config_drift, "query", read)
    rows = config_drift.audit([inventory], root=tmp_path, home=home, username="tester")
    statuses = {row["setting"]: row["status"] for row in rows}
    assert statuses["hostname"] == "drift"
    assert statuses["apt_packages"] == "current"
    assert statuses["supplementary_groups"] == "current"
    assert statuses["flatpak_packages"] == "current"
    assert statuses["git_settings"] == "unknown"
    assert "configured" not in json.dumps(rows)
    assert "org.example.App" not in json.dumps(rows)
    assert config_drift.audit([inventory], root=tmp_path, home=home, username="different")[3]["status"] == "unknown"


def test_desktop_and_mount_comparison_preserves_files(tmp_path):
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    (tmp_path / "etc").mkdir()
    mime = home / ".config/mimeapps.list"
    mime.write_text("[Default Applications]\ntext/plain=editor.desktop;\n", encoding="utf-8")
    fstab = tmp_path / "etc/fstab"
    fstab.write_text("UUID=example /mnt/data ext4 defaults,nofail 0 2\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\n"
                         "desktop = {'enabled': True, 'mime_defaults': {'text/plain': ['editor.desktop']}}\n"
                         "mounts = {'/mnt/data': {'source': 'UUID=example', 'fstype': 'ext4', 'passno': 2}}\n", encoding="utf-8")
    original = mime.read_bytes(), fstab.read_bytes()
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path, home=home, username="tester")}
    assert rows["desktop"] == rows["mounts"] == "current"
    assert (mime.read_bytes(), fstab.read_bytes()) == original
    inventory.write_text(inventory.read_text(encoding="utf-8").replace("editor.desktop", "other.desktop"), encoding="utf-8")
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path, home=home, username="tester")}
    assert rows["desktop"] == "drift"


def test_duplicate_declarations_are_unknown(tmp_path, monkeypatch):
    first, second = tmp_path / "first.py", tmp_path / "second.py"
    for path in (first, second):
        path.write_text("hostname = 'private'\n", encoding="utf-8")
    def unexpected(*_args):
        pytest.fail("Ambiguous inventory must not be queried")
    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = config_drift.audit([first, second], root=tmp_path, home=Path("/home/tester"), username="tester")
    assert rows[0] == {"setting": "hostname", "status": "unknown"}


def test_mutated_literal_is_unknown(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("apt_packages = ['curl']\napt_packages.append('other')\n", encoding="utf-8")
    def unexpected(*_args):
        pytest.fail("Computed inventory must not be queried")
    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory])}
    assert rows["apt_packages"] == "unknown"


def test_systemd_dropin_drift(tmp_path):
    desired = {"logind": {"HandleLidSwitch": "suspend", "IdleAction": "lock"}}
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"systemd_settings = {desired!r}\n", encoding="utf-8")
    path = tmp_path / "etc/systemd/logind.conf.d/90-pyinfra-toolkit.conf"
    path.parent.mkdir(parents=True)
    def status():
        rows = config_drift.audit([inventory], root=tmp_path)
        assert "HandleLidSwitch" not in json.dumps(rows)
        return {row["setting"]: row["status"] for row in rows}["systemd_settings"]
    assert status() == "drift"
    path.write_text(systemd_settings.render("logind", desired["logind"]), encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert status() == "current"
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    path.write_text("[Login]\nHandleLidSwitch=ignore\n", encoding="utf-8")
    assert status() == "drift"
    path.unlink()
    path.symlink_to(path.parent / "missing")
    assert status() == "unknown"
    assert config_drift.systemd_settings_current({"logind": {}}, tmp_path) is None


def test_systemd_unreadable_dropin_unknown(tmp_path, monkeypatch):
    path = tmp_path / "etc/systemd/logind.conf.d/90-pyinfra-toolkit.conf"
    path.parent.mkdir(parents=True)
    path.touch()
    def denied(_path):
        raise PermissionError("synthetic-private-value")
    monkeypatch.setattr(Path, "read_bytes", denied)
    assert config_drift.systemd_settings_current({"logind": {"IdleAction": "lock"}}, tmp_path) is None


def test_gtk_drift_reads_only_persisted_user_preferences(tmp_path):
    home = tmp_path / "home"
    path = home / ".config/gtk-3.0/settings.ini"
    path.parent.mkdir(parents=True)
    desired = {"gtk3": {"Settings.gtk-enable-animations": False, "Settings.gtk-font-name": "Noto Sans 11"}}
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\nportable_preferences = {desired!r}\n",
                         encoding="utf-8")
    def status(username="tester"):
        rows = config_drift.audit([inventory], root=tmp_path, home=home, username=username)
        assert "Noto Sans" not in json.dumps(rows)
        return {row["setting"]: row["status"] for row in rows}["portable_preferences"]
    assert status() == "drift"
    assert not path.exists()
    path.write_text("[Settings]\ngtk-enable-animations=0\ngtk-font-name=Noto Sans 11\n"
                    "gtk-modules=synthetic-private-value\n", encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert status() == "current"
    assert status("other") == "unknown"
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    path.write_text("[Settings]\ngtk-enable-animations=1\ngtk-font-name=Noto Sans 11\n", encoding="utf-8")
    assert status() == "drift"


def test_extended_drift_file_families(tmp_path):
    root = tmp_path
    home = root / "home"
    home.mkdir()
    inventory = root / "inventory.py"
    desired = {"system": {"example.service": {"content": "[Service]\nExecStart=/bin/true\n"}}}
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\n"
                         f"systemd_units = {desired!r}\n"
                         "sysctl = {'net.ipv4.ip_forward': 1}\n"
                         "udev = {'90-example.rules': '# private fixture'}\n"
                         "docker = {'unverified': True}\n", encoding="utf-8")
    unit = root / "etc/systemd/system/example.service"
    unit.parent.mkdir(parents=True)
    sysctl = root / "etc/sysctl.d/99-local.conf"
    sysctl.parent.mkdir()
    rule = root / "etc/udev/rules.d/90-example.rules"
    rule.parent.mkdir(parents=True)
    unit.write_text("# Managed by pyinfra-toolkit\n[Service]\nExecStart=/bin/true\n")
    sysctl.write_text("net.ipv4.ip_forward = 1\n")
    rule.write_text("# private fixture\n")
    def statuses():
        rows = config_drift.audit([inventory], root=root, home=home, username="tester")
        assert "private fixture" not in json.dumps(rows)
        return {row["setting"]: row["status"] for row in rows}
    assert statuses()["systemd_units"] == statuses()["sysctl"] == statuses()["udev"] == "current"
    assert statuses()["docker"] == "unknown"
    sysctl.write_text("net.ipv4.ip_forward = 0\n")
    assert statuses()["sysctl"] == "drift"
    rule.unlink()
    assert statuses()["udev"] == "drift"


def test_extended_drift_user_resources(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\n"
                         "vscodium = {'settings': {'editor.fontSize': 14}, 'extensions': ['example.extension']}\n",
                         encoding="utf-8")
    target = home / ".config/VSCodium/User/settings.json"
    target.parent.mkdir(parents=True)
    target.write_text('{"editor.fontSize": 12}')
    def status():
        return {row["setting"]: row["status"] for row in
                config_drift.audit([inventory], root=tmp_path, home=home, username="tester")}["vscodium"]
    assert status() == "drift"
    target.write_text('{"editor.fontSize": 14}')
    assert status() == "unknown"  # Extension presence is not inferred from settings.


def test_scanner_drift_does_not_probe_devices(tmp_path, monkeypatch):
    replies = {DPKG_DRIFT_QUERY: "sane-utils\tamd64\tinstalled\nsimple-scan\tamd64\tinstalled\n"}
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    folder = tmp_path / "etc/sane.d"
    folder.mkdir(parents=True)
    wanted = {"enabled": True, "scanning": True, "scanner": {"hosts": ["scanner.example"], "connect_timeout": 10}}
    assert config_drift.peripherals_current(wanted, tmp_path, False, tmp_path) is False
    (folder / "dll.conf").write_text("net\n")
    (folder / "net.conf").write_text("scanner.example\nconnect_timeout = 10\n")
    assert config_drift.peripherals_current(wanted, tmp_path, False, tmp_path) is True
    (folder / "net.conf").write_text("scanner.example\nconnect_timeout = 5\n")
    assert config_drift.peripherals_current(wanted, tmp_path, False, tmp_path) is False


def test_hosts_and_sudoers_drift(tmp_path):
    folder = tmp_path / "etc"
    folder.mkdir()
    hosts = folder / "hosts"
    hosts.write_text("192.0.2.1 example other # keep\n")
    compare = config_drift.extra_current
    assert compare("hostnames", {"192.0.2.1": ["example"]}, tmp_path, tmp_path, False) is True
    assert compare("hostnames", {"192.0.2.1": []}, tmp_path, tmp_path, False) is False
    sudoers = folder / "sudoers.d/99-local"
    sudoers.parent.mkdir()
    rules = ["%wheel ALL=(ALL) ALL"]
    assert compare("sudoers_rules", rules, tmp_path, tmp_path, False) is False
    sudoers.write_text("# Managed by pyinfra - do not edit manually\n%wheel ALL=(ALL) ALL\n")
    assert compare("sudoers_rules", rules, tmp_path, tmp_path, False) is True


@pytest.mark.parametrize("listing,expected", [
    ("org.example.App\ttrusted\norg.example.App\ttrusted\n", "current"),
    ("org.example.App\tother\n", "drift"),
    ("", "drift"),
    ("org.example.App\ttrusted\norg.example.App\tother\n", "unknown"),
    ("org.example.App\t-\n", "unknown"),
    ("unexpected response with too many columns\n", "unknown"),
])
def test_flatpak_origin_drift(tmp_path, monkeypatch, listing, expected):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        f"username = 'tester'\nhomedir = {str(tmp_path)!r}\n"
        "flatpak_packages = ['org.example.App']\n"
        "flatpak_package_remotes = {'org.example.App': 'trusted', 'org.example.Unselected': 'other'}\n",
        encoding="utf-8",
    )
    replies = {
        ("flatpak", "list", "--user", "--columns=application"): "org.example.App\n",
        ("flatpak", "list", "--user", "--columns=application,origin"): listing,
    }
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    rows = config_drift.audit([inventory], root=tmp_path, home=tmp_path, username="tester")
    assert {row["setting"]: row["status"] for row in rows}["flatpak_package_remotes"] == expected
    assert "org.example.App" not in json.dumps(rows)
    assert "trusted" not in json.dumps(rows)


def test_flatpak_origin_requires_local_user_and_literal_selection(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        f"username = 'tester'\nhomedir = {str(tmp_path)!r}\n"
        "flatpak_packages = get_packages()\n"
        "flatpak_package_remotes = {'org.example.App': 'trusted'}\n",
        encoding="utf-8",
    )
    def unexpected(*_args):
        pytest.fail("Unresolved selection or another user must not be queried")
    monkeypatch.setattr(config_drift, "query", unexpected)
    for username in ("tester", "other"):
        rows = config_drift.audit([inventory], root=tmp_path, home=tmp_path, username=username)
        assert {row["setting"]: row["status"] for row in rows}["flatpak_package_remotes"] == "unknown"


def test_flatpak_origin_read_failure(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        f"username = 'tester'\nhomedir = {str(tmp_path)!r}\n"
        "flatpak_packages = ['org.example.App']\n"
        "flatpak_package_remotes = {'org.example.App': 'trusted'}\n",
        encoding="utf-8",
    )
    def read(*args):
        if args == ("flatpak", "list", "--user", "--columns=application,origin"):
            raise OSError("SYNTHETIC_PRIVATE_ERROR")
        assert args == ("flatpak", "list", "--user", "--columns=application")
        return "org.example.App\n"
    monkeypatch.setattr(config_drift, "query", read)
    rows = config_drift.audit([inventory], root=tmp_path, home=tmp_path, username="tester")
    assert {row["setting"]: row["status"] for row in rows}["flatpak_package_remotes"] == "unknown"
    assert "SYNTHETIC_PRIVATE_ERROR" not in json.dumps(rows)


def test_wireguard_drift_read_only_and_vault_opt_in(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("wireguard_config = {'wg0': {'interface': {'Address': ['192.0.2.1/32']}}}\n",
                         encoding="utf-8")
    path = tmp_path / "etc/wireguard/wg0.conf"
    path.parent.mkdir(parents=True)
    monkeypatch.setattr(wireguard_config, "metadata_current", lambda candidate: candidate == path)
    def unexpected(*_args):
        pytest.fail("WireGuard saved configuration must not run a command")
    monkeypatch.setattr(config_drift, "query", unexpected)
    def status(secrets=None):
        rows = config_drift.audit([inventory], root=tmp_path, secrets=secrets)
        assert "SYNTHETIC_PRIVATE_KEY" not in json.dumps(rows)
        return {row["setting"]: row["status"] for row in rows}["wireguard_config"]
    assert status() == "drift"
    path.write_text("[Interface]\nPrivateKey = SYNTHETIC_PRIVATE_KEY\nAddress = 192.0.2.1/32\n", encoding="utf-8")
    original = path.read_bytes(), path.stat().st_mtime_ns
    vault = {"wireguard": {"wg0": {"privatekey": "SYNTHETIC_PRIVATE_KEY", "peers": []}}}
    assert status() == "unknown"
    assert status(vault) == "current"
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original
    monkeypatch.setattr(wireguard_config, "metadata_current", lambda _path: False)
    assert status(vault) == "drift"
    inventory.write_text(inventory.read_text(encoding="utf-8") + "wireguard_enabled = False\n", encoding="utf-8")
    assert status(vault) == "not-managed"


@pytest.mark.parametrize(("address", "enabled", "active", "expected"), [
    ("192.168.42.25", "disabled", "inactive", True),
    ("192.168.42.25", "disabled", "active", True),
    ("198.51.100.10", "disabled", "inactive", False),
    ("198.51.100.10", "disabled", "active", True),
    ("192.168.42.25", "enabled", "active", False),
    ("198.51.100.10", "disabled", "activating", None),
])
def test_vpn_runtime_policy(address, enabled, active, expected):
    responses = {
        ("ip", "-j", "-4", "addr", "show", "scope", "global"):
            json.dumps([{"addr_info": [{"family": "inet", "local": address}]}]),
        ("systemctl", "show", "--property=LoadState,UnitFileState,ActiveState", "wg-quick@home.service"):
            f"LoadState=loaded\nUnitFileState={enabled}\nActiveState={active}\n",
    }
    assert wireguard_config.vpn_current("home", "192.168.42.0/24", lambda *args: responses[args]) is expected


def test_vpn_policy_disabled_and_invalid_interface(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("wireguard_interface = 'home'\nlocal_network_cidr = '192.168.42.0/24'\nvpn_enabled = False\n", encoding="utf-8")

    def unexpected(*_args):
        pytest.fail("No runtime query expected")

    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = config_drift.audit([inventory])
    assert {row["setting"]: row["status"] for row in rows}["wireguard_interface"] == "not-managed"
    assert wireguard_config.vpn_current("--bad/name", "192.168.42.0/24", unexpected) is None


def test_selectors_follow_enabled_dependent_checks(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("apparmor_enabled = False\napparmor_profiles = [{'names': ['example']}]\n"
                         "ufw = {'enabled': False}\nvpn_enabled = True\n", encoding="utf-8")
    def unexpected(*_args):
        pytest.fail("disabled or unselected feature queried")
    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path)}
    assert rows["apparmor_profiles"] == rows["apparmor_enabled"] == "not-managed"
    assert rows["ufw"] == rows["vpn_enabled"] == "not-managed"


def test_apparmor_deep_checks_service(monkeypatch):
    responses = {
        ("aa-status", "--json"): json.dumps({"profiles": {"example": "enforce"}}),
        ("systemctl", "show", "--property=LoadState,UnitFileState,ActiveState", "apparmor.service"):
            "LoadState=loaded\nUnitFileState=enabled\nActiveState=active\n",
    }
    monkeypatch.setattr(config_drift, "query", lambda *args: responses[args])
    assert config_drift.apparmor_current([{"names": ["example"]}], Path("/"), True) is True
    responses[("aa-status", "--json")] = json.dumps({"profiles": {"example": "complain"}})
    assert config_drift.apparmor_current([{"names": ["example"]}], Path("/"), True) is False


def test_selector_summary_reflects_dependent_result():
    for status in ("current", "drift", "unknown", "not-managed"):
        rows = [{"setting": "apparmor_enabled", "status": "unknown"},
                {"setting": "apparmor_profiles", "status": status}]
        assert config_drift.context_rows(rows, {"apparmor_enabled": True})[0]["status"] == status


def test_nested_duplicate_literal_is_unknown_without_query(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("backup = {'enabled': True, 'backend': 'restic', 'nested': [{'x': 1, 'x': 2}]}\n",
                         encoding="utf-8")
    monkeypatch.setattr(config_drift, "query", lambda *_: pytest.fail("Ambiguous settings queried"))
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path)}
    assert rows["backup"] == "unknown"


def test_caddy_disabled_does_not_disable_sablier(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(tmp_path)!r}\n"
                         "caddy_enabled = False\ndocker = {'forgejo': {}}\n"
                         "docker_sablier = {'enabled': True}\n", encoding="utf-8")
    monkeypatch.setattr(config_drift.docker_drift, "projects_current", lambda *_args, **_kwargs: None)

    def provider(desired, home, _repository, _query):
        assert desired == {"enabled": True}
        assert home == tmp_path
        return False

    monkeypatch.setattr(config_drift.docker_drift, "provider_current", provider)
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path, home=tmp_path, username="tester")}
    assert rows["caddy_enabled"] == "not-managed"
    assert rows["docker_sablier"] == "drift"


@pytest.mark.parametrize("home_expression", ["literal", "f-string", "concat"])
def test_account_references_allow_user_and_backup_checks(tmp_path, monkeypatch, home_expression):
    home = tmp_path / "tester"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    expressions = {
        "literal": repr(str(home)),
        "f-string": 'f' + repr(str(tmp_path) + '/{username}'),
        "concat": repr(str(tmp_path) + '/') + ' + username',
    }
    inventory.write_text(
        f"username = 'tester'\nhomedir = {expressions[home_expression]}\n"
        "supplementary_groups = ['audio']\n"
        "backup = {'enabled': True, 'sources': [homedir, f'{homedir}/documents']}\n"
        "raise RuntimeError('must never execute')\n", encoding="utf-8"
    )
    before = inventory.read_bytes(), inventory.stat().st_mtime_ns
    replies = {("id", "-Gn", "--", "tester"): "tester audio\n"}
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])

    def backup_check(desired, configured, root, selected_home, username, same_user, repository, secrets):
        assert desired["sources"] == [str(home), str(home / "documents")]
        assert configured["homedir"] == str(home)
        assert root == tmp_path and selected_home == home
        assert username == "tester" and same_user
        assert repository is None and secrets is None
        return True

    monkeypatch.setattr(config_drift, "backup_audit_current", backup_check)
    rows = {row["setting"]: row["status"] for row in config_drift.audit(
        [inventory], root=tmp_path, home=home, username="tester"
    )}
    assert rows["supplementary_groups"] == rows["backup"] == "current"
    assert (inventory.read_bytes(), inventory.stat().st_mtime_ns) == before


@pytest.mark.parametrize("source", [
    "username = 'tester'\nhomedir = get_home()\n",
    "username = 'tester'\nhomedir = '/home/tester'\nhomedir = '/other'\n",
    "homedir = '/home/' + username\nusername = 'tester'\n",
    "username = 'tester'\nhomedir = f'/home/{username!r}'\n",
    "username = 'tester'\nhomedir = f'/home/{username:>20}'\n",
    "username = 'tester'\nhomedir = '/home/tester'\ndel homedir\n",
    "username = 'tester'\nhomedir = ['not', 'a', 'string']\n",
])
def test_unresolved_identity_never_guesses_or_runs_queries(tmp_path, monkeypatch, source):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(source + "supplementary_groups = ['audio']\n"
                         "backup = {'sources': [homedir]}\n", encoding="utf-8")
    configured = config_drift.declarations([inventory])
    assert configured["homedir"] is config_drift.UNKNOWN
    assert configured["backup"] is config_drift.UNKNOWN
    def forbidden(*_args):
        pytest.fail("Unresolved identity must not query user configuration")
    monkeypatch.setattr(config_drift, "query", forbidden)
    rows = {row["setting"]: row["status"] for row in config_drift.audit(
        [inventory], root=tmp_path, home=tmp_path, username="tester"
    )}
    assert rows["supplementary_groups"] == rows["backup"] == "unknown"


def test_references_do_not_cross_inventory_files_or_hide_duplicates(tmp_path):
    first, second = tmp_path / "first.py", tmp_path / "second.py"
    first.write_text("username = 'tester'\nhomedir = '/home/tester'\n", encoding="utf-8")
    second.write_text("backup = {'sources': [homedir]}\n", encoding="utf-8")
    result = config_drift.declarations([first, second])
    assert result["homedir"] == "/home/tester"
    assert result["backup"] is config_drift.UNKNOWN
    first.write_text("username = 'tester'\nhomedir = '/home/tester'\n"
                     "backup = {'sources': [homedir]}\n", encoding="utf-8")
    second.write_text("homedir = '/another/home'\n", encoding="utf-8")
    result = config_drift.declarations([first, second])
    assert result["homedir"] is result["backup"] is config_drift.UNKNOWN


def test_resolved_dictionary_keys_remain_unambiguous(tmp_path):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("username = 'tester'\nhomedir = '/home/tester'\n"
                         "backup = {homedir: 1, '/home/tester': 2}\n", encoding="utf-8")
    assert config_drift.declarations([inventory])["backup"] is config_drift.UNKNOWN


def test_unknown_diagnostic_reasons_are_opt_in_and_private(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("username = 'tester'\nhomedir = '/different/home'\n"
                         "apt_packages = ['curl']\nflatpak_packages = ['org.example.App']\n"
                         "hostname = 'fixture'\ntimezone = 'Etc/UTC'\n"
                         "git_settings = computed()\neditor = 'nano'\n"
                         "visual_editor = 'nano'\nsudoers_rules = ['fixture']\n"
                         "power = {'enabled': True}\n", encoding="utf-8")
    secret = "synthetic-diagnostic-private-452"

    def query(*args):
        if args == ("hostnamectl", "--static"):
            raise PermissionError(secret)
        if args == ("timedatectl", "show", "-p", "Timezone", "--value"):
            raise FileNotFoundError(secret)
        if args == ("dpkg-query", "-W", "-f=${Package}\\t${Architecture}\\t${db:Status-Status}\\n"):
            return "curl\tamd64\tinstalled\npower-profiles-daemon\tamd64\tinstalled\n"
        raise AssertionError("Unexpected query")

    def denied(path, missing=False):
        assert missing
        if path == tmp_path / "etc/environment":
            raise ValueError(secret)
        if path == tmp_path / "etc/sudoers.d/99-local":
            raise OSError(secret)
        pytest.fail("Unexpected file read")

    monkeypatch.setattr(config_drift, "query", query)
    monkeypatch.setattr(config_drift, "regular_text", denied)
    options = {"root": tmp_path, "home": tmp_path, "username": "tester"}
    rows = config_drift.audit([inventory], **options, reasons=True)
    by_setting = {row["setting"]: row for row in rows}
    expected = {
        "hostname": "permission-denied",
        "timezone": "file-or-command-unavailable",
        "flatpak_packages": "account-mismatch-or-unresolved",
        "git_settings": "unresolved-declaration",
        "editor": "invalid-or-unsupported-data",
        "visual_editor": "invalid-or-unsupported-data",
        "sudoers_rules": "read-failed",
        "power": "incomplete-evidence",
    }
    assert {row["setting"]: row["reason"] for row in rows if row["status"] == "unknown"} == expected
    assert by_setting["apt_packages"]["status"] == "current"
    assert secret not in json.dumps(rows)
    assert [{key: value for key, value in row.items() if key != "reason"} for row in rows] == config_drift.audit([inventory], **options)


@pytest.mark.parametrize(("name", "source", "expected"), [
    ("EDITOR", "OTHER=one\nOTHER=two\nEDITOR=nano\nVISUAL=vim\n", True),
    ("VISUAL", "OTHER=one\nOTHER=two\nEDITOR=vim\nVISUAL='nano'\n", True),
    ("EDITOR", "unrelated malformed line\nEDITOR=\"nano\"\n", True),
    ("EDITOR", "EDITOR=/usr/bin/vim\n", False),
    ("VISUAL", "EDITOR=nano\n", False),
])
def test_editor_checks_only_selected_literal_assignment(tmp_path, name, source, expected):
    path = tmp_path / "environment"
    path.write_text(source, encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert config_drift.editor_current("nano", path, name) is expected
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("source", [
    "EDITOR=nano\nEDITOR=vim\n",
    "EDITOR=nano\nEDITOR=nano\n",
    "EDITOR=$(command)\n",
    "export EDITOR=nano\n",
    "EDITOR invalid\n",
])
def test_editor_refuses_ambiguous_or_unsupported_selected_values(tmp_path, source):
    path = tmp_path / "environment"
    path.write_text(source, encoding="utf-8")
    with pytest.raises(ValueError):
        config_drift.editor_current("nano", path, "EDITOR")


DPKG_DRIFT_QUERY = ("dpkg-query", "-W", "-f=${Package}\\t${Architecture}\\t${db:Status-Status}\\n")


@pytest.mark.parametrize(("manager", "listing", "state", "expected"), [
    ("power-profiles-daemon", "power-profiles-daemon\tamd64\tinstalled\ntlp\tall\tconfig-files\n",
     "LoadState=loaded\nUnitFileState=enabled\nActiveState=active\n", True),
    ("tlp", "tlp\tall\tinstalled\n",
     "LoadState=loaded\nUnitFileState=enabled\nActiveState=active\n", True),
    ("tlp", "tlp\tall\tconfig-files\n", None, False),
    ("tlp", "tlp\tall\tinstalled\npower-profiles-daemon\tamd64\tinstalled\n", None, False),
    ("tlp", "tlp\tall\tinstalled\n",
     "LoadState=loaded\nUnitFileState=disabled\nActiveState=inactive\n", False),
    ("tlp", "tlp\tall\tinstalled\n",
     "LoadState=not-found\n", None),
])
def test_power_verifies_packages_and_service(monkeypatch, manager, listing, state, expected):
    replies = {DPKG_DRIFT_QUERY: listing}
    if state is not None:
        replies[("systemctl", "show", "--property=LoadState,UnitFileState,ActiveState",
                 "--", manager + ".service")] = state
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    assert config_drift.power_current({"enabled": True, "manager": manager}, Path("/")) is expected


def test_tlp_policy_is_checked_without_changing_files(tmp_path, monkeypatch):
    replies = {DPKG_DRIFT_QUERY: "tlp\tall\tinstalled\n"}
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    desired = {"enabled": True, "manager": "tlp", "tlp_settings": {"CPU_BOOST_ON_BAT": 0}}

    def service(scope, name, entry, root):
        assert scope == "system" and name == "tlp.service"
        assert entry == {"enabled": True, "running": True} and root == tmp_path
        return True

    monkeypatch.setattr(config_drift, "unit_lifecycle_current", service)
    path = tmp_path / "etc/tlp.d/90-pyinfra-toolkit.conf"
    assert config_drift.power_current(desired, tmp_path) is False
    path.parent.mkdir(parents=True)
    path.write_text("CPU_BOOST_ON_BAT=1\n", encoding="utf-8")
    assert config_drift.power_current(desired, tmp_path) is False
    path.write_text("CPU_BOOST_ON_BAT=0\n", encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert config_drift.power_current(desired, tmp_path) is True
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("automatic", [False, True])
def test_maintenance_verifies_packages_and_opt_in_policy(tmp_path, monkeypatch, automatic):
    packages = ["needrestart", "debian-goodies", "apt-file"]
    if automatic:
        packages.append("unattended-upgrades")
    replies = {DPKG_DRIFT_QUERY: "".join(f"{name}\tall\tinstalled\n" for name in packages[1:])}
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    desired = {"enabled": True, "unattended_upgrades": automatic}
    assert config_drift.maintenance_current(desired, tmp_path) is False
    replies[DPKG_DRIFT_QUERY] += "needrestart\tall\tinstalled\n"
    path = tmp_path / "etc/apt/apt.conf.d/99-pyinfra-unattended-upgrades"
    if automatic:
        assert config_drift.maintenance_current(desired, tmp_path) is False
        path.parent.mkdir(parents=True)
        path.write_text('Unattended-Upgrade::Automatic-Reboot "true";\n', encoding="utf-8")
        assert config_drift.maintenance_current(desired, tmp_path) is False
        path.write_text(apt_periodic.render(desired), encoding="utf-8")
        before = path.read_bytes(), path.stat().st_mtime_ns
        assert config_drift.maintenance_current(desired, tmp_path) is True
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    else:
        assert config_drift.maintenance_current(desired, tmp_path) is True
        assert not path.exists()


def test_disabled_power_and_maintenance_do_not_query_system(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("power = {'enabled': False}\nmaintenance = {'enabled': False}\n", encoding="utf-8")

    def unexpected(*_args):
        raise AssertionError("Disabled policies must not query packages or services")

    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path)}
    assert rows["power"] == rows["maintenance"] == "not-managed"


@pytest.mark.parametrize(("field", "desired"), [
    ("power", {"enabled": True, "manager": "unknown"}),
    ("power", {"enabled": True, "tlp_settings": {"CPU_BOOST_ON_BAT": 0}}),
    ("maintenance", {"enabled": True, "unattended_upgrades": "false"}),
    ("maintenance", {"enabled": True, "unattended_upgrade_interval": -1}),
])
def test_invalid_system_policy_refuses_queries(tmp_path, monkeypatch, field, desired):
    def unexpected(*_args):
        raise AssertionError("Invalid policy must not query packages or services")

    monkeypatch.setattr(config_drift, "query", unexpected)
    with pytest.raises(ValueError):
        config_drift.extra_current(field, desired, tmp_path, tmp_path, False)


@pytest.mark.parametrize(("printing", "scanning", "packages", "state", "expected"), [
    (False, True, ["sane-utils", "simple-scan"], None, True),
    (False, True, ["sane-utils"], None, False),
    (True, False, ["cups", "cups-client", "system-config-printer"],
     "LoadState=loaded\nUnitFileState=enabled\nActiveState=active\n", True),
    (True, False, ["cups", "cups-client", "system-config-printer"],
     "LoadState=loaded\nUnitFileState=disabled\nActiveState=inactive\n", False),
    (True, False, ["cups", "cups-client", "system-config-printer"],
     "LoadState=not-found\n", None),
    (True, True, ["cups", "cups-client", "system-config-printer", "sane-utils", "simple-scan"],
     "LoadState=loaded\nUnitFileState=enabled\nActiveState=active\n", True),
    (True, True, ["cups", "cups-client", "system-config-printer", "sane-utils"], None, False),
])
def test_peripheral_packages_and_cups_service(tmp_path, monkeypatch, printing, scanning, packages, state, expected):
    replies = {DPKG_DRIFT_QUERY: "".join(f"{name}\tall\tinstalled\n" for name in packages)}
    if state is not None:
        replies[("systemctl", "show", "--property=LoadState,UnitFileState,ActiveState",
                 "--", "cups.service")] = state
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    desired = {"enabled": True, "printing": printing, "scanning": scanning}
    assert config_drift.peripherals_current(desired, tmp_path, True, Path("/")) is expected


def test_airscan_requires_selected_package_and_backend(tmp_path, monkeypatch):
    replies = {DPKG_DRIFT_QUERY: "sane-utils\tamd64\tinstalled\nsimple-scan\tamd64\tinstalled\n"}
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    desired = {"enabled": True, "scanning": True, "scanner": {"backends": ["airscan"]}}
    assert config_drift.peripherals_current(desired, tmp_path, True, tmp_path) is False
    replies[DPKG_DRIFT_QUERY] += "sane-airscan\tall\tinstalled\n"
    path = tmp_path / "etc/sane.d/dll.conf"
    path.parent.mkdir(parents=True)
    path.write_text("# airscan\n", encoding="utf-8")
    assert config_drift.peripherals_current(desired, tmp_path, True, tmp_path) is False
    path.write_text("airscan\n", encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert config_drift.peripherals_current(desired, tmp_path, True, tmp_path) is True
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_peripheral_queues_and_user_options_are_read_only(tmp_path, monkeypatch):
    replies = {DPKG_DRIFT_QUERY: "cups\tall\tinstalled\ncups-client\tall\tinstalled\nsystem-config-printer\tall\tinstalled\n",
               ("systemctl", "show", "--property=LoadState,UnitFileState,ActiveState", "--", "cups.service"):
                   "LoadState=loaded\nUnitFileState=enabled\nActiveState=active\n"}
    monkeypatch.setattr(config_drift, "query", lambda *args: replies[args])
    cups = {("lpstat", "-h", "localhost", "-v"): "device for printer: ipp://printer.example/ipp/print\n"}
    monkeypatch.setattr(cups_preferences, "read_command", lambda *args: cups[args])
    path = tmp_path / ".cups/lpoptions"
    path.parent.mkdir()
    path.write_text("Default printer sides=two-sided-long-edge\n", encoding="utf-8")
    desired = {"enabled": True, "printing": True, "cups": {
        "queues": {"printer": "ipp://printer.example/ipp/print"},
        "default": "printer", "options": {"printer": {"sides": "two-sided-long-edge"}},
    }}
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert config_drift.peripherals_current(desired, tmp_path, True, Path("/")) is True
    assert config_drift.peripherals_current(desired, tmp_path, False, Path("/")) is None
    assert config_drift.peripherals_current(desired, tmp_path, True, tmp_path) is None
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    for actual in ("", "device for printer: ipp://other.example/ipp/print\n"):
        cups[("lpstat", "-h", "localhost", "-v")] = actual
        assert config_drift.peripherals_current(desired, tmp_path, True, Path("/")) is False
    cups[("lpstat", "-h", "localhost", "-v")] = "device for printer: ipp://printer.example/ipp/print\n"
    path.write_text("Default printer sides=one-sided\n", encoding="utf-8")
    assert config_drift.peripherals_current(desired, tmp_path, True, Path("/")) is False


@pytest.mark.parametrize(("desired", "expected"), [
    ({"enabled": False, "printing": True}, "not-managed"),
    ({"enabled": True}, "not-managed"),
    ({"enabled": True, "printing": "yes"}, "unknown"),
    ({"enabled": True, "scanning": True, "scanner": {"backends": ["invalid"]}}, "unknown"),
    ({"enabled": True, "printing": True, "cups": {"invalid": True}}, "unknown"),
])
def test_unmanaged_and_invalid_peripherals_do_not_probe(tmp_path, monkeypatch, desired, expected):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"peripherals = {desired!r}\n", encoding="utf-8")

    def unexpected(*_args):
        raise AssertionError("Unexpected package, service or device query")

    monkeypatch.setattr(config_drift, "query", unexpected)
    monkeypatch.setattr(cups_preferences, "read_command", unexpected)
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path)}
    assert rows["peripherals"] == expected


@pytest.mark.parametrize(("field", "desired"), [
    ("backup", {"enabled": False}), ("hardware", {"enabled": False}),
    ("storage", {"enabled": False}), ("desktop", {"enabled": False}),
    ("limusic", {"enabled": False}), ("cosmic", {"enabled": False}),
    ("samba", {"enabled": False}), ("usbguard", {"enabled": False}),
    ("syncthing", {"enabled": False}),
    ("mpd", {"server": {"enabled": False}, "client": {"enabled": False}}),
])
def test_disabled_feature_is_not_managed_without_inspection(tmp_path, monkeypatch, field, desired):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"{field} = {desired!r}\n", encoding="utf-8")

    def unexpected(*_args, **_kwargs):
        pytest.fail("Disabled feature must not inspect target")

    monkeypatch.setattr(config_drift, "query", unexpected)
    monkeypatch.setattr(config_drift, "compare", unexpected)
    monkeypatch.setattr(config_drift.application_drift, "cosmic_current", unexpected)
    monkeypatch.setattr(config_drift, "mpd_audit_current", unexpected)
    rows = {row["setting"]: row for row in config_drift.audit([inventory], root=tmp_path, reasons=True)}
    assert rows[field] == {"setting": field, "status": "not-managed"}


@pytest.mark.parametrize(("command", "code", "stderr", "expected"), [
    (["aa-status", "--json"], 4, "private fixture", "permission-denied"),
    (["aa-status", "--json"], 1, "private fixture", "query-failed"),
    (["ufw", "status", "verbose"], 1, "ERROR: You need to be root to run this script", "permission-denied"),
    (["ufw", "status", "verbose"], 1, "private fixture", "query-failed"),
    (["other"], 4, "private fixture", "query-failed"),
])
def test_privileged_query_failure_reasons(command, code, stderr, expected):
    error = subprocess.CalledProcessError(code, command, stderr=stderr)
    assert config_drift.unknown_error_reason(error) == expected


def test_cosmic_audit_checks_selected_values_without_display_layouts(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    applets = {"left": [], "center": [], "right": []}
    desired = {
        "enabled": True,
        "appearance": {"enabled": True, "mode": "dark"},
        "window_management": {"enabled": True, "autotile": False},
        "input": {"enabled": True, "touchpad": "(tap: true)"},
        "shortcuts": {"enabled": True, "ron": "{}"},
        "workspaces": {"enabled": True, "ron": "(mode: Global)"},
        "panel": {"enabled": True, "applets": applets},
        "dock": {"enabled": True, "applets": applets},
    }
    inventory.write_text(
        f"username = 'tester'\nhomedir = {str(home)!r}\ncosmic = {desired!r}\n",
        encoding="utf-8",
    )
    files = {
        "com.system76.CosmicTheme.Mode/v1/is_dark": "true\n",
        "com.system76.CosmicComp/v1/autotile": "false\n",
        "com.system76.CosmicComp/v1/input_touchpad": "(tap: true)\n",
        "com.system76.CosmicSettings.Shortcuts/v1/custom": "{}\n",
        "com.system76.CosmicComp/v1/workspaces": "(mode: Global)\n",
    }
    for component, position, extend in (("Panel", "Top", "true"), ("Dock", "Bottom", "false")):
        prefix = f"com.system76.CosmicPanel.{component}/v1"
        for key, value in {
            "anchor": position, "autohide": "Never", "expand_to_edges": extend,
            "size": "M", "anchor_gap": "false",
            "plugins_wings": "Some((\n    [],\n    [],\n))",
            "plugins_center": "Some(\n    []\n)",
        }.items():
            files[f"{prefix}/{key}"] = value + "\n"
    for relative, content in files.items():
        target = home / ".config/cosmic" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def unexpected(*_args):
        pytest.fail("Saved COSMIC preferences require no live queries")

    monkeypatch.setattr(config_drift, "query", unexpected)

    def status():
        rows = config_drift.audit([inventory], root=tmp_path, home=home, username="tester")
        return next(row["status"] for row in rows if row["setting"] == "cosmic")

    assert status() == "current"
    path = home / ".config/cosmic/com.system76.CosmicComp/v1/autotile"
    path.write_text("true\n", encoding="utf-8")
    assert status() == "drift"
    assert path.read_text(encoding="utf-8") == "true\n"
    path.unlink()
    assert status() == "drift"
    assert not path.exists()


def test_cosmic_audit_additive_custom_files_and_conflicting_targets(tmp_path):
    home = tmp_path / "home"
    repository = tmp_path / "repo"
    source = repository / "files/cosmic"
    target = home / ".config/cosmic/com.system76.CosmicTheme.Mode/v1"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    (source / "is_dark").write_text("true\n", encoding="utf-8")
    (target / "is_dark").write_text("true\n", encoding="utf-8")
    (target / "unmanaged").write_text("keep", encoding="utf-8")
    desired = {
        "enabled": True,
        "appearance": {"enabled": True, "mode": "dark"},
        "config_files": {"theme": {"src": "files/cosmic", "dest": str(target.relative_to(home))}},
    }
    current = config_drift.application_drift.cosmic_current
    assert current(desired, home, repository) is True
    diagnostics = []
    assert current(desired, home, diagnostics=diagnostics) is None
    assert diagnostics == ["source-files-unavailable"]
    (source / "extra").write_text("extra", encoding="utf-8")
    assert current(desired, home, repository) is False
    (target / "extra").write_text("extra", encoding="utf-8")
    assert current(desired, home, repository) is True
    (target / "is_dark").write_text("false\n", encoding="utf-8")
    assert current(desired, home, repository) is False
    (source / "is_dark").write_text("false\n", encoding="utf-8")
    diagnostics = []
    assert current(desired, home, repository, diagnostics) is None
    assert diagnostics == ["conflicting-source-files"]
    assert (target / "unmanaged").read_text(encoding="utf-8") == "keep"


def test_privileged_field_selection_never_invokes_desktop_services(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("sudoers_rules = ['fixture-rule']\nmpd = {'server': {'enabled': True, 'mode': 'user'}}\n"
                         "tmux = True\n", encoding="utf-8")
    def compare(field, desired, *_args):
        assert field == "sudoers_rules" and desired == ["fixture-rule"]
        return True
    def unexpected(*_args, **_kwargs):
        pytest.fail("Desktop or unrelated service must not be queried as root")
    monkeypatch.setattr(config_drift, "compare", compare)
    monkeypatch.setattr(config_drift, "mpd_audit_current", unexpected)
    monkeypatch.setattr(config_drift.application_drift, "shell_current", unexpected)
    rows = config_drift.audit([inventory], root=tmp_path, home=tmp_path, username="tester",
                              privileged_fields=["sudoers_rules", "mpd"], reasons=True)
    assert rows == [{"setting": "sudoers_rules", "status": "current"},
                    {"setting": "mpd", "status": "unknown", "reason": "permission-denied"}]
    with pytest.raises(ValueError):
        config_drift.audit([inventory], privileged_fields=["tmux"])


def test_cosmic_nested_file_alias_compares_actual_files(tmp_path):
    source = tmp_path / "repo/files/panel"
    source.mkdir(parents=True)
    (source / "config").write_text("desired\n", encoding="utf-8")
    home = tmp_path / "home"
    target = home / ".config/panel"
    target.mkdir(parents=True)
    mapping = {"panel": {"src": "files/panel", "dest": ".config/panel"}}
    desired = {"enabled": True, "cosmic_config_files": mapping}
    current = config_drift.application_drift.cosmic_current
    assert current(desired, home, tmp_path / "repo") is False
    (target / "config").write_text("desired\n", encoding="utf-8")
    before = (target / "config").stat().st_mtime_ns
    assert current(desired, home, tmp_path / "repo") is True
    assert current({**desired, "config_files": mapping}, home, tmp_path / "repo") is True
    assert (target / "config").stat().st_mtime_ns == before
    with pytest.raises(ValueError, match="Conflicting"):
        current({**desired, "config_files": {}}, home, tmp_path / "repo")
    (target / "config").write_text("different\n", encoding="utf-8")
    assert current(desired, home, tmp_path / "repo") is False
