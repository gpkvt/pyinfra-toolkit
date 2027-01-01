"""Regression tests for opt-in ZFS tools and declarative storage management."""

import json

import pytest

from conftest import ROOT, cron_state
from helpers import zfs_manager
from helpers.task_selection import selectable_tasks



def test_zfs_task_installs_tools_only_when_enabled(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()

    harness.load("zfs.py", {"zfs": {"enabled": False}})
    assert harness.calls == []

    harness.host.run_shell_command = lambda *_args, **_kwargs: cron_state()
    harness.load("zfs.py", {"zfs": {"enabled": True}})
    assert len(harness.calls) == 1
    namespace, operation, kwargs = harness.calls[0]
    assert (namespace, operation) == ("apt", "packages")
    assert kwargs["packages"] == ["zfsutils-linux", "zfs-zed"]
    assert kwargs["present"] is True
    assert kwargs["_sudo"] is True
    assert not any(namespace in {"server", "systemd", "files"} for namespace, _, _ in harness.calls)


def test_zfs_task_is_documented_and_registered_for_partial_deployments():
    deploy = (ROOT / "deploy.py").read_text(encoding="utf-8")
    assert '"tasks/zfs.py"' in deploy
    assert "tasks/zfs.py" in selectable_tasks(ROOT)
    assert "tasks/zfs.py" in (ROOT / "docs/tasks.md").read_text(encoding="utf-8")
    assert "zfs.enabled" in (ROOT / "docs/feature-reference.md").read_text(encoding="utf-8")


def test_zfs_manager_validates_creation_and_stable_device_paths():
    pools, datasets, snapshots, _, _ = zfs_manager.validate({
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"], "properties": {"autotrim": "on"}}},
        "datasets": {"tank/data": {"create": True, "properties": {"compression": "zstd", "quota": "1T"}}, "tank/vol": {"create": True, "type": "volume", "volsize": "100G", "sparse": True}},
        "snapshots": {"baseline": {"dataset": "tank/data", "create": True}},
    })
    assert pools["tank"]["create"] is True
    assert datasets["tank/data"]["properties"]["compression"] == "zstd"
    assert datasets["tank/vol"]["type"] == "volume"
    assert snapshots["baseline"]["dataset"] == "tank/data"


def test_zfs_manager_property_drift_and_existing_state_are_noop(monkeypatch):
    monkeypatch.setattr(zfs_manager, "get_property", lambda kind, name, prop: "zstd")
    assert not zfs_manager.property_changes("dataset", "tank/data", {"compression": "zstd"})
    assert zfs_manager.property_changes("dataset", "tank/data", {"compression": "lz4"}) == {"compression": "lz4"}


def test_zfs_manager_rejects_unstable_or_missing_pool_devices():
    with pytest.raises(ValueError, match="stable /dev/disk/by-id"):
        zfs_manager.validate({"pools": {"tank": {"create": True, "devices": ["/dev/sda"]}}})
    with pytest.raises(ValueError, match="devices or vdevs is required"):
        zfs_manager.validate({"pools": {"tank": {"create": True}}})


def test_zfs_manager_requires_explicit_existing_pool_for_external_datasets():
    with pytest.raises(ValueError, match="requires a pool definition"):
        zfs_manager.validate({"datasets": {"external/data": {"create": True}}})
    zfs_manager.validate({"datasets": {"external/data": {"existing_pool": True}}})


def test_zfs_manager_validates_snapshot_retention_and_scrub_schedules():
    _, _, _, snapshot_schedules, scrub_schedules = zfs_manager.validate({
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
        "datasets": {"tank/data": {"create": True}},
        "snapshot_schedules": {"daily": {"dataset": "tank/data", "prefix": "daily", "keep": 7, "hour": 2}, "remove": {"dataset": "tank/data", "prefix": "old", "keep": 3, "present": False}},
        "scrub_schedules": {"tank": {"day_of_month": 1, "hour": 3}},
    })
    assert snapshot_schedules["daily"]["keep"] == 7
    assert snapshot_schedules["remove"]["present"] is False
    assert scrub_schedules["tank"]["day_of_month"] == 1


def test_zfs_manager_rejects_unsafe_snapshot_retention_prefix():
    with pytest.raises(ValueError, match="prefix must be"):
        zfs_manager.validate({
            "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
            "snapshot_schedules": {"daily": {"dataset": "tank/data", "prefix": "daily;rm", "keep": 7}},
        })


def test_zfs_task_schedules_manager_only_for_configured_storage(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.host.run_shell_command = lambda *_args, **_kwargs: cron_state()
    harness.load("zfs.py", {"zfs": {
        "enabled": True,
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
        "datasets": {"tank/data": {"create": True, "properties": {"compression": "zstd"}}},
    }})
    assert any(namespace == "files" for namespace, _, _ in harness.calls)
    assert any(namespace == "server" for namespace, _, _ in harness.calls)
    assert any("zfs_manager.py apply" in str(kwargs.get("commands", [])) for namespace, _, kwargs in harness.calls if namespace == "server")


def test_zfs_manager_apply_creates_only_declared_missing_objects(monkeypatch):
    existing = set()
    commands = []

    def fake_exists(kind, name):
        return (kind, name) in existing

    def fake_run(args, check=False):  # pylint: disable=unused-argument
        commands.append(args)
        if args[:2] == ["zpool", "create"]:
            existing.add(("pool", args[args.index("tank")]))
        elif args[:2] == ["zfs", "create"]:
            existing.add(("dataset", args[-1]))
        elif args[:2] == ["zfs", "snapshot"]:
            existing.add(("snapshot", args[-1]))
        return ""

    monkeypatch.setattr(zfs_manager, "exists", fake_exists)
    monkeypatch.setattr(zfs_manager, "run", fake_run)
    monkeypatch.setattr(zfs_manager, "property_changes", lambda kind, name, properties: {})
    zfs_manager.apply({
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
        "datasets": {"tank/data": {"create": True}},
        "snapshots": {"baseline": {"dataset": "tank/data", "create": True}},
    })
    assert ("pool", "tank") in existing
    assert ("dataset", "tank/data") in existing
    assert ("snapshot", "tank/data@baseline") in existing
    assert [command[:2] for command in commands] == [["zpool", "create"], ["zfs", "create"], ["zfs", "snapshot"]]
    assert not any(command[:2] == ["zpool", "destroy"] or command[:2] == ["zfs", "destroy"] for command in commands)


def test_zfs_task_registers_snapshot_and_scrub_cron_jobs(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = lambda *_args, **_kwargs: cron_state(["add pyinfra-zfs-snapshot-daily (root)"])
    harness.load("zfs.py", {"zfs": {
        "enabled": True,
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
        "datasets": {"tank/data": {"create": True}},
        "snapshot_schedules": {"daily": {"dataset": "tank/data", "prefix": "daily", "keep": 7, "hour": 2, "minute": 0}},
        "scrub_schedules": {"tank": {"day_of_month": 1, "hour": 3, "minute": 0, "present": False}},
    }})
    operation = next(kwargs for _, _, kwargs in harness.calls if kwargs["name"].startswith("Reconcile ZFS schedules"))
    request = json.loads(operation["_stdin"])
    jobs = {job["name"]: job for job in request["jobs"]}
    assert set(jobs) == {"pyinfra-zfs-snapshot-daily", "pyinfra-zfs-scrub-tank"}
    assert all(job["user"] == "root" for job in jobs.values())
    snapshot = jobs["pyinfra-zfs-snapshot-daily"]
    assert snapshot["present"] is True
    assert snapshot["line"] == "0 2 * * * python3 /usr/local/lib/pyinfra-zfs/zfs_manager.py snapshot tank/data daily 7"
    assert jobs["pyinfra-zfs-scrub-tank"]["present"] is False
    # Every generated job must be recognizable as owned once it is retired.
    owned = request["owned"]
    assert owned["user"] == "root"
    assert all(name.startswith(tuple(owned["names"])) and owned["command"] in job["line"] for name, job in jobs.items())
    assert operation["_sudo"] is True and operation["_if"]()
    assert any(namespace == "apt" and kwargs.get("packages") == ["cron"] for namespace, _, kwargs in harness.calls)


def test_zfs_task_without_schedules_removes_retired_ones_without_installing_cron(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = lambda *_args, **_kwargs: cron_state(["remove pyinfra-zfs-snapshot-old (root)"])
    harness.load("zfs.py", {"zfs": {"enabled": True}})
    assert [(namespace, name) for namespace, name, _ in harness.calls] == [("apt", "packages"), ("server", "shell")]
    assert "remove pyinfra-zfs-snapshot-old (root)" in harness.calls[1][2]["name"]
    assert json.loads(harness.calls[1][2]["_stdin"])["jobs"] == []


def test_zfs_manager_rejects_non_data_and_under_sized_vdevs():

    with pytest.raises(ValueError, match="requires a data vdev"):
        zfs_manager.validate({"pools": {"tank": {"create": True, "vdevs": [{"type": "log", "devices": ["/dev/disk/by-id/ata-test"]}]}}})
    with pytest.raises(ValueError, match="requires at least 2 devices"):
        zfs_manager.validate({"pools": {"tank": {"create": True, "vdevs": [{"type": "mirror", "devices": ["/dev/disk/by-id/ata-test"]}]}}})



def test_zfs_snapshot_schedule_creates_and_prunes_only_matching_timestamped_snapshots(monkeypatch):
    commands = []
    existing = [
        "tank/data@daily-20261224T020000Z",
        "tank/data@daily-20261225T020000Z",
        "tank/data@daily-20261226T020000Z",
        "tank/data@manual",
    ]

    def fake_run(args, check=False):  # pylint: disable=unused-argument
        commands.append(args)
        if args[:2] == ["zfs", "list"] and "snapshot" in args:
            created = next((command[-1] for command in commands if command[:2] == ["zfs", "snapshot"]), None)
            return "\n".join(existing + ([created] if created else []))
        return "tank/data"

    monkeypatch.setattr(zfs_manager, "run", fake_run)
    monkeypatch.setattr(zfs_manager, "exists", lambda kind, name: False)
    zfs_manager.scheduled_snapshot("tank/data", "daily", 2)
    destroyed = [command[-1] for command in commands if command[:2] == ["zfs", "destroy"]]
    assert destroyed == existing[:2]
    assert all("@manual" not in name for name in destroyed)


def test_zfs_scrub_skips_running_scrub_and_starts_when_idle(monkeypatch):
    commands = []
    status = {"scan: scrub in progress"}

    def fake_run(args, check=False):  # pylint: disable=unused-argument
        commands.append(args)
        return next(iter(status), "") if args[:2] == ["zpool", "status"] else ""

    monkeypatch.setattr(zfs_manager, "run", fake_run)
    zfs_manager.scrub("tank")
    assert commands == [["zpool", "status", "tank"]]
    status.clear()
    commands.clear()
    zfs_manager.scrub("tank")
    assert commands == [["zpool", "status", "tank"], ["zpool", "scrub", "tank"]]
