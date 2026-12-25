"""Exercise local audit discovery without inspecting the real workstation."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest


def load_audit():
    spec = importlib.util.spec_from_file_location('config_audit', Path(__file__).resolve().parents[1] / 'scripts/audit-config.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_audit_never_executes_inventory_or_reads_profile_values(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / 'inventory.py'
    inventory.write_text("raise RuntimeError('must never execute')\nflatpak_packages = []\nsecret = 'synthetic-private-value'\n", encoding='utf-8')
    root = tmp_path / 'root'
    home = tmp_path / 'home'
    profile = home / '.config/mimeapps.list'
    profile.parent.mkdir(parents=True)
    profile.write_text('synthetic-private-value', encoding='utf-8')
    keys = module.inventory_keys([inventory])
    rows = {row['area']: row for row in module.audit(keys, root, home)}
    assert rows['Flatpak']['declared'] is True
    assert rows['Desktop defaults']['coverage'] == 'partial'
    assert rows['Desktop defaults']['markers'] == 'present'
    assert rows['Mounts']['markers'] == 'absent'
    monkeypatch.setattr(module, 'audit', lambda *_args: list(rows.values()))
    monkeypatch.setattr(module, "audit_secrets", lambda *_args: pytest.fail("Coverage must not unlock the vault"))
    before = inventory.read_bytes(), profile.read_bytes()
    assert module.main(['--inventory', str(inventory), '--json']) == 0
    output = capsys.readouterr().out
    assert 'synthetic-private-value' not in output
    assert json.loads(output) == list(rows.values())
    assert (inventory.read_bytes(), profile.read_bytes()) == before


def test_unreadable_marker_and_invalid_inventory(tmp_path, monkeypatch):
    module = load_audit()
    def denied(_path, **_kwargs):
        raise PermissionError('synthetic-private-value')
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'stat', denied)
        result = module.marker_state('/etc/fstab', tmp_path, tmp_path)
    assert result == 'unknown'


def test_inventory_symlink_refused(tmp_path):
    module = load_audit()
    source = tmp_path / 'source.py'
    source.write_text('apt_packages = []\n', encoding='utf-8')
    link = tmp_path / 'link.py'
    link.symlink_to(source)
    with pytest.raises(ValueError):
        module.inventory_keys([link])


def test_audit_reports_only_explicit_preference_families(tmp_path):
    module = load_audit()
    inventory = tmp_path / 'inventory.py'
    inventory.write_text("portable_preferences = {'gtk3': {'private': 'synthetic-private-value'}}\n"
                         "portable_preferences['gpg_agent'] = {'default-cache-ttl': 5}\n"
                         "systemd_settings = {'journald': {'Storage': 'persistent'}}\n"
                         "peripherals = {'scanning': False}\n"
                         "backup = {'enabled': False}\n"
                         "mullvad_resources = {}\n", encoding='utf-8')
    keys = module.inventory_keys([inventory])
    rows = {row['area']: row['declared'] for row in module.audit(keys, tmp_path, tmp_path)}
    assert rows['GTK appearance'] and rows['GnuPG'] and rows['Journal']
    assert rows['Scanning'] and rows['Backup'] and rows['Mullvad Browser']
    for area in ('Bluetooth', 'Bootloader', 'Audio', 'KDE Connect', 'Rclone', 'Login manager',
                 'Time synchronization', 'Power', 'Security updates and PAM', 'Printing'):
        assert rows[area] is False
    assert 'synthetic-private-value' not in repr(keys)


def test_empty_and_computed_families_are_not_claimed(tmp_path):
    module = load_audit()
    inventory = tmp_path / 'inventory.py'
    inventory.write_text("portable_preferences = {}\nsystemd_settings = get_settings()\n", encoding='utf-8')
    rows = {row['area']: row['declared'] for row in module.audit(module.inventory_keys([inventory]), tmp_path, tmp_path)}
    assert rows['GTK appearance'] is False
    assert rows['Journal'] is None and rows['Time synchronization'] is None
    inventory.write_text("portable_preferences = {**unknown, 'gtk4': {}}\n", encoding='utf-8')
    rows = {row['area']: row['declared'] for row in module.audit(module.inventory_keys([inventory]), tmp_path, tmp_path)}
    assert rows['GTK appearance'] is True
    assert rows['Bluetooth'] is None


def test_systemd_boot_coverage_marker(tmp_path):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("systemd_boot = {'loader': {'timeout': 5}}\n")
    loader = tmp_path / "efi/loader/loader.conf"
    loader.parent.mkdir(parents=True)
    loader.write_text("timeout 5\n")
    rows = {row["area"]: row for row in module.audit(module.inventory_keys([inventory]), tmp_path, tmp_path)}
    assert rows["Bootloader"]["declared"] is True
    assert rows["Bootloader"]["markers"] == "present"


def test_live_backup_verification_requires_explicit_mode_and_vault(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("backup = {'enabled': True}\n")
    vault = tmp_path / "secrets.gpg"
    def unlock(path, paths):
        assert path == vault and paths == [inventory]
        return {"backup_secrets": {"restic_password": "synthetic-live-check-fixture"}}
    def verify(configured, secrets, mode, allow_remote, timeout):
        assert configured["backup"]["enabled"] is True
        assert mode == "integrity" and allow_remote and timeout == 90
        assert secrets["backup_secrets"]["restic_password"] == "synthetic-live-check-fixture"
        return {"setting": "backup-integrity", "status": "verification-failed"}
    monkeypatch.setattr(module, "audit_secrets", unlock)
    monkeypatch.setattr(module.backup_verify, "verify", verify)
    args = ["--inventory", str(inventory), "--verify-backup", "integrity", "--json"]
    with pytest.raises(SystemExit) as error:
        module.main(args)
    assert error.value.code == 2
    capsys.readouterr()
    assert module.main([*args, "--vault", str(vault), "--allow-remote", "--verify-timeout", "90"]) == 2
    output = capsys.readouterr().out
    assert json.loads(output) == [{"setting": "backup-integrity", "status": "verification-failed"}]
    assert "synthetic-live-check-fixture" not in output


def test_vault_selection_does_not_require_pyinfra(tmp_path, monkeypatch):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    vault = tmp_path / "vault.gpg"
    vault.write_bytes(b"fixture-encrypted")
    monkeypatch.setitem(sys.modules, "common", None)
    monkeypatch.setitem(sys.modules, "pyinfra", None)

    def decrypt(command, **kwargs):
        assert command == ["gpg", "--batch", "--no-tty", "--pinentry-mode", "loopback",
                           "--output", "-", "--decrypt", str(vault)]
        assert kwargs["check"] and kwargs["capture_output"]
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["timeout"] == 30
        return subprocess.CompletedProcess(command, 0, json.dumps({
            "shared": {"backup_secrets": {"restic_password": "fixture", "protondrive": {"username": "not-selected"}}, "unrelated": "not-selected"},
            "hosts": {"fixture": {"backup_secrets": {"restic_password": "selected"}}},
        }).encode())

    monkeypatch.setattr(module.subprocess, "run", decrypt)
    assert module.audit_secrets(vault, [inventory]) == {"backup_secrets": {"restic_password": "selected"}}
    assert vault.read_bytes() == b"fixture-encrypted"


def test_vault_honors_configured_noninteractive_gpg(tmp_path, monkeypatch):
    """Use a disposable keyring to reproduce password-free deployment decryption."""
    if not shutil.which("gpg") or not shutil.which("gpgconf"):
        pytest.skip("GnuPG tools unavailable for isolated integration test")
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    vault = tmp_path / "vault.gpg"
    document = {"backup_secrets": {"restic_password": "synthetic-audit-credential-824"}}
    # Keep agent socket paths short and never contact the real account's agent.
    with tempfile.TemporaryDirectory(prefix="audit-gpg-") as directory:
        home = Path(directory)
        monkeypatch.setenv("GNUPGHOME", directory)
        monkeypatch.delenv("GPG_AGENT_INFO", raising=False)
        password = home / "passphrase"
        password.write_text("synthetic-vault-passphrase-824\n", encoding="utf-8")
        password.chmod(0o600)
        config = home / "gpg.conf"
        stop_agent = ["gpgconf", "--homedir", directory, "--kill", "gpg-agent"]
        try:
            subprocess.run(
                ["gpg", "--no-options", "--batch", "--no-tty", "--pinentry-mode", "loopback",
                 "--passphrase-file", str(password), "--symmetric", "--output", str(vault)],
                input=json.dumps(document).encode(), check=True, capture_output=True, timeout=30,
            )
            original = vault.read_bytes()
            subprocess.run(stop_agent, check=True, capture_output=True, timeout=15)
            config.write_text(f"batch\nno-tty\npinentry-mode loopback\npassphrase-file {password}\n",
                              encoding="utf-8")
            assert module.audit_secrets(vault, [inventory]) == document
            subprocess.run(stop_agent, check=True, capture_output=True, timeout=15)
            config.unlink()
            with pytest.raises(subprocess.CalledProcessError):
                module.audit_secrets(vault, [inventory])
            assert vault.read_bytes() == original
        finally:
            subprocess.run(stop_agent, check=True, capture_output=True, timeout=15)


def test_default_audit_includes_server_group_file(tmp_path, monkeypatch, capsys):
    module = load_audit()
    group_data = tmp_path / "group_data"
    group_data.mkdir()
    (group_data / "@local.py").write_text("timezone = 'Etc/UTC'\n", encoding="utf-8")
    (group_data / "server.py").write_text("server = {'enabled': False}\n", encoding="utf-8")
    captured = {}
    monkeypatch.setattr(module, "repository_root", lambda: tmp_path)
    monkeypatch.setattr(module, "audit", lambda keys, *_args: captured.update(keys) or [])
    assert module.main(["--json"]) == 0
    capsys.readouterr()
    assert "timezone" in captured
    assert "server" in captured
