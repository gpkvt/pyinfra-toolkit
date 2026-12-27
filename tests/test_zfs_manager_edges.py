"""Exercise ZFS manager validation, state checks and commands with synthetic state only."""

import json
import subprocess
import sys
from io import StringIO

import pytest

from helpers import zfs_manager as zfs


def pool(**values):
    return {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-fixture"], **values}}


@pytest.mark.parametrize(("config", "message"), [
    (None, "configuration must be a mapping"),
    ({"pools": []}, "zfs.pools must be a mapping"),
    ({"pools": {"tank": {"ashift": True}}}, "ashift must be an integer"),
    ({"pools": {"tank": {"ashift": 17}}}, "ashift must be an integer"),
    ({"pools": {"tank": {"create": "yes"}}}, "create must be a boolean"),
    ({"pools": {"tank": {"devices": ["/dev/disk/by-id/a"], "vdevs": [{"type": "mirror", "devices": ["/dev/disk/by-id/b", "/dev/disk/by-id/c"]}]}}}, "devices or vdevs"),
    ({"pools": {"tank": {"devices": ["/dev/disk/by-id/a", "/dev/disk/by-id/a"]}}}, "repeats a device"),
    ({"pools": {"tank": {"devices": ["/dev/disk/by-id/../sda"]}}}, "stable /dev/disk/by-id"),
    ({"pools": {"tank": {"properties": {"bad prop": "on"}}}}, "Invalid properties"),
    ({"datasets": {"tank/data": {"type": "volume", "volsize": True}}}, "requires a pool definition"),
    ({"datasets": {"tank/data": {"existing_pool": True, "type": "volume", "volsize": True}}}, "requires volsize"),
    ({"datasets": {"tank/data": {"existing_pool": True, "properties": {"compression": "zstd\nmalicious"}}}}, "Invalid properties"),
    ({"snapshots": {"baseline": {"dataset": "tank/data"}}}, "requires a pool definition"),
    ({"snapshot_schedules": {"daily": {"dataset": "tank/data", "keep": True}}}, "requires a pool definition"),
    ({"snapshot_schedules": {"daily": {"dataset": "tank/data", "keep": 0, "existing_pool": True}}}, "keep must be a positive integer"),
    ({"scrub_schedules": {"tank": {"present": "yes"}, "pools": {"tank": {}}}}, "present must be a boolean"),
])
def test_validate_rejects_invalid_desired_state_before_mutation(config, message):
    with pytest.raises(ValueError, match=message):
        zfs.validate(config)


def test_validate_accepts_all_vdev_types_and_existing_external_schedule_targets():
    pools = {
        "tank": {"create": True, "vdevs": [{"type": "mirror", "devices": [
            "/dev/disk/by-id/a", "/dev/disk/by-id/b"]}]},
        "archive": {"create": True, "vdevs": [{"type": "raidz1", "devices": [
            "/dev/disk/by-id/c", "/dev/disk/by-id/d", "/dev/disk/by-id/e"]}]},
    }
    validated = zfs.validate({
        "pools": pools,
        "datasets": {"external/data": {"existing_pool": True, "create": False}},
        "snapshots": {"baseline": {"dataset": "external/data", "existing_pool": True}},
        "snapshot_schedules": {"daily": {"dataset": "external/data", "existing_pool": True, "keep": 3}},
        "scrub_schedules": {"external": {"existing_pool": True}},
    })
    assert validated[0] == pools
    assert validated[1]["external/data"]["existing_pool"] is True


def test_run_returns_stdout_and_handles_expected_and_unexpected_failures(monkeypatch):
    monkeypatch.setattr(zfs.subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess(
        ["zfs"], 0, stdout="  tank\n", stderr=""))
    assert zfs.run(["zfs", "list"]) == "tank"
    monkeypatch.setattr(zfs.subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess(
        ["zfs"], 1, stdout="", stderr="synthetic failure"))
    assert zfs.run(["zfs", "get"], check=True) is None
    with pytest.raises(RuntimeError, match="synthetic failure"):
        zfs.run(["zfs", "get"])


def test_exists_and_get_property_select_correct_read_only_commands(monkeypatch):
    calls = []
    replies = {
        ("zpool", "list", "-H", "-o", "name"): "tank\narchive",
        ("zfs", "list", "-H", "-t", "filesystem,volume", "-o", "name"): "tank/data",
        ("zfs", "list", "-H", "-t", "snapshot", "-o", "name"): "tank/data@baseline",
        ("zpool", "get", "-H", "-o", "value", "autotrim", "tank"): "on",
        ("zfs", "get", "-H", "-o", "value", "compression", "tank/data"): "zstd",
    }

    def run(args, check=False):
        calls.append((tuple(args), check))
        return replies[tuple(args)]

    monkeypatch.setattr(zfs, "run", run)
    assert zfs.exists("pool", "tank")
    assert zfs.exists("dataset", "tank/data")
    assert zfs.exists("snapshot", "tank/data@baseline")
    assert zfs.get_property("pool", "tank", "autotrim") == "on"
    assert zfs.get_property("dataset", "tank/data", "compression") == "zstd"
    assert calls[-2:] == [
        (("zpool", "get", "-H", "-o", "value", "autotrim", "tank"), True),
        (("zfs", "get", "-H", "-o", "value", "compression", "tank/data"), True),
    ]


def test_property_changes_fail_closed_when_live_value_cannot_be_read(monkeypatch):
    monkeypatch.setattr(zfs, "get_property", lambda *_args: None)
    with pytest.raises(RuntimeError, match="Cannot read ZFS dataset property"):
        zfs.property_changes("dataset", "tank/data", {"compression": "zstd"})


def test_state_reports_only_explicitly_requested_missing_objects(monkeypatch):
    config = {
        "pools": pool(),
        "datasets": {"tank/data": {"create": True}},
        "snapshots": {"baseline": {"dataset": "tank/data", "create": True}},
        "snapshot_schedules": {"disabled": {"dataset": "external/data", "keep": 3, "present": False, "existing_pool": True}},
        "scrub_schedules": {"external": {"present": False, "existing_pool": True}},
    }
    monkeypatch.setattr(zfs, "exists", lambda kind, name: False)
    monkeypatch.setattr(zfs, "property_changes", lambda *_args: {})
    assert zfs.state(config) == [
        ("pool-create", "tank"),
        ("dataset-create", "tank/data"),
        ("snapshot-create", "tank/data@baseline"),
    ]


def test_state_rejects_unmanaged_missing_objects_and_schedule_targets(monkeypatch):
    monkeypatch.setattr(zfs, "exists", lambda *_args: False)
    with pytest.raises(RuntimeError, match="does not exist"):
        zfs.state({"pools": {"tank": {"create": False}}})
    with pytest.raises(RuntimeError, match="requires existing dataset"):
        zfs.state({"snapshots": {"baseline": {"dataset": "tank/data", "existing_pool": True}}})
    with pytest.raises(RuntimeError, match="Snapshot schedule"):
        zfs.state({"snapshot_schedules": {"daily": {"dataset": "tank/data", "keep": 3, "existing_pool": True}}})
    with pytest.raises(RuntimeError, match="Scrub schedule"):
        zfs.state({"scrub_schedules": {"tank": {"existing_pool": True}}})


def test_apply_reconciles_properties_and_creates_sparse_volume_without_destroy(monkeypatch):
    existing = {("pool", "tank"), ("dataset", "tank/data")}
    commands = []

    def fake_exists(kind, name):
        return (kind, name) in existing

    def fake_property_changes(kind, _name, _properties):
        return {"autotrim": "on"} if kind == "pool" else {"compression": "zstd"}

    def fake_run(args, _check=False):
        commands.append(args)
        if args[:2] == ["zfs", "create"]:
            existing.add(("dataset", args[-1]))
        return ""

    monkeypatch.setattr(zfs, "exists", fake_exists)
    monkeypatch.setattr(zfs, "property_changes", fake_property_changes)
    monkeypatch.setattr(zfs, "run", fake_run)
    zfs.apply({
        "pools": {"tank": {"properties": {"autotrim": True}}},
        "datasets": {
            "tank/data": {"properties": {"compression": "zstd"}},
            "tank/volume": {"create": True, "type": "volume", "volsize": "20G", "sparse": True},
        },
        "snapshots": {"baseline": {"dataset": "tank/data", "create": True}},
    })
    assert ["zpool", "set", "autotrim=on", "tank"] in commands
    assert ["zfs", "set", "compression=zstd", "tank/data"] in commands
    assert ["zfs", "create", "-p", "-s", "-V", "20G", "tank/volume"] in commands
    assert ["zfs", "snapshot", "tank/data@baseline"] in commands
    assert not any(command[:2] in (["zpool", "destroy"], ["zfs", "destroy"]) for command in commands)


def test_apply_is_noop_for_existing_state_and_matching_properties(monkeypatch):
    commands = []
    monkeypatch.setattr(zfs, "exists", lambda *_args: True)
    monkeypatch.setattr(zfs, "property_changes", lambda *_args: {})
    monkeypatch.setattr(zfs, "run", lambda args, check=False: commands.append(args))
    zfs.apply({"pools": {"tank": {"properties": {"autotrim": True}}},
               "datasets": {"tank/data": {"properties": {"compression": "zstd"}}},
               "snapshots": {"baseline": {"dataset": "tank/data"}}})
    assert not commands


def test_scrub_validates_name_and_skips_scrub_or_resilver_in_progress(monkeypatch):
    commands = []
    status = {"tank": "scan: resilver in progress"}
    monkeypatch.setattr(zfs, "run", lambda args, check=False: (
        commands.append(args) or status.get(args[-1], "")))
    zfs.scrub("tank")
    assert commands == [["zpool", "status", "tank"]]
    status["tank"] = "pool: tank\nstate: ONLINE"
    zfs.scrub("tank")
    assert commands[-2:] == [["zpool", "status", "tank"], ["zpool", "scrub", "tank"]]
    for name in ("", "-invalid", "tank;destroy"):
        with pytest.raises(ValueError, match="Invalid ZFS pool name"):
            zfs.scrub(name)


def test_main_status_and_rejects_unknown_command(monkeypatch, capsys):
    config = {"pools": {}, "datasets": {}, "snapshots": {}}
    monkeypatch.setattr(sys, "argv", ["zfs_manager.py", "status"])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(config)))
    monkeypatch.setattr(zfs, "state", lambda _config: [])
    zfs.main()
    assert capsys.readouterr().out == "current\n"
    monkeypatch.setattr(sys, "argv", ["zfs_manager.py", "unknown"])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(config)))
    with pytest.raises(ValueError, match="Usage: zfs_manager.py"):
        zfs.main()
