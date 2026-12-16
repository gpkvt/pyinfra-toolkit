"""Exercise local audit discovery without inspecting the real workstation."""

import importlib.util
import json
import os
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


def test_vault_opt_in_is_private_and_not_used_by_default(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("hostname = 'fixture-host'\n")
    vault = tmp_path / "secrets.json.gpg"
    vault.write_bytes(b"fixture-encrypted")
    calls = []

    def unlock(path, paths):
        assert path == vault and paths == [inventory]
        calls.append("unlock")
        return {"rclone_crypt_secrets": {"config_password": "fixture-private-master"}}

    def audit(paths, secrets=None, repository=None, deep=False):
        calls.append(('deep', deep))
        assert repository is not None
        assert paths == [inventory]
        if secrets is not None:
            assert secrets["rclone_crypt_secrets"]["config_password"] == "fixture-private-master"
        return [{"setting": "rclone_crypt", "status": "current" if secrets else "unknown"}]

    monkeypatch.setattr(module, "audit_secrets", unlock)
    monkeypatch.setattr(module, "audit_drift", audit)
    args = ["--inventory", str(inventory), "--drift", "--json"]
    assert module.main(args) == 0
    assert calls == [('deep', False)]
    assert json.loads(capsys.readouterr().out)[0]["status"] == "unknown"
    assert module.main([*args, "--vault", str(vault)]) == 0
    result = capsys.readouterr().out
    assert json.loads(result)[0]["status"] == "current"
    assert "fixture-private-master" not in result
    assert calls == [('deep', False), "unlock", ('deep', False)]
    assert module.main([*args, "--deep"]) == 0
    assert calls[-1] == ('deep', True)
    assert vault.read_bytes() == b"fixture-encrypted"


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


def test_explain_is_opt_in_for_drift(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")

    def audit(paths, **kwargs):
        assert paths == [inventory]
        assert kwargs["reasons"] is True
        return [{"setting": "hostname", "status": "unknown", "reason": "permission-denied"}]

    monkeypatch.setattr(module, "audit_drift", audit)
    args = ["--inventory", str(inventory), "--drift", "--explain"]
    assert module.main(args) == 0
    assert "hostname: unknown (permission-denied)" in capsys.readouterr().out
    assert module.main([*args, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["reason"] == "permission-denied"
    with pytest.raises(SystemExit) as error:
        module.main(["--inventory", str(inventory), "--explain"])
    assert error.value.code == 2


def test_privileged_audit_keeps_originating_identity_and_selected_fields(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("sudoers_rules = ['synthetic-policy']\n", encoding="utf-8")
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_UID", "1234")

    def account(uid):
        assert uid == 1234
        return type("Account", (), {"pw_name": "tester", "pw_dir": str(tmp_path)})()

    def audit(paths, **kwargs):
        assert paths == [inventory]
        assert kwargs["username"] == "tester" and kwargs["home"] == tmp_path
        assert kwargs["privileged_fields"] == ["sudoers_rules"]
        assert kwargs["secrets"] is None and kwargs["reasons"] is True
        return [{"setting": "sudoers_rules", "status": "current"}]

    monkeypatch.setattr(module.pwd, "getpwuid", account)
    monkeypatch.setattr(module, "audit_drift", audit)
    assert module.main(["--inventory", str(inventory), "--drift", "--json", "--explain",
                        "--privileged-field", "sudoers_rules"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"setting": "sudoers_rules", "status": "current"}]


@pytest.mark.parametrize("failure", [False, True])
def test_privileged_retry_preserves_other_results_and_transfers_only_selected_credentials(tmp_path, monkeypatch, failure):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("mullvad_browser_dir = '/usr/lib/mullvad-browser/distribution'\n", encoding="utf-8")
    initial = [
        {"setting": "wireguard_config", "status": "unknown", "reason": "permission-denied"},
        {"setting": "mullvad_browser_prefs", "status": "unknown", "reason": "permission-denied"},
        {"setting": "mullvad_browser_dir", "status": "unknown", "reason": "incomplete-evidence"},
        {"setting": "tmux", "status": "unknown", "reason": "permission-denied"},
        {"setting": "hostname", "status": "current"},
    ]
    secrets = {"wireguard": {"fixture": "synthetic-wg-secret"}, "docker": {"private": "do-not-transfer"}}

    def run(command, payload, timeout):
        assert command[:10] == ["/usr/bin/sudo", "-n", "--", "/usr/bin/timeout", "--kill-after=5s", "60",
                               "/usr/bin/python3", "-E", "-s", "-B"]
        assert command[-4:] == ["--privileged-field", "mullvad_browser_prefs", "--privileged-field", "wireguard_config"]
        assert "synthetic-wg-secret" not in repr(command) and "do-not-transfer" not in repr(payload)
        assert payload == {"wireguard": secrets["wireguard"]} and timeout == 60
        if failure:
            raise subprocess.CalledProcessError(1, command, stderr="synthetic-wg-secret")
        return subprocess.CompletedProcess(command, 0, json.dumps([
            {"setting": "wireguard_config", "status": "current"},
            {"setting": "mullvad_browser_prefs", "status": "current"},
        ]))

    monkeypatch.setattr(module, "run_privileged", run)
    result = module.privileged_retry([inventory], initial, secrets, False, 60)
    statuses = {row["setting"]: row["status"] for row in result}
    assert statuses["wireguard_config"] == ("unknown" if failure else "current")
    assert statuses["mullvad_browser_dir"] == ("unknown" if failure else "current")
    assert statuses["tmux"] == "unknown" and statuses["hostname"] == "current"
    assert "synthetic-wg-secret" not in repr(result)
    if failure:
        assert result[0]["reason"] == "privileged-pass-failed"


def test_credentials_use_private_socket_not_sudo_streams(monkeypatch):
    module = load_audit()
    actual_peer_uid = module.peer_uid

    def root_peer(connection):
        # The isolated child is the same unprivileged user in this test only.
        assert actual_peer_uid(connection) == os.getuid()
        return 0

    monkeypatch.setattr(module, "peer_uid", root_peer)
    code = (
        "import json, socket, sys\n"
        "assert sys.argv[1] == '--privileged-socket'\n"
        "assert sys.stdin.read() == ''\n"
        "with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:\n"
        "    conn.connect(sys.argv[2])\n"
        "    with conn.makefile('rb') as stream:\n"
        "        assert json.load(stream) == {'wireguard': {'key': 'synthetic-socket-secret'}}\n"
        "print('verified')\n"
    )
    result = module.run_privileged([sys.executable, "-c", code], {"wireguard": {"key": "synthetic-socket-secret"}}, 5)
    assert result.stdout.strip() == "verified" and not result.stderr
    assert "synthetic-socket-secret" not in result.args[-1]
    assert not Path(result.args[-1]).exists()


@pytest.mark.parametrize("failure", ["decrypt", "missing", "malformed"])
def test_failed_optional_vault_preserves_unprivileged_audit(tmp_path, monkeypatch, capsys, failure):
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    vault = tmp_path / "vault.gpg"
    rows = [{"setting": "hostname", "status": "current"},
            {"setting": "wireguard_config", "status": "unknown", "reason": "permission-denied"}]

    def unlock(path, paths):
        assert path == vault and paths == [inventory]
        if failure == "decrypt":
            raise subprocess.CalledProcessError(2, ["gpg"], stderr="synthetic-private-error")
        if failure == "missing":
            raise FileNotFoundError("synthetic-private-path")
        raise ValueError("synthetic-private-document")

    def audit(paths, **kwargs):
        assert paths == [inventory] and kwargs["secrets"] is None
        return rows

    monkeypatch.setattr(module, "audit_secrets", unlock)
    monkeypatch.setattr(module, "audit_drift", audit)
    assert module.main(["--inventory", str(inventory), "--drift", "--json", "--explain",
                        "--vault", str(vault)]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out) == rows
    assert output.err == "Audit warning: vault-unavailable\n"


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
            "shared": {"wireguard": {"peer": "fixture"}, "unrelated": "not-selected"},
            "hosts": {"fixture": {"wireguard": {"peer": "selected"}}},
        }).encode())

    monkeypatch.setattr(module.subprocess, "run", decrypt)
    assert module.audit_secrets(vault, [inventory]) == {"wireguard": {"peer": "selected"}}
    assert vault.read_bytes() == b"fixture-encrypted"


def test_system_mode_does_not_invoke_gpg_or_sudo(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / "local.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    credential = tmp_path / "audit.cred"
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    monkeypatch.setattr(module, "trusted_path", lambda path: path)

    def decrypt(path):
        assert path == credential
        return {"wireguard": {"fixture": "synthetic-system-credential"}}

    def run(paths, username, secrets, deep, timeout, repository, script):
        assert paths == [inventory] and username == "tester" and deep and timeout == 75
        assert repository == script.parent.parent
        assert secrets == {"wireguard": {"fixture": "synthetic-system-credential"}}
        return [{"setting": "hostname", "status": "unknown", "reason": "permission-denied"}]

    def unexpected(*_args, **_kwargs):
        pytest.fail("System audit must not invoke legacy sudo or GPG")

    monkeypatch.setattr(module, "decrypt_credentials", decrypt)
    monkeypatch.setattr(module, "system_audit", run)
    monkeypatch.setattr(module, "audit_secrets", unexpected)
    monkeypatch.setattr(module, "privileged_retry", unexpected)
    monkeypatch.setattr(module, "audit_drift", unexpected)
    assert module.main(["--inventory", str(inventory), "--drift", "--json", "--system-account", "tester",
                        "--encrypted-credentials", str(credential), "--deep", "--privileged-timeout", "75"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == [{"setting": "hostname", "status": "unknown"}]
    assert not captured.err


def test_system_credentials_unavailable_preserve_checks(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / "local.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    monkeypatch.setattr(module, "trusted_path", lambda path: path)

    def decrypt(_path):
        raise subprocess.CalledProcessError(1, ["systemd-creds"], stderr="synthetic-private-output")

    def run(_paths, _name, secrets, *_args):
        assert secrets is None
        return [{"setting": "hostname", "status": "current"}]

    monkeypatch.setattr(module, "decrypt_credentials", decrypt)
    monkeypatch.setattr(module, "system_audit", run)
    assert module.main(["--inventory", str(inventory), "--drift", "--json", "--system-account", "tester",
                        "--encrypted-credentials", str(tmp_path / "audit.cred")]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == [{"setting": "hostname", "status": "current"}]
    assert captured.err == "Audit warning: vault-unavailable\n"


def test_privileged_credentials_include_only_selected_system_families():
    module = load_audit()
    data = {"crypttab_secrets": {"key": "fixture"}, "notification_secrets": {"key": "fixture"},
            "wireguard": {"key": "fixture"}, "docker": {"key": "not-selected"}}
    assert module.privileged_payload({"crypttab", "failure_notifications"}, data) == {
        "crypttab_secrets": data["crypttab_secrets"], "notification_secrets": data["notification_secrets"],
    }


def test_vault_honors_configured_noninteractive_gpg(tmp_path, monkeypatch):
    """Use a disposable keyring to reproduce password-free deployment decryption."""
    if not shutil.which("gpg") or not shutil.which("gpgconf"):
        pytest.skip("GnuPG tools unavailable for isolated integration test")
    module = load_audit()
    inventory = tmp_path / "inventory.py"
    inventory.write_text("hostname = 'fixture'\n", encoding="utf-8")
    vault = tmp_path / "vault.gpg"
    document = {"wireguard": {"peer": "synthetic-audit-credential-824"}}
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
