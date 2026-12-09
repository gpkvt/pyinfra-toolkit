"""Regression tests for the read-only USBGuard policy exporter."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

from conftest import ROOT


def load_usbguard_sync():
    """Load the command without running its CLI."""
    spec = importlib.util.spec_from_file_location(
        "sync_usbguard", ROOT / "scripts/sync-usbguard.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_usbguard_sync_preview_write_and_idempotency(tmp_path, capsys, monkeypatch):
    sync = load_usbguard_sync()
    (tmp_path / "group_data").mkdir()
    (tmp_path / "deploy.py").touch()
    monkeypatch.chdir(tmp_path)
    assert sync.find_repository_root() == tmp_path
    inventory = tmp_path / "group_data/@local.py"
    original = 'hostname = "example"\nusbguard = {"enabled": True, "rules": ["block"]}\n'
    inventory.write_text(original, encoding="utf-8")
    inventory.chmod(0o640)
    policy = '12 allow id 1234:5678 serial "abc"\n7 reject id 4321:8765\n'
    monkeypatch.setattr(sync, "list_rules", lambda: policy)
    daemon = tmp_path / "daemon.conf"
    daemon.write_text(
        "RuleFolder=/etc/usbguard/rules.d\nImplicitPolicyTarget=reject\nPresentDevicePolicy=keep\n",
        encoding="utf-8",
    )
    args = ["--daemon-config", str(daemon)]
    sync.main(args)
    assert "Preview only" in capsys.readouterr().out
    assert inventory.read_text(encoding="utf-8") == original
    sync.main([*args, "--write"])
    updated = inventory.read_text(encoding="utf-8")
    assert updated.startswith('hostname = "example"\n')
    assert "'enabled': True" in updated
    assert "'implicit_policy': 'reject'" in updated
    assert "'present_device_policy': 'keep'" in updated
    assert updated.index("allow id") < updated.index("reject id")
    assert inventory.stat().st_mode & 0o777 == 0o640
    assert "12 allow" not in updated
    assert "7 reject" not in updated
    before = inventory.stat().st_mtime_ns
    monkeypatch.setattr(sync, "list_rules", lambda: policy.replace("12 allow", "99: allow").replace("7 reject", "42: reject"))
    sync.main([*args, "--write"])
    assert "No changes." in capsys.readouterr().out
    assert inventory.stat().st_mtime_ns == before


def test_usbguard_sync_preserves_disabled_and_unrelated_settings():
    sync = load_usbguard_sync()
    source = 'other = undefined_function()\nusbguard = {"enabled": False, "custom": 7}\n'
    result = sync.update_inventory(source, {"rules": ["allow id 1234:5678"]})
    assert result.startswith("other = undefined_function()\n")
    assert "'enabled': False" in result
    assert "'custom': 7" in result
    assert "'enabled': False" in sync.update_inventory("other = 1\n", {"rules": ["block id *:*"]})
    with pytest.raises(ValueError):
        sync.update_inventory("usbguard = {}\nusbguard = {}\n", {})


@pytest.mark.parametrize("source", ["", "# empty\n", "allow id 1234:5678", "42 match id *:*"])
def test_usbguard_sync_refuses_invalid_or_empty_rules(source):
    sync = load_usbguard_sync()
    with pytest.raises(ValueError):
        sync.parse_rules(source)


@pytest.mark.parametrize("source", [
    "ImplicitPolicyTarget=invalid",
    "PresentDevicePolicy=invalid",
    "RuleFile=/one\nRuleFile=/two",
])
def test_usbguard_sync_refuses_unsupported_daemon_config(source):
    sync = load_usbguard_sync()
    with pytest.raises(ValueError):
        sync.parse_daemon_config(source)


def test_usbguard_sync_reads_protected_policy_using_sudo_only(tmp_path, monkeypatch):
    sync = load_usbguard_sync()
    policy = tmp_path / "rules.conf"

    def denied(_path, **_kwargs):
        raise PermissionError("protected")

    def run(command, **kwargs):
        assert command == ["sudo", "--", "cat", "--", str(policy)]
        assert kwargs["check"] is True
        return subprocess.CompletedProcess(command, 0, stdout="allow id 1234:5678\n")

    monkeypatch.setattr(Path, "read_text", denied)
    monkeypatch.setattr(sync.subprocess, "run", run)
    assert sync.read_policy_file(policy) == "allow id 1234:5678\n"


def test_usbguard_sync_refuses_concurrent_inventory_edit(tmp_path):
    sync = load_usbguard_sync()
    inventory = tmp_path / "@local.py"
    inventory.write_text("changed = True\n", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        sync.write_inventory(inventory, "old = True\n", "new = True\n")
    assert inventory.read_text(encoding="utf-8") == "changed = True\n"


def test_usbguard_list_rules_uses_read_only_cli(monkeypatch):
    sync = load_usbguard_sync()

    def run(command, **kwargs):
        assert command == ["sudo", "--", "usbguard", "list-rules"]
        assert kwargs["check"] is True
        return subprocess.CompletedProcess(command, 0, stdout="17 allow id 1234:5678\n")

    monkeypatch.setattr(sync.subprocess, "run", run)
    assert sync.parse_rules(sync.list_rules()) == ["allow id 1234:5678"]


def test_usbguard_sync_cli_failure_does_not_write(tmp_path, monkeypatch):
    sync = load_usbguard_sync()
    inventory = tmp_path / "@local.py"
    original = "usbguard = {}\n"
    inventory.write_text(original, encoding="utf-8")
    daemon = tmp_path / "daemon.conf"
    daemon.write_text("ImplicitPolicyTarget=block\n", encoding="utf-8")

    def fail():
        raise subprocess.CalledProcessError(1, ["usbguard", "list-rules"])

    monkeypatch.setattr(sync, "list_rules", fail)
    with pytest.raises(SystemExit) as exc:
        sync.main(["--inventory", str(inventory), "--daemon-config", str(daemon), "--write"])
    assert exc.value.code == 1
    assert inventory.read_text(encoding="utf-8") == original


def test_usbguard_parse_rules_accepts_both_id_formats_and_preserves_attributes():
    """Only transient IDs are removed, including colon-separated IDs."""
    sync = load_usbguard_sync()
    rule = ('allow id 1d6b:0002 serial "example" name "xHCI Host Controller" '
            'hash "example-hash" parent-hash "example-parent" '
            'with-interface 09:00:00 with-connect-type ""')
    assert sync.parse_rules(f"1: {rule}\n2 block id 1234:5678\n3: reject\n") == [
        rule, "block id 1234:5678", "reject",
    ]


def test_usbguard_unsupported_lines_abort_without_disclosing_rules(tmp_path, monkeypatch, capsys):
    """Report all malformed line numbers, never import an incomplete policy."""
    sync = load_usbguard_sync()
    inventory = tmp_path / "@local.py"
    original = "usbguard = {}\n"
    inventory.write_text(original, encoding="utf-8")
    daemon = tmp_path / "daemon.conf"
    daemon.write_text("ImplicitPolicyTarget=block\n", encoding="utf-8")
    monkeypatch.setattr(sync, "list_rules", lambda: (
        '1: allow id 1234:5678\n2: invalid serial "private-value"\n'
        '3: reject\n4: invalid hash "private-hash"\n'
    ))
    with pytest.raises(SystemExit) as exc:
        sync.main(["--inventory", str(inventory), "--daemon-config", str(daemon), "--write"])
    assert exc.value.code == 1
    assert inventory.read_text(encoding="utf-8") == original
    error = capsys.readouterr().err
    assert "line(s): 2, 4" in error
    assert "private-value" not in error
    assert "private-hash" not in error
