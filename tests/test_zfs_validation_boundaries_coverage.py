"""Exercise remaining ZFS validation boundaries and malformed nested inputs."""

import pytest

from helpers import zfs_manager as zfs


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"pools": {"tank": {"devices": "not-a-list"}}}, "devices and vdevs must be lists"),
        ({"pools": {"tank": {"vdevs": "not-a-list"}}}, "devices and vdevs must be lists"),
        (
            {"pools": {"tank": {
                "devices": ["/dev/disk/by-id/a"],
                "vdevs": [{"type": "mirror", "devices": [
                    "/dev/disk/by-id/b", "/dev/disk/by-id/c"]}],
            }}},
            "must use devices or vdevs",
        ),
        (
            {"pools": {"tank": {"vdevs": [
                {"type": "mirror", "devices": ["/dev/disk/by-id/a", "/dev/disk/by-id/b"]},
                {"type": "unknown", "devices": ["/dev/disk/by-id/c"]},
            ]}}},
            "Invalid ZFS vdev layout",
        ),
        (
            {"pools": {"tank": {"vdevs": [
                {"type": "mirror", "devices": "not-a-list"},
            ]}}},
            "requires a non-empty devices list",
        ),
        (
            {"pools": {"tank": {"vdevs": [
                {"type": "mirror", "devices": []},
            ]}}},
            "requires a non-empty devices list",
        ),
        (
            {"pools": {"tank": {"create": True, "devices": [{"path": "/dev/disk/by-id/a"}]}}},
            "stable /dev/disk/by-id",
        ),
        ({"pools": {"tank": {"properties": []}}}, "Invalid properties for ZFS pool"),
        ({"pools": {"tank": {"properties": {"autotrim": []}}}}, "Invalid properties for ZFS pool"),
        ({"datasets": {"tank/data": {"existing_pool": True, "type": "zvol"}}}, "type must be filesystem or volume"),
        ({"datasets": {"tank/data": {"existing_pool": True, "properties": []}}}, "Invalid properties for ZFS dataset"),
        ({"datasets": {"tank/data": {"existing_pool": True, "properties": {1: "zstd"}}}}, "Invalid properties for ZFS dataset"),
        ({"datasets": {"tank/data": {"existing_pool": True, "properties": {"bad prop": "zstd"}}}}, "Invalid properties for ZFS dataset"),
        ({"snapshots": {"baseline": {"dataset": "tank/data", "existing_pool": "yes"}}}, "existing_pool must be a boolean"),
        ({"snapshot_schedules": {"daily": {"dataset": "tank/../data", "existing_pool": True, "keep": 3}}}, "Invalid ZFS snapshot schedule dataset"),
        ({"snapshot_schedules": {"daily": {"dataset": "tank/data", "existing_pool": True, "keep": True}}}, "keep must be a positive integer"),
        ({"scrub_schedules": {"tank": []}}, "Invalid ZFS scrub schedule"),
    ],
)
def test_validate_rejects_remaining_malformed_nested_shapes_before_mutation(config, message):
    with pytest.raises(ValueError, match=message):
        zfs.validate(config)


def test_validate_accepts_empty_optional_sections_and_boolean_property_values():
    result = zfs.validate({
        "pools": {"tank": {"properties": {"autotrim": True}}},
        "datasets": {"tank/data": {"properties": {"readonly": False}}},
    })

    assert result[0]["tank"]["properties"] == {"autotrim": True}
    assert result[1]["tank/data"]["properties"] == {"readonly": False}
    assert result[2:] == ({}, {}, {})
