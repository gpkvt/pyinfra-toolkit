"""Cover ZFS validation, safe snapshot retention and CLI lifecycle branches."""

import json
import sys
from io import StringIO

import pytest

from helpers import zfs_manager as zfs


@pytest.mark.parametrize("kind,count", [("raidz2", 4), ("raidz3", 5), ("spare", 1), ("log", 1), ("cache", 1)])
def test_validate_accepts_supported_vdev_roles_with_stable_device_ids(kind, count):
    devices = [f"/dev/disk/by-id/fixture-{kind}-{index}" for index in range(count)]
    pools = {"tank": {"create": True, "vdevs": [{"type": kind, "devices": devices}]}}
    if kind in {"spare", "log", "cache"}:
        pools["tank"]["vdevs"].insert(0, {"type": "mirror", "devices": [
            "/dev/disk/by-id/data-a", "/dev/disk/by-id/data-b"]})
    assert zfs.validate({"pools": pools})[0] == pools


@pytest.mark.parametrize("config,message", [
    ({"pools": {"tank": {"create": True, "vdevs": [{"type": "raidz2", "devices": ["/dev/disk/by-id/a"]}]}}}, "requires at least"),
    ({"pools": {"tank": {"create": True, "vdevs": [{"type": "spare", "devices": ["/dev/disk/by-id/a"]}]}}}, "requires a data vdev"),
    ({"pools": {"tank": {"create": True, "vdevs": [{"type": "mirror", "devices": ["/dev/disk/by-id/a", "/dev/disk/by-id/b"]}, {"type": "cache", "devices": ["/dev/disk/by-id/a"]}]}}}, "repeats a device"),
    ({"datasets": {"tank/data": {"create": "yes", "existing_pool": True}}}, "create must be a boolean"),
    ({"datasets": {"tank/data": {"existing_pool": "yes"}}}, "existing_pool must be a boolean"),
    ({"datasets": {"tank/data": {"type": "volume", "existing_pool": True, "volsize": "0G"}}}, "requires volsize"),
    ({"datasets": {"tank/data": {"type": "volume", "existing_pool": True, "volsize": "1.5G"}}}, "requires volsize"),
    ({"datasets": {"tank/data": {"type": "volume", "existing_pool": True, "volsize": "20G", "sparse": "yes"}}}, "sparse must be a boolean"),
    ({"snapshots": {"bad/name": {"dataset": "tank/data", "existing_pool": True}}}, "Invalid ZFS snapshot definition"),
    ({"snapshots": {"baseline": {"dataset": "tank/../data", "existing_pool": True}}}, "Invalid ZFS snapshot dataset"),
    ({"snapshots": {"baseline": {"dataset": "tank/data", "create": "yes", "existing_pool": True}}}, "create must be a boolean"),
    ({"snapshot_schedules": {"daily": {"dataset": "tank/data", "existing_pool": True, "prefix": "bad prefix", "keep": 3}}}, "prefix must be"),
    ({"snapshot_schedules": {"daily": {"dataset": "tank/data", "existing_pool": True, "present": 1, "keep": 3}}}, "present must be a boolean"),
    ({"scrub_schedules": {"bad/name": {"existing_pool": True}}}, "Invalid ZFS scrub schedule"),
    ({"scrub_schedules": {"tank": {"existing_pool": "yes"}}}, "existing_pool must be a boolean"),
])
def test_validate_rejects_remaining_unsafe_zfs_shapes(config, message):
    with pytest.raises(ValueError, match=message):
        zfs.validate(config)


def test_state_checks_existing_pool_dataset_properties_and_enabled_schedules(monkeypatch):
    checks = []
    monkeypatch.setattr(zfs, "exists", lambda kind, name: checks.append((kind, name)) or True)
    monkeypatch.setattr(zfs, "property_changes", lambda kind, name, props:
        {key: str(value) for key, value in props.items()})
    config = {
        "pools": {"tank": {"properties": {"autotrim": True}}},
        "datasets": {"tank/data": {"properties": {"compression": "zstd"}}},
        "snapshot_schedules": {"daily": {"dataset": "external/data", "keep": 2, "existing_pool": True}},
        "scrub_schedules": {"external": {"existing_pool": True}},
    }
    assert zfs.state(config) == [
        ("pool-property", "tank", "autotrim"),
        ("dataset-property", "tank/data", "compression"),
    ]
    assert ("dataset", "external/data") in checks and ("pool", "external") in checks


def test_apply_creates_pool_vdev_dataset_filesystem_and_non_sparse_volume(monkeypatch):
    existing = set()
    commands = []
    monkeypatch.setattr(zfs, "exists", lambda kind, name: (kind, name) in existing)
    monkeypatch.setattr(zfs, "property_changes", lambda *_: {})
    def run(args, _check=False):
        commands.append(args)
        if args[:2] == ["zpool", "create"]:
            existing.add(("pool", args[4]))
        if args[:2] == ["zfs", "create"]:
            existing.add(("dataset", args[-1]))
        if args[:2] == ["zfs", "snapshot"]:
            existing.add(("snapshot", args[-1]))
        return ""
    monkeypatch.setattr(zfs, "run", run)
    zfs.apply({
        "pools": {"tank": {"create": True, "ashift": 13, "vdevs": [{"type": "mirror", "devices": [
            "/dev/disk/by-id/data-a", "/dev/disk/by-id/data-b"]}]}},
        "datasets": {"tank/fs": {"create": True}, "tank/volume": {
            "create": True, "type": "volume", "volsize": "12G", "sparse": False}},
        "snapshots": {"baseline": {"dataset": "tank/fs", "create": True}},
    })
    assert ["zpool", "create", "-o", "ashift=13", "tank", "mirror",
            "/dev/disk/by-id/data-a", "/dev/disk/by-id/data-b"] in commands
    assert ["zfs", "create", "-p", "tank/fs"] in commands
    assert ["zfs", "create", "-p", "-V", "12G", "tank/volume"] in commands
    assert ["zfs", "snapshot", "tank/fs@baseline"] in commands


def test_scheduled_snapshot_prunes_only_exact_managed_timestamp_names(monkeypatch):
    commands = []
    stamp = "20261227T120000Z"
    listed = "\n".join([
        "tank@pyinfra-20260101T000000Z", "tank@pyinfra-20260201T000000Z",
        "tank@pyinfra-20260301T000000Z", "tank@pyinfra-20260401T000000Z",
        "tank@pyinfra-manual", "tank@pyinfra-20260401", "tank@other-20260101T000000Z",
    ])
    monkeypatch.setattr(zfs, "datetime", type("DateTime", (), {
        "now": staticmethod(lambda _tz: type("Now", (), {"strftime": lambda _self, _fmt: stamp})())}))
    monkeypatch.setattr(zfs, "exists", lambda kind, name: False)
    monkeypatch.setattr(zfs, "run", lambda args, check=False: commands.append(args) or (
        listed if args[:3] == ["zfs", "list", "-H"] and "-s" in args else ""))
    zfs.scheduled_snapshot("tank", "pyinfra", 2)
    assert ["zfs", "snapshot", "tank@pyinfra-" + stamp] in commands
    assert ["zfs", "destroy", "tank@pyinfra-20260101T000000Z"] in commands
    assert ["zfs", "destroy", "tank@pyinfra-20260201T000000Z"] in commands
    assert not any("manual" in command[-1] or "other-" in command[-1] for command in commands if command[:2] == ["zfs", "destroy"])


@pytest.mark.parametrize("dataset,prefix,keep", [
    ("tank/data space", "pyinfra", 2), ("tank/data", "bad prefix", 2),
    ("tank/data", "pyinfra", 0), ("tank/data", "pyinfra", True),
])
def test_scheduled_snapshot_rejects_unsafe_dataset_prefix_or_retention(monkeypatch, dataset, prefix, keep):
    monkeypatch.setattr(zfs, "run", lambda *_args, **_kwargs: pytest.fail("No ZFS command on invalid input"))
    with pytest.raises(ValueError):
        zfs.scheduled_snapshot(dataset, prefix, keep)


def test_main_snapshot_and_scrub_dispatch_without_reading_stdin(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["zfs_manager.py", "snapshot", "tank/data", "pyinfra", "2"])
    monkeypatch.setattr(zfs, "scheduled_snapshot", lambda *args: calls.append(("snapshot", args)))
    zfs.main()
    monkeypatch.setattr(sys, "argv", ["zfs_manager.py", "scrub", "tank"])
    monkeypatch.setattr(zfs, "scrub", lambda *args: calls.append(("scrub", args)))
    zfs.main()
    assert calls == [("snapshot", ("tank/data", "pyinfra", 2)), ("scrub", ("tank",))]


def test_main_apply_reports_current_or_applied_state(monkeypatch, capsys):
    config = {"pools": {}, "datasets": {}, "snapshots": {}}
    monkeypatch.setattr(sys, "argv", ["zfs_manager.py", "apply"])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(config)))
    monkeypatch.setattr(zfs, "state", lambda _config: [])
    monkeypatch.setattr(zfs, "apply", lambda _config: None)
    zfs.main()
    assert capsys.readouterr().out == "current\n"
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(config)))
    monkeypatch.setattr(zfs, "state", lambda _config: [("dataset-create", "tank/data")])
    zfs.main()
    assert capsys.readouterr().out == "applied\n"
