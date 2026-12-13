"""Exercise synchronization entry points, rejection and preservation paths."""

import ast
import os
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

from conftest import ROOT
import sync_inventory


def collector(name):
    """Load a collector without running its CLI."""
    return runpy.run_path(str(ROOT / f"scripts/sync-{name}.py"))


def invoke(name, monkeypatch, inventory, *arguments):
    """Run the actual CLI against an isolated inventory."""
    path = ROOT / f"scripts/sync-{name}.py"
    monkeypatch.setattr(sys, "argv", [str(path), "--inventory", str(inventory), *map(str, arguments)])
    return runpy.run_path(str(path), run_name="__main__")


@pytest.fixture(name="inventory")
def fixture_inventory(tmp_path, monkeypatch):
    folder = tmp_path / "group_data"
    folder.mkdir()
    (tmp_path / "deploy.py").touch()
    target = folder / "@local.py"
    target.write_text("# preserved\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return target


def test_cron_imports_only_selected_literal_commands():
    text = (
        "# comment\n0 1 * * * /usr/bin/true\n0 1 * * * /usr/bin/true\n"
        "0 2 * * * /usr/bin/false\n0 3 * * * /usr/bin/echo x\n"
        "0 invalid * * * /usr/bin/true\n"
    )
    jobs = collector("cron")["parse_jobs"](text, {"/usr/bin/true", "/usr/bin/echo x"}, set())
    assert len(jobs) == 1
    assert jobs[0]["command"] == "/usr/bin/true"
    assert jobs[0]["hour"] == "1"


@pytest.mark.parametrize(("code", "stderr", "success"), [
    (0, "", True), (1, "no crontab for tester", True), (1, "permission denied", False),
], ids=["read", "empty", "failure"])
def test_cron_cli_preview_and_errors(inventory, monkeypatch, capsys, code, stderr, success):
    synthetic = "0 1 * * * /usr/bin/true\n0 2 * * * /bin/example --password=SYNTHETIC_ABC123\n"
    def run(command, **_kwargs):
        assert command == ["crontab", "-l"]
        return subprocess.CompletedProcess(command, code, synthetic if code == 0 else "", stderr)
    monkeypatch.setattr(subprocess, "run", run)
    if success:
        invoke("cron", monkeypatch, inventory, "--include-command", "/usr/bin/true")
    else:
        with pytest.raises(SystemExit) as exc:
            invoke("cron", monkeypatch, inventory, "--include-command", "/usr/bin/true", "--write")
        assert exc.value.code == 1
    assert inventory.read_text(encoding="utf-8") == "# preserved\n"
    output = capsys.readouterr()
    assert "SYNTHETIC_ABC123" not in output.out + output.err


def test_flatpak_cli_refuses_root_and_previews_user_apps(inventory, monkeypatch, capsys):
    def read(*command):
        assert command == ("flatpak", "list", "--user", "--app", "--columns=application")
        return "org.example.App\nme.proton.Mail\ninvalid\n"
    monkeypatch.setattr(sync_inventory, "read_command", read)
    monkeypatch.setattr(os, "getuid", lambda: 0)
    with pytest.raises(SystemExit) as exc:
        invoke("flatpak", monkeypatch, inventory)
    assert exc.value.code == 1
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    invoke("flatpak", monkeypatch, inventory)
    assert "1 to import" in capsys.readouterr().out
    assert inventory.read_text(encoding="utf-8") == "# preserved\n"


@pytest.mark.parametrize("text", [
    "# BEGIN PYINFRA DOCKER HOSTS\n# BEGIN PYINFRA DOCKER HOSTS\n",
    "# END PYINFRA DOCKER HOSTS\n",
    "192.0.2.1\n",
    "192.0.2.1 invalid/name\n",
], ids=["duplicate-marker", "unmatched-marker", "no-host", "invalid-host"])
def test_hosts_reject_malformed_input(text):
    with pytest.raises(ValueError):
        collector("hosts")["parse_hosts"](text, set())


def test_hosts_cli_preserves_existing_mappings(inventory, monkeypatch, tmp_path):
    source = tmp_path / "hosts"
    source.write_text("0.0.0.0 ignored\n224.0.0.1 ignored\n127.0.0.1 localhost\n"
                      "192.0.2.1 old\n192.0.2.2 new\n192.0.2.2 new other\n", encoding="utf-8")
    inventory.write_text("hostnames = {'192.0.2.1': ['configured']}\n", encoding="utf-8")
    invoke("hosts", monkeypatch, inventory, "--hosts-file", source, "--write")
    updated = inventory.read_text(encoding="utf-8")
    assert sync_inventory.assignment(updated, "hostnames")[0] == {
        "192.0.2.1": ["configured"], "192.0.2.2": ["new", "other"],
    }
    before = inventory.stat().st_mtime_ns
    invoke("hosts", monkeypatch, inventory, "--hosts-file", source, "--write")
    assert inventory.stat().st_mtime_ns == before


@pytest.mark.parametrize("text", [
    "Host", "Host test\nHost test\n", "Match all\n",
], ids=["incomplete", "duplicate", "match"])
def test_ssh_refuses_ambiguous_blocks(text):
    with pytest.raises(ValueError):
        collector("ssh")["parse_hosts"](text)


def test_ssh_cli_preserves_existing_and_excludes_unsafe_blocks(inventory, monkeypatch, tmp_path):
    source = tmp_path / "ssh_config"
    source.write_text(
        "Host existing\n HostName changed.example\n"
        "Host safe\n HostName safe.example\n Port 2222\n"
        "Host unsafe\n ProxyCommand command\n User tester\n"
        "Host badvalue\n User invalid user\n Port 22\n",
        encoding="utf-8",
    )
    inventory.write_text("ssh_config = {'existing': 'HostName original.example'}\n", encoding="utf-8")
    invoke("ssh", monkeypatch, inventory, "--config", source, "--write")
    assert sync_inventory.assignment(inventory.read_text(encoding="utf-8"), "ssh_config")[0] == {
        "existing": "HostName original.example", "safe": "    HostName safe.example\n    Port 2222",
    }


@pytest.mark.parametrize("kind", ["symlink", "missing", "outside", "extension"])
def test_udev_rejects_unreviewed_paths(inventory, monkeypatch, tmp_path, kind):
    rules = tmp_path / "rules"
    rules.mkdir()
    outside = tmp_path / "outside.rules"
    outside.write_text("# fixture\n", encoding="utf-8")
    target = rules / "99-test.rules"
    if kind == "symlink":
        target.symlink_to(outside)
    elif kind == "outside":
        target = outside
    elif kind == "extension":
        target = rules / "invalid.txt"
        target.touch()
    with pytest.raises(SystemExit) as exc:
        invoke("udev", monkeypatch, inventory, "--rules-dir", rules, "--dpkg-info", tmp_path, "--rule-file", target, "--write")
    assert exc.value.code == 1
    assert inventory.read_text(encoding="utf-8") == "# preserved\n"


def test_udev_cli_preserves_managed_rules_and_withholds_credentials(inventory, monkeypatch, tmp_path, capsys):
    rules = tmp_path / "rules"
    rules.mkdir()
    inventory.write_text("udev = {'90-existing.rules': 'configured'}\n", encoding="utf-8")
    inputs = {
        "90-existing.rules": "different",
        "91-safe.rules": 'SUBSYSTEM=="usb", MODE="0660"',
        "92-sensitive.rules": 'ENV{TOKEN}="SYNTHETIC_TEST_VALUE"',
        "93-generated.rules": "# generated by software",
    }
    args = []
    for filename, contents in inputs.items():
        path = rules / filename
        path.write_text(contents, encoding="utf-8")
        args.extend(("--rule-file", path))
    (tmp_path / "package.list").write_text("/etc/udev/rules.d/10-package.rules\n/usr/bin/example\n", encoding="utf-8")
    invoke("udev", monkeypatch, inventory, "--rules-dir", rules, "--dpkg-info", tmp_path, *args, "--write")
    assert sync_inventory.assignment(inventory.read_text(encoding="utf-8"), "udev")[0] == {
        "90-existing.rules": "configured", "91-safe.rules": inputs["91-safe.rules"],
    }
    assert "SYNTHETIC_TEST_VALUE" not in capsys.readouterr().out


def test_udev_direct_collector_handles_sensitive_input_without_report_state(inventory, tmp_path):
    source = tmp_path / "90-example.rules"
    source.write_text('ENV{TOKEN}="SYNTHETIC_TEST_VALUE"', encoding="utf-8")
    args = SimpleNamespace(rule_file=[source], rules_dir=tmp_path, dpkg_info=tmp_path)
    original = inventory.read_text(encoding="utf-8")
    assert collector("udev")["collect"](tmp_path, inventory, original, args) == original


@pytest.mark.parametrize("source", ["usbguard = []", "usbguard = alias = {}", "usbguard = {'enabled': 1}"])
def test_usbguard_refuses_nonliteral_or_invalid_configuration(source):
    with pytest.raises(ValueError):
        collector("usbguard")["update_inventory"](source, {"rules": ["allow"]})


def test_usbguard_cli_previews_live_policy(inventory, monkeypatch, tmp_path):
    config = tmp_path / "usbguard.conf"
    config.write_text("# comment\nImplicitPolicyTarget=block\n\n", encoding="utf-8")
    def read(command, **_kwargs):
        assert command == ["sudo", "--", "usbguard", "list-rules"]
        return subprocess.CompletedProcess(command, 0, "1: allow\n")
    monkeypatch.setattr(subprocess, "run", read)
    invoke("usbguard", monkeypatch, inventory, "--daemon-config", config)
    assert inventory.read_text(encoding="utf-8") == "# preserved\n"
    with pytest.raises(ValueError, match="Malformed"):
        collector("usbguard")["parse_daemon_config"]("invalid line")


def test_additive_import_rejects_incompatible_values():
    with pytest.raises(ValueError, match="Incompatible"):
        sync_inventory.merge_additions("hostnames = []", "hostnames", {"192.0.2.1": ["test"]})
    with pytest.raises(ValueError, match="Expected additive"):
        sync_inventory.merge_additions("hostname = 'existing'", "hostname", "new")
    updated = sync_inventory.replace_value("hostname = 'old' # café\n", "hostname", "new")
    assert ast.literal_eval(ast.parse(updated).body[0].value) == "new"
    assert updated.endswith("# café\n")


def test_inventory_group_without_setting_is_ignored(inventory):
    (inventory.parent / "other.py").write_text("unrelated = 1\n", encoding="utf-8")
    assert sync_inventory.configured(inventory.parent.parent, inventory, "", "hostname") == []
