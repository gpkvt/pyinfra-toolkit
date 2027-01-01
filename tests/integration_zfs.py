"""Exercise the ZFS manager against one disposable pool supplied by CI."""

import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT
from helpers import zfs_manager as zfs

POOL = os.environ.get("PYINFRA_TEST_ZFS_POOL", "")
if not POOL.startswith("pyinfratest"):
    pytest.fail("Set PYINFRA_TEST_ZFS_POOL to a disposable pyinfratest* pool", pytrace=False)


def manager(action, datasets):
    """Run the manager script as the deployment task does."""
    config = {"datasets": {
        f"{POOL}/{name}": {"existing_pool": True, "create": True, **options}
        for name, options in datasets.items()}}
    return subprocess.run(
        [sys.executable, str(ROOT / "helpers/zfs_manager.py"), action],
        input=json.dumps(config), capture_output=True, text=True, check=False)


def output(action, datasets):
    """Require success and return the reported state."""
    result = manager(action, datasets)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def exact(name, prop):
    """Read one unrounded property value."""
    return zfs.run(["zfs", "get", "-H", "-p", "-o", "value", prop, f"{POOL}/{name}"])


def history():
    """Return the pool's record of every modifying command."""
    return zfs.run(["zpool", "history", POOL])


@pytest.mark.parametrize(("name", "value", "size"), [
    ("decimal", "1.5G", 3 * 2 ** 29), ("fraction", "1.1G", int(1.1 * 2 ** 30)),
    ("scaled", "1024M", 2 ** 30), ("binary", "1GiB", 2 ** 30), ("bytes", 1610612736, 3 * 2 ** 29),
    ("none", "none", 0),
])
def test_quota_is_exact_and_idempotent(name, value, size):
    datasets = {name: {"properties": {"quota": value, "recordsize": "64k", "atime": False}}}
    assert output("status", datasets) == "needed"
    assert output("apply", datasets) == "applied"
    assert (exact(name, "quota"), exact(name, "recordsize"), exact(name, "atime")) == (str(size), "65536", "off")
    before = history()
    assert output("status", datasets) == "current"
    assert output("apply", datasets) == "current"
    assert history() == before


def test_rejected_property_fails_clearly_without_creating_the_dataset():
    result = manager("apply", {"zero": {"properties": {"quota": 0}}})
    assert result.returncode != 0 and "use 'none' to disable quota" in result.stderr
    assert not zfs.exists("dataset", f"{POOL}/zero")


def test_drift_hidden_by_rounded_output_is_corrected():
    datasets = {"rounded": {"properties": {"quota": "1.50G"}}}
    output("apply", datasets)
    zfs.run(["zfs", "set", f"quota={3 * 2 ** 29 + 4096}", f"{POOL}/rounded"])
    assert zfs.get_property("dataset", f"{POOL}/rounded", "quota") == "1.50G"
    assert output("status", datasets) == "needed"
    assert output("apply", datasets) == "applied"
    assert exact("rounded", "quota") == str(3 * 2 ** 29)


def test_creation_only_properties_apply_to_new_objects_with_missing_parents():
    datasets = {
        "parent/volume": {"type": "volume", "volsize": "100M", "sparse": True,
                          "properties": {"volblocksize": "32K", "compression": "lz4"}},
        "names": {"properties": {"casesensitivity": "insensitive"}},
    }
    assert output("apply", datasets) == "applied"
    assert exact("parent/volume", "volblocksize") == "32768"
    assert exact("parent/volume", "compression") == "lz4"
    assert exact("names", "casesensitivity") == "insensitive"
    assert output("status", datasets) == "current"


def test_creation_only_change_fails_and_preserves_the_volume():
    volume = {"type": "volume", "volsize": "64M", "sparse": True}
    output("apply", {"fixed": {**volume, "properties": {"volblocksize": "16K"}}})
    identity = exact("fixed", "guid")
    result = manager("apply", {"fixed": {**volume, "properties": {"volblocksize": "32K"}}})
    assert result.returncode != 0 and "volblocksize" in result.stderr
    assert (exact("fixed", "guid"), exact("fixed", "volblocksize")) == (identity, "16384")


def test_retention_prunes_only_its_own_snapshots():
    output("apply", {"snapshots": {}})
    dataset = f"{POOL}/snapshots"
    old = [f"{dataset}@daily-2026010{day}T000000Z" for day in range(1, 5)]
    kept = [f"{dataset}@manual", f"{dataset}@weekly-20260101T000000Z"]
    for name in old + kept:
        zfs.run(["zfs", "snapshot", name])
    zfs.scheduled_snapshot(dataset, "daily", 2)
    names = zfs.run(["zfs", "list", "-H", "-t", "snapshot", "-o", "name", "-r", dataset]).splitlines()
    assert set(kept) <= set(names)
    daily = [name for name in names if "@daily-" in name]
    assert len(daily) == 2 and old[-1] in daily and not set(old[:-1]) & set(daily)
