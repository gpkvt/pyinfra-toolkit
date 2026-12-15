"""Verify scanner configuration without real scanner devices."""

import subprocess
from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment

from helpers import scanner_preferences as scanner


def test_reconcile_preserves_existing_and_noops(tmp_path):
    dll = tmp_path / "dll.conf"
    net = tmp_path / "net.conf"
    dll.write_text("# keep\npixma\n", encoding="utf-8")
    net.write_text("# keep\nold.example\nconnect_timeout = 5\n", encoding="utf-8")
    net.chmod(0o600)
    settings = {"hosts": ["new.example"], "connect_timeout": 10, "backends": ["airscan"]}
    assert scanner.reconcile(tmp_path, settings)
    assert "new.example" not in net.read_text()
    assert scanner.reconcile(tmp_path, settings, apply=True)
    assert dll.read_text() == "# keep\npixma\nairscan\nnet\n"
    assert net.read_text() == "# keep\nold.example\nconnect_timeout = 10\nnew.example\n"
    assert net.stat().st_mode & 0o777 == 0o600
    before = net.stat().st_mtime_ns
    assert not scanner.reconcile(tmp_path, settings, apply=True)
    assert net.stat().st_mtime_ns == before


def test_missing_files_and_unsafe_paths(tmp_path):
    settings = {"hosts": ["192.0.2.1"]}
    assert scanner.reconcile(tmp_path, settings)
    assert not list(tmp_path.iterdir())
    victim = tmp_path / "victim"
    victim.write_text("unchanged", encoding="utf-8")
    (tmp_path / "net.conf").symlink_to(victim)
    with pytest.raises(ValueError):
        scanner.reconcile(tmp_path, settings, apply=True)
    assert victim.read_text() == "unchanged"
    assert not (tmp_path / "dll.conf").exists()


@pytest.mark.parametrize("settings", [{"hosts": ["http://private"]}, {"hosts": ["a\nb"]},
                                     {"backends": ["arbitrary"]}, {"connect_timeout": True}])
def test_bad_settings(settings):
    with pytest.raises(ValueError):
        scanner.normalize(settings)


def test_discovery_timeout(monkeypatch):
    def run(command, **kwargs):
        assert command == ["scanimage", "-L"]
        assert kwargs["timeout"] == 30
        raise subprocess.TimeoutExpired(command, 30)
    monkeypatch.setattr(scanner.subprocess, "run", run)
    with pytest.raises(subprocess.TimeoutExpired):
        scanner.scan_count()


def test_sync_preserves_inventory(tmp_path):
    module = load_module("scripts/sync-scanners.py", "test_scanner_sync")
    net = tmp_path / "net.conf"
    net.write_text("scanner.example\nconnect_timeout = 5\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(scanner_net_file=net, scanner_backend_file=None, discover_scanners=False, verbose=False)
    source = "peripherals = {'scanning': False, 'scanner': {'connect_timeout': 10}}\n"
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "peripherals")[0] == {
        "scanning": False, "scanner": {"connect_timeout": 10, "hosts": ["scanner.example"]},
    }
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


def test_task_defers_scanner_reads(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("workstation/peripherals.py", {"peripherals": {
        "enabled": True, "scanning": True, "scanner": {"hosts": ["scanner.example"]},
    }})
    assert not harness.fact_requests
    operation = next(kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell"))

    def read(command, **kwargs):
        assert command.endswith("status /etc/sane.d")
        assert kwargs["_sudo"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout="current")
    harness.host.run_shell_command = read
    assert not operation["_if"]()
    assert not any(op == "service" for _, op, _ in harness.calls)
