"""Cover remaining ZFS validation, state, retention and deployment safety paths."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from conftest import ROOT, cron_state
from helpers import zfs_manager as zfs


def schedules(*entries):
    """Build external-pool snapshot schedules from (dataset, options) pairs."""
    return {"snapshot_schedules": {
        f"job{index}": {"dataset": dataset, "keep": 3, "existing_pool": True, **options}
        for index, (dataset, options) in enumerate(entries)
    }}


@pytest.mark.parametrize("entries", [
    [("tank/data", {}), ("tank/data", {})],
    [("tank/data", {}), ("tank/data", {"prefix": "pyinfra"})],
    [("tank/data", {"prefix": "daily", "keep": 24}), ("tank/data", {"prefix": "daily", "keep": 4})],
])
def test_enabled_schedules_cannot_prune_each_others_snapshots(entries):
    with pytest.raises(ValueError, match="share dataset 'tank/data' and prefix"):
        zfs.validate(schedules(*entries))


@pytest.mark.parametrize("entries", [
    [("tank/data", {"prefix": "hourly"}), ("tank/data", {"prefix": "daily"})],
    [("tank/data", {}), ("tank/other", {})],
    [("tank/data", {}), ("tank/data", {"present": False})],
    [("tank/data", {"present": False}), ("tank/data", {})],
])
def test_independent_or_removed_schedules_remain_valid(entries):
    config = schedules(*entries)
    assert zfs.validate(config)[3] == config["snapshot_schedules"]


@pytest.mark.parametrize(("config", "message"), [
    ({"pools": {"bad/name": {}}}, "Invalid ZFS pool definition"),
    ({"pools": {"tank": []}}, "Invalid ZFS pool definition"),
    ({"datasets": {"/tank": {}}}, "Invalid ZFS dataset definition"),
    ({"datasets": {"tank/data": []}}, "Invalid ZFS dataset definition"),
    ({"datasets": {"tank/../data": {"existing_pool": True}}}, "Invalid ZFS dataset path"),
    ({"snapshots": {"base": {"dataset": "tank/data@other"}}}, "requires a valid dataset"),
    ({"snapshot_schedules": {"bad/name": {}}}, "Invalid ZFS snapshot schedule"),
    ({"snapshot_schedules": {"daily": {"keep": 1}}}, "requires a valid dataset"),
    ({"snapshot_schedules": {"daily": {"dataset": "tank", "keep": 1, "existing_pool": "yes"}}},
     "existing_pool must be a boolean"),
    ({"scrub_schedules": {"tank": {}}}, "requires a pool definition"),
])
def test_malformed_definitions_are_rejected(config, message):
    with pytest.raises(ValueError, match=message):
        zfs.validate(config)


def test_state_requires_undeclared_creation_to_be_explicit(monkeypatch):
    present = {("dataset", "tank/data")}
    monkeypatch.setattr(zfs, "exists", lambda kind, name: (kind, name) in present)
    with pytest.raises(RuntimeError, match="dataset 'tank/missing' does not exist"):
        zfs.state({"datasets": {"tank/missing": {"existing_pool": True}}})
    snapshot = {"snapshots": {"base": {"dataset": "tank/data", "existing_pool": True}}}
    with pytest.raises(RuntimeError, match="snapshot 'tank/data@base' does not exist"):
        zfs.state(snapshot)
    present.add(("snapshot", "tank/data@base"))
    assert not zfs.state(snapshot)


def test_repeated_scheduled_snapshot_in_one_second_is_not_recreated(monkeypatch):
    commands = []

    def run(args, **_kwargs):
        commands.append(args)
        return ""

    monkeypatch.setattr(zfs, "exists", lambda *_args: True)
    monkeypatch.setattr(zfs, "run", run)
    zfs.scheduled_snapshot("tank/data", "daily", 1)
    assert all(command[:2] == ["zfs", "list"] for command in commands)


@pytest.fixture(name="zfs_cli")
def fixture_zfs_cli(tmp_path):
    """Run the installed script against synthetic read-only zpool and zfs commands."""
    log = tmp_path / "commands"
    for name, output in (("zpool", "tank"), ("zfs", "tank/data")):
        tool = tmp_path / name
        tool.write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{log}"\n'
            f'case "$1" in list) echo "{output}" ;; get) echo zstd ;; *) exit 9 ;; esac\n',
            encoding="utf-8")
        tool.chmod(0o700)

    def invoke(action, config):
        result = subprocess.run(
            [sys.executable, str(ROOT / "helpers/zfs_manager.py"), action], input=json.dumps(config),
            env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}/usr/bin{os.pathsep}/bin"},
            capture_output=True, text=True, check=False)
        return result, log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return invoke


def test_script_status_reports_drift_using_read_only_commands(zfs_cli):
    dataset = {"existing_pool": True, "properties": {"compression": "zstd"}}
    config = {"pools": {"tank": {}}, "datasets": {"tank/data": dataset}}
    result, _ = zfs_cli("status", config)
    assert (result.returncode, result.stdout) == (0, "current\n")
    dataset["properties"]["compression"] = "lz4"
    result, commands = zfs_cli("status", config)
    assert (result.returncode, result.stdout) == (0, "needed\n")
    assert {command.split()[1] for command in commands} == {"list", "get"}


def test_script_apply_is_a_noop_for_current_state_and_reports_failures(zfs_cli):
    config = {"datasets": {"tank/data": {"existing_pool": True, "properties": {"compression": "zstd"}}}}
    result, commands = zfs_cli("apply", config)
    assert (result.returncode, result.stdout) == (0, "current\n")
    assert {command.split()[1] for command in commands} == {"list", "get"}
    config["datasets"]["tank/data"]["properties"]["compression"] = "lz4"
    result, commands = zfs_cli("apply", config)
    assert result.returncode != 0 and "applied" not in result.stdout
    assert commands[-1] == "zfs set compression=lz4 tank/data"


@pytest.mark.parametrize("config", [[], {"enabled": "yes"}, {"enabled": None}])
def test_task_rejects_malformed_configuration_before_any_operation(pyinfra_task_harness, config):
    with pytest.raises(ValueError, match="zfs configuration and enabled flag"):
        pyinfra_task_harness.load("zfs.py", {"zfs": config})
    assert not pyinfra_task_harness.calls


def test_task_rejects_conflicting_schedules_before_any_operation(pyinfra_task_harness):
    with pytest.raises(ValueError, match="share dataset"):
        pyinfra_task_harness.load("zfs.py", {"zfs": {
            "enabled": True, **schedules(("tank/data", {}), ("tank/data", {}))}})
    assert not pyinfra_task_harness.calls


@pytest.mark.parametrize(("success", "stdout", "expected"), [
    (True, "needed\n", True), (True, "current\n", False),
    (True, "", None), (True, "unexpected", None), (False, "current", None), (False, "", None),
])
def test_task_applies_only_after_a_trustworthy_status(pyinfra_task_harness, success, stdout, expected):
    harness, requests = pyinfra_task_harness, []

    def status(command, **options):
        if "zfs_manager.py" not in command:
            return cron_state()
        requests.append((command, options))
        return success, SimpleNamespace(stdout=stdout)

    harness.host.run_shell_command = status
    harness.load("zfs.py", {"zfs": {"enabled": True, "pools": {"tank": {}}}})
    shell = next(kwargs for namespace, name, kwargs in harness.calls if (namespace, name) == ("server", "shell"))
    assert not requests, "the manager must not run before its installation"
    if expected is None:
        with pytest.raises(ValueError, match="Cannot safely inspect ZFS state"):
            shell["_if"]()
    else:
        assert shell["_if"]() is expected
    assert len(requests) == 1
    command, options = requests[0]
    assert command.endswith("zfs_manager.py status")
    assert json.loads(options["_stdin"])["pools"] == {"tank": {}}
    assert options["_stdin"] == shell["_stdin"]
