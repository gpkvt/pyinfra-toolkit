"""Regression tests for opt-in ZFS tools and declarative storage management."""

from conftest import ROOT
from helpers.task_selection import selectable_tasks
from helpers import zfs_manager


def test_zfs_task_installs_tools_only_when_enabled(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()

    harness.load("zfs.py", {"zfs": {"enabled": False}})
    assert harness.calls == []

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
    assert zfs_manager.property_changes("dataset", "tank/data", {"compression": "zstd"}) == {}
    assert zfs_manager.property_changes("dataset", "tank/data", {"compression": "lz4"}) == {"compression": "lz4"}


def test_zfs_manager_rejects_unstable_or_missing_pool_devices():
    import pytest

    with pytest.raises(ValueError, match="stable /dev/disk/by-id"):
        zfs_manager.validate({"pools": {"tank": {"create": True, "devices": ["/dev/sda"]}}})
    with pytest.raises(ValueError, match="devices or vdevs is required"):
        zfs_manager.validate({"pools": {"tank": {"create": True}}})


def test_zfs_manager_requires_explicit_existing_pool_for_external_datasets():
    import pytest

    with pytest.raises(ValueError, match="requires a pool definition"):
        zfs_manager.validate({"datasets": {"external/data": {"create": True}}})
    zfs_manager.validate({"datasets": {"external/data": {"existing_pool": True}}})



def test_zfs_manager_validates_snapshot_retention_and_scrub_schedules():
    pools, datasets, snapshots, snapshot_schedules, scrub_schedules = zfs_manager.validate({
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
        "datasets": {"tank/data": {"create": True}},
        "snapshot_schedules": {"daily": {"dataset": "tank/data", "prefix": "daily", "keep": 7, "hour": 2}, "remove": {"dataset": "tank/data", "prefix": "old", "keep": 3, "present": False}},
        "scrub_schedules": {"tank": {"day_of_month": 1, "hour": 3}},
    })
    assert snapshot_schedules["daily"]["keep"] == 7
    assert snapshot_schedules["remove"]["present"] is False
    assert scrub_schedules["tank"]["day_of_month"] == 1


def test_zfs_manager_rejects_unsafe_snapshot_retention_prefix():
    import pytest

    with pytest.raises(ValueError, match="prefix must be"):
        zfs_manager.validate({
            "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
            "snapshot_schedules": {"daily": {"dataset": "tank/data", "prefix": "daily;rm", "keep": 7}},
        })



def test_zfs_task_schedules_manager_only_for_configured_storage(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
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

    def fake_run(args, check=False):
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
    harness.load("zfs.py", {"zfs": {
        "enabled": True,
        "pools": {"tank": {"create": True, "devices": ["/dev/disk/by-id/ata-test"]}},
        "datasets": {"tank/data": {"create": True}},
        "snapshot_schedules": {"daily": {"dataset": "tank/data", "prefix": "daily", "keep": 7, "hour": 2, "minute": 0}},
        "scrub_schedules": {"tank": {"day_of_month": 1, "hour": 3, "minute": 0}},
    }})
    jobs = [kwargs for namespace, operation, kwargs in harness.calls if namespace == "crontab" and operation == "crontab"]
    assert {job["cron_name"] for job in jobs} == {"pyinfra-zfs-snapshot-daily", "pyinfra-zfs-scrub-tank"}
    assert all(job["user"] == "root" and job["present"] is True for job in jobs)
    assert any(namespace == "apt" and kwargs.get("packages") == ["cron"] for namespace, _, kwargs in harness.calls)



def test_zfs_manager_rejects_non_data_and_under_sized_vdevs():
    import pytest

    with pytest.raises(ValueError, match="requires a data vdev"):
        zfs_manager.validate({"pools": {"tank": {"create": True, "vdevs": [{"type": "log", "devices": ["/dev/disk/by-id/ata-test"]}]}}})
    with pytest.raises(ValueError, match="requires at least 2 devices"):
        zfs_manager.validate({"pools": {"tank": {"create": True, "vdevs": [{"type": "mirror", "devices": ["/dev/disk/by-id/ata-test"]}]}}})
