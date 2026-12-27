"""Regression coverage for safe scheduled ZFS snapshot retention."""

import pytest

from helpers import zfs_manager as zfs


def test_scheduled_snapshot_prunes_only_old_exact_prefix_snapshots(monkeypatch):
    """Retention removes oldest matching snapshots, not unrelated/manual ones."""
    existing = [
        "tank/data@daily-20261224T010000Z",
        "tank/data@daily-20261225T010000Z",
        "tank/data@daily-20261226T010000Z",
        "tank/data@manual-20261224T010000Z",
        "tank/data@daily-not-a-timestamp",
        "tank/other@daily-20261224T010000Z",
    ]
    commands = []

    def fake_run(args, check=False):
        commands.append(args)
        if args[:5] == ["zfs", "list", "-H", "-t", "filesystem,volume"]:
            return "tank/data"
        if args[:5] == ["zfs", "list", "-H", "-t", "snapshot"]:
            return "\n".join(existing + ["tank/data@daily-20261227T010000Z"])
        return ""

    monkeypatch.setattr(zfs, "run", fake_run)
    monkeypatch.setattr(zfs, "exists", lambda kind, name: False)

    zfs.scheduled_snapshot("tank/data", "daily", 2)

    destroyed = [command[-1] for command in commands if command[:2] == ["zfs", "destroy"]]
    assert destroyed == existing[:2]
    assert ["zfs", "snapshot", "tank/data@daily-"] not in commands
    assert commands[0][-1] == "tank/data"
    assert commands[1][0:2] == ["zfs", "snapshot"]
    assert commands[2][0:2] == ["zfs", "list"]


def test_scheduled_snapshot_does_not_prune_if_listing_fails(monkeypatch):
    """A failed inventory read aborts retention instead of deleting blindly."""
    commands = []

    def fake_run(args, check=False):
        commands.append(args)
        if len(commands) == 1:
            return "tank/data"
        if args[:2] == ["zfs", "snapshot"]:
            return ""
        raise RuntimeError("synthetic snapshot listing failure")

    monkeypatch.setattr(zfs, "run", fake_run)
    monkeypatch.setattr(zfs, "exists", lambda *_args: False)

    with pytest.raises(RuntimeError, match="synthetic snapshot listing failure"):
        zfs.scheduled_snapshot("tank/data", "daily", 1)

    assert not any(command[:2] == ["zfs", "destroy"] for command in commands)


@pytest.mark.parametrize(("dataset", "prefix", "keep"), [
    ("tank/../unsafe", "daily", 3),
    ("tank/data", "../daily", 3),
    ("tank/data", "daily", 0),
    ("tank/data", "daily", True),
])
def test_scheduled_snapshot_rejects_unsafe_retention_inputs_before_commands(
    monkeypatch, dataset, prefix, keep
):
    """Invalid dataset, prefix or retention never reaches the ZFS CLI."""
    commands = []
    monkeypatch.setattr(zfs, "run", lambda args, check=False: commands.append(args))
    with pytest.raises(ValueError):
        zfs.scheduled_snapshot(dataset, prefix, keep)
    assert commands == []
