"""Test CUPS planning and discovery without connecting to real printers."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment

from helpers import cups_preferences


def test_queue_reconciliation_is_additive(tmp_path):
    settings = {"queues": {"office": "ipps://printer.example/ipp/print"}}
    calls = []
    def run(*args):
        calls.append(args)
        if args[0] == "lpstat":
            return "device for other: usb://existing\n"
        assert args == ("lpadmin", "-h", "localhost", "-p", "office", "-v",
                        "ipps://printer.example/ipp/print", "-m", "everywhere", "-E")
        return ""
    assert cups_preferences.reconcile(settings, "queues", tmp_path, run=run)
    assert len(calls) == 1
    assert cups_preferences.reconcile(settings, "queues", tmp_path, apply=True, run=run)
    assert calls[-1][0] == "lpadmin"
    assert not cups_preferences.reconcile(settings, "queues", tmp_path,
                                         run=lambda *_: "device for office: ipps://printer.example/ipp/print\n")
    with pytest.raises(ValueError, match="conflicts"):
        cups_preferences.reconcile(settings, "queues", tmp_path, apply=True,
                                   run=lambda *_: "device for office: ipp://other/ipp/print\n")


def test_user_preferences_only_change_selected_values(tmp_path):
    config = tmp_path / "lpoptions"
    original = "Default office media=A4 sides=one-sided private=synthetic-secret\nDest other media=Letter\n"
    config.write_text(original, encoding="utf-8")
    desired = {"default": "office", "options": {"office": {"media": "A4", "sides": "two-sided-long-edge"}}}
    calls = []
    def run(*args):
        calls.append(args)
        if args[0] == "lpstat":
            return "device for office: ipps://printer.example/ipp/print\n"
        return ""
    assert cups_preferences.reconcile(desired, "user", config, run=run)
    assert not calls
    assert cups_preferences.reconcile(desired, "user", config, apply=True, run=run)
    assert calls[-1] == ("lpoptions", "-h", "localhost", "-p", "office", "-o", "sides=two-sided-long-edge")
    assert config.read_text(encoding="utf-8") == original
    config.write_text(original.replace("one-sided", "two-sided-long-edge"), encoding="utf-8")
    calls.clear()
    assert not cups_preferences.reconcile(desired, "user", config, apply=True, run=run)
    assert not calls


@pytest.mark.parametrize("uri", ["ipp://user:pass@printer/ipp/print", "socket://printer", "ipps://printer/print?token=private"])
def test_unsupported_endpoints_refused(uri):
    with pytest.raises(ValueError):
        cups_preferences.normalize({"queues": {"office": uri}})


def test_sync_cups_preserves_declared_settings_and_excludes_private_values(tmp_path, monkeypatch):
    module = load_module("scripts/sync-cups.py", "tested_sync_cups")
    home = tmp_path / "home"
    (home / ".cups").mkdir(parents=True)
    prefs = home / ".cups/lpoptions"
    prefs.write_text("Default office media=A4 sides=two-sided-long-edge private=synthetic-private-value\n", encoding="utf-8")
    monkeypatch.setattr(module.Path, "home", lambda: home)
    def read(*args):
        assert args == ("lpstat", "-h", "localhost", "-v")
        return "device for office: ipps://printer.example/ipp/print\ndevice for other: ipp://user:pass@printer.example/print\n"
    monkeypatch.setattr(module, "read_command", read)
    inventory = tmp_path / "workstation.py"
    source = "peripherals = {'enabled': False, 'printing': False, 'cups': {'options': {'office': {'media': 'Letter'}}}}\n"
    args = SimpleNamespace(queue=["office"], user_options=True, verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    result = assignment(updated, "peripherals")[0]
    assert not result["enabled"] and not result["printing"]
    assert result["cups"] == {
        "queues": {"office": "ipps://printer.example/ipp/print"},
        "default": "office",
        "options": {"office": {"media": "Letter", "sides": "two-sided-long-edge"}},
    }
    assert "synthetic-private-value" not in updated and "user:pass@" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
    with pytest.raises(ValueError, match="missing or not"):
        module.collect(tmp_path, inventory, source, SimpleNamespace(queue=["other"], user_options=False))
