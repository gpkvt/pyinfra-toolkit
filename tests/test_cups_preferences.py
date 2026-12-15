"""Test CUPS planning and discovery without connecting to real printers."""

import subprocess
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


def test_first_install_defers_cups_checks_until_execution(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    state = {"ready": False, "queues": False, "user": False}
    queries = []

    def read(command, **kwargs):
        assert state["ready"], "CUPS queried before installation/start"
        assert not kwargs["print_input"] and not kwargs["print_output"]
        mode = "queues" if command.endswith("status queues /home/tester/.cups/lpoptions") else "user"
        assert command.endswith(f"status {mode} /home/tester/.cups/lpoptions")
        assert kwargs["_sudo"] and kwargs.get("_sudo_user") == ("tester" if mode == "user" else None)
        queries.append(mode)
        return True, SimpleNamespace(stdout="current" if state[mode] else "needed")

    harness.host.run_shell_command = read
    config = {"enabled": True, "printing": True,
              "cups": {"queues": {"office": "ipps://printer.example/ipp/print"}, "default": "office"}}
    harness.load("workstation/peripherals.py", {"username": "tester", "homedir": "/home/tester",
                                               "peripherals": config})
    assert not queries and not harness.fact_requests
    shell = [kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell")]
    assert len(shell) == 2
    operations = [(ns, op) for ns, op, _ in harness.calls]
    assert operations.index(("apt", "packages")) < operations.index(("server", "service")) < operations.index(("server", "shell"))
    state["ready"] = True
    assert shell[0]["_if"]()
    state["queues"] = True
    assert shell[1]["_if"]()
    state["user"] = True
    assert not any(kw["_if"]() for kw in shell)


def test_cups_execution_status_failure_is_not_noop(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    config = {"enabled": True, "printing": True, "cups": {"queues": {"office": "ipp://printer.example/ipp/print"}}}
    harness.load("workstation/peripherals.py", {"username": "tester", "homedir": "/home/tester",
                                               "peripherals": config})
    harness.host.run_shell_command = lambda *_args, **_kwargs: (False, SimpleNamespace(stdout="invalid"))
    condition = next(kw["_if"] for ns, op, kw in harness.calls if (ns, op) == ("server", "shell"))
    with pytest.raises(ValueError, match="Cannot safely inspect"):
        condition()


@pytest.mark.parametrize("stderr,stdout,command,empty", [
    ("lpstat: No destinations added.\n", "", ("lpstat", "-h", "localhost", "-v"), True),
    ("lpstat: Scheduler is not running.\n", "", ("lpstat", "-h", "localhost", "-v"), False),
    ("lpstat: Forbidden\n", "", ("lpstat", "-h", "localhost", "-v"), False),
    ("lpstat: No destinations added.\n", "unexpected", ("lpstat", "-h", "localhost", "-v"), False),
    ("lpstat: No destinations added.\n", "", ("lpadmin", "-p", "office"), False),
])
def test_empty_queue_listing_is_distinct_from_command_failure(monkeypatch, stderr, stdout, command, empty):
    def run(args, **kwargs):
        assert args == command and kwargs["check"] and kwargs["env"]["LC_ALL"] == "C"
        raise subprocess.CalledProcessError(1, args, output=stdout, stderr=stderr)
    monkeypatch.setattr(cups_preferences.subprocess, "run", run)
    if empty:
        assert cups_preferences.read_command(*command) == ""
    else:
        with pytest.raises(subprocess.CalledProcessError):
            cups_preferences.read_command(*command)
