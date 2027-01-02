# pylint: disable=E1101
"""Shared test helpers for pyinfra deployment tests."""

import importlib.machinery
import importlib.util
import json
import os
import runpy
import sys
import types
from pathlib import Path

import pytest


pytest_plugins = ("fd_trace",)


@pytest.fixture(autouse=True)
def restrictive_test_umask():
    """Make filesystem fixtures safe regardless of the invoking user's umask."""
    previous = os.umask(0o022)
    try:
        yield
    finally:
        os.umask(previous)


PYINFRA_SPEC = importlib.machinery.ModuleSpec("pyinfra", loader=None, is_package=True)
PYINFRA_SPEC.submodule_search_locations = [str(Path(__file__).parent)]


ROOT = Path(__file__).resolve().parents[1]


class Data(dict):
    """Dictionary that also supports pyinfra-style attribute access."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def load_module(path, name):
    """Load a Python file under an isolated module name."""
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OperationResult:
    """Small stand-in for pyinfra operation results."""
    def __init__(self, changed=False):
        self.changed = changed

    def did_change(self):
        return self.changed


def cron_state(changes=(), kept=(), record=False):
    """Return a successful target response of the cron reconciliation script."""
    return True, types.SimpleNamespace(
        stdout=json.dumps({"changes": list(changes), "kept": list(kept), "record": record}), stderr="",
    )


class HostData(dict):
    """Test data with the access rules of pyinfra's HostData.

    The real class supports attributes and get(), but not subscripting, so
    reject it here as well. Tests may still use update().
    """
    def __getattr__(self, name):
        if name not in self:
            raise AttributeError(name)
        return super().__getitem__(name)

    def __setattr__(self, name, value):
        super().__setitem__(name, value)

    def __getitem__(self, name):
        raise TypeError("'HostData' object is not subscriptable")

    def __setitem__(self, name, value):
        raise TypeError("'HostData' object does not support item assignment")


@pytest.fixture
def task_environment(monkeypatch):
    """Install lightweight pyinfra stubs and return operation mocks."""
    calls = {"apt": [], "files": [], "server": []}

    def operation(kind):
        def record(**kwargs):
            calls[kind].append(kwargs)
        return record

    pyinfra = types.ModuleType("pyinfra")
    pyinfra.__spec__ = PYINFRA_SPEC
    pyinfra.host = types.SimpleNamespace(data=Data())
    facts = types.ModuleType("pyinfra.facts")
    facts_files = types.ModuleType("pyinfra.facts.files")
    facts_files.File = type("File", (), {})
    facts_files.FileContents = type("FileContents", (), {})
    facts_server = types.ModuleType("pyinfra.facts.server")
    facts_server.Command = type("Command", (), {})
    facts_server.Which = type("Which", (), {})
    facts_hardware = types.ModuleType("pyinfra.facts.hardware")
    facts_hardware.Ipv4Addrs = type("Ipv4Addrs", (), {})
    facts.files = facts_files
    facts.server = facts_server
    facts.hardware = facts_hardware
    pyinfra.facts = facts
    monkeypatch.setitem(sys.modules, "pyinfra.facts", facts)
    monkeypatch.setitem(sys.modules, "pyinfra.facts.files", facts_files)
    monkeypatch.setitem(sys.modules, "pyinfra.facts.server", facts_server)
    monkeypatch.setitem(sys.modules, "pyinfra.facts.hardware", facts_hardware)
    operations = types.ModuleType("pyinfra.operations")
    for name in ("apt", "files", "server", "crontab"):
        module = types.ModuleType(f"pyinfra.operations.{name}")
        for function in ("packages", "template", "service", "crontab", "directory", "put"):
            setattr(module, function, operation(name))
        setattr(operations, name, module)
        monkeypatch.setitem(sys.modules, f"pyinfra.operations.{name}", module)

    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "pyinfra.operations", operations)

    def load(feature, config):
        pyinfra.host.data = Data({feature: config})
        return load_module(
            f"tasks/workstation/{feature}.py",
            f"tested_workstation_{feature}",
        )

    return calls, load


@pytest.fixture
def pyinfra_task_harness(monkeypatch):  # pylint: disable=R0914,R0915
    """Install generic pyinfra stubs and capture scheduled operations."""
    calls = []
    included = []
    operation_results = []
    fact_requests = []
    unexpected_facts = []
    # No deployed sysctl parameters or udev rules are recorded by default.
    explicit_facts = {("FileContents", "/var/lib/pyinfra-toolkit/system-settings.json"): None}
    strict = False

    def record_operation(namespace, name, kwargs):
        calls.append((namespace, name, kwargs))
        operation_result = OperationResult()
        operation_results.append((namespace, name, kwargs, operation_result))
        return operation_result

    def make_operation(namespace, name):
        def operation(**kwargs):
            return record_operation(namespace, name, kwargs)
        return operation

    host_data = HostData(runpy.run_path(str(ROOT / "group_data/@local.py.example")))
    host_data.update({
        "homedir": "/home/tester",
        # Editor reconciliation has its own explicit status fixtures.
        "editor": None,
        "visual_editor": None,
        "docker": {},
        "caddy_config": {},
        "proton": {
            "mail": False, "bridge": False, "vpn": False,
            "pass": False, "flatpak": False, "drive_cli": False,
        },
        "apparmor_profiles": [],
        "ufw": {},
        "apt_sources": {},
        "apt_packages": [],
        "flatpak_packages": [],
        "wireguard_config": {},
    })
    # pylint: disable=R0911,R0912
    def get_fact(fact, *args, **kwargs):
        name = getattr(fact, "__name__", "")
        command = kwargs.get("command", args[0] if args else "") if name == "Command" else None
        fact_requests.append((name, command))
        if (name, kwargs.get("path")) in explicit_facts:
            return explicit_facts[name, kwargs.get("path")]
        if (name, command) in explicit_facts:
            return explicit_facts[name, command]
        if strict:
            raise AssertionError(f"Unconfigured fact: {name}; provide an explicit fixture response")
        if name in {"Directory", "File"}:
            return False
        if name == "Command":
            command = kwargs.get("command", args[0] if args else "")
            if command.strip() == "id -u" or command.startswith("id -u "):
                return "1000"
            if command.startswith("id -g "):
                return "1000"
            if "api.github.com/repos/SimoHypers/limusic/releases/latest" in command:
                return "v1.3.0"
            if "api.github.com/repos/caddyserver/caddy/releases/latest" in command:
                return json.dumps({
                    "version": "v2.11.2", "sablier_plugin": "v1.0.2", "dehydrated": "v0.7.2",
                })
            if "PG_VERSION" in command:
                return "new"
            if "remote-list" in command:
                return ""
            unexpected_facts.append((name, command))
            return ""
        if name == "UfwActive":
            return False
        if name in {"UfwRules", "UfwAddedRules"}:
            return set()
        if name == "UfwDefaults":
            return {"incoming": "deny", "outgoing": "allow"}
        if name == "AppArmorStatus":
            return {}
        if name == "Locales":
            return []
        if name in {"FlatpakUpdates", "FlatpakSystemUpdates"}:
            return []
        if name == "VSCodiumExtensions":
            return set()
        if name == "SudoersFile":
            return ""
        unexpected_facts.append((name, command))
        return False

    shell_output = types.SimpleNamespace(
        stdout_lines=[json.dumps([])],
        combined_lines=[],
        stdout="",
        stderr="",
    )
    host = types.SimpleNamespace(
        data=host_data,
        name="test-host",
        toolkit_secrets={},  # Already loaded, so tasks never decrypt a real vault.
        get_fact=get_fact,
        run_shell_command=lambda *args, **kwargs: (True, shell_output),
    )
    local = types.SimpleNamespace(include=included.append)
    pyinfra = types.ModuleType("pyinfra")
    pyinfra.host = host
    pyinfra.state = types.SimpleNamespace(is_executing=False)
    pyinfra.local = local
    pyinfra.logger = types.SimpleNamespace(
        debug=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
    )
    pyinfra.facts = types.ModuleType("pyinfra.facts")
    api = types.ModuleType("pyinfra.api")
    api.FactBase = type("FactBase", (), {})
    api.QuoteString = lambda value: value
    api.StringCommand = lambda *args, **kwargs: (args, kwargs)
    def decorator_factory(*_args, **_kwargs):
        def decorate(function):
            return function
        return decorate

    def operation_decorator(*_args, **_kwargs):
        def decorate(function):
            def schedule(*_args, **kwargs):
                return record_operation("operation", function.__name__, kwargs)

            schedule.__wrapped__ = function
            return schedule
        return decorate

    api.operation = operation_decorator
    api.deploy = decorator_factory
    operations = types.ModuleType("pyinfra.operations")
    for namespace in ("apt", "files", "server", "systemd", "flatpak", "crontab", "python"):
        module = types.ModuleType(f"pyinfra.operations.{namespace}")
        names = {
            "apt": ("packages", "update", "upgrade", "key"),
            "files": (
                "directory", "download", "template", "put", "sync",
                "line", "file", "link", "unarchive", "flags",
            ),
            "server": (
                "shell", "service", "hostname", "timezone", "locale",
                "sysctl", "user", "user_authorized_keys", "etc_hosts",
            ),
            "systemd": ("service", "daemon_reload"),
            "flatpak": ("packages",),
            "crontab": ("crontab",),
            "python": ("call",),
        }[namespace]
        for name in names:
            setattr(module, name, make_operation(namespace, name))
        setattr(operations, namespace, module)
        monkeypatch.setitem(sys.modules, f"pyinfra.operations.{namespace}", module)

    util = types.ModuleType("pyinfra.operations.util")
    util.any_changed = lambda *operations: (lambda: any(item.did_change() for item in operations))
    facts = types.ModuleType("pyinfra.facts")
    pyinfra.facts = facts
    facts_files = types.ModuleType("pyinfra.facts.files")
    facts_files.Directory = type("Directory", (), {})
    facts_files.File = type("File", (), {})
    facts_files.FileContents = type("FileContents", (), {})
    pyinfra.facts.files = facts_files
    facts_server = types.ModuleType("pyinfra.facts.server")
    facts_server.Command = type("Command", (), {})
    facts_server.Which = type("Which", (), {})
    facts_hardware = types.ModuleType("pyinfra.facts.hardware")
    facts_hardware.Ipv4Addrs = type("Ipv4Addrs", (), {})
    facts.hardware = facts_hardware
    facts_server.Timezone = type("Timezone", (), {})
    facts_server.Locales = type("Locales", (), {})
    for name, module in (
        ("pyinfra", pyinfra),
        ("pyinfra.api", api),
        ("pyinfra.operations", operations),
        ("pyinfra.operations.util", util),
        ("pyinfra.facts", facts),
        ("pyinfra.facts.files", facts_files),
        ("pyinfra.facts.server", facts_server),
        ("pyinfra.facts.hardware", facts_hardware),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    def load_task(filename, data=None):
        if data:
            host.data.update(data)
        module_name = f"tested_root_task_{Path(filename).stem}"
        path = ROOT / "tasks" / filename
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def enable_strict_facts():
        """Require explicit fact responses for a focused behavioral test."""
        nonlocal strict
        strict = True

    return types.SimpleNamespace(
        calls=calls,
        operation_results=operation_results,
        fact_requests=fact_requests,
        unexpected_facts=unexpected_facts,
        explicit_facts=explicit_facts,
        enable_strict_facts=enable_strict_facts,
        included=included,
        host=host,
        load=load_task,
    )
