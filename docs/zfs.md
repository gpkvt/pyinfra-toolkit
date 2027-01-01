# ZFS storage management

The opt-in `tasks/zfs.py` task installs the ZFS administration utilities and
reconciles explicitly declared pools, datasets, properties and snapshots.
Enable it with the top-level `zfs.enabled` flag in host or group data. It is
independent of the server role.

## Example configuration

This example creates a mirrored pool from two stable disk identifiers, a
filesystem dataset, a ZFS volume, one named snapshot, a daily snapshot
schedule retaining seven managed snapshots, and a weekly pool scrub:

```python
zfs = {
    "enabled": True,  # Install ZFS tools and manage the declarations below.
    "pools": {
        "tank": {
            "create": True,  # Create this pool only when it does not already exist.
            "ashift": 12,  # Set the sector alignment at pool creation; valid range is 9-16.
            "vdevs": [
                {
                    "type": "mirror",  # Data vdev layout: mirror, raidz1, raidz2, raidz3, spare, log or cache.
                    "devices": [
                        "/dev/disk/by-id/ata-DISK_A",  # Use stable by-id paths, not /dev/sdX names.
                        "/dev/disk/by-id/ata-DISK_B",  # Every device may appear only once in the pool layout.
                    ],  # Mirrors need at least two devices; RAIDZ needs 3/4/5 for raidz1/2/3.
                },
            ],  # Use either vdevs or devices, never both; vdevs must include a data vdev.
            "properties": {
                "autotrim": "on",  # Reconcile selected pool properties only when their values differ.
            },  # Property names and values are passed to zpool set.
        },
    },
    "datasets": {
        "tank/data": {
            "create": True,  # Create this filesystem dataset if absent.
            "type": "filesystem",  # Select filesystem (default) or volume.
            "properties": {
                "compression": "zstd",  # Set selected ZFS dataset properties.
                "atime": False,  # Boolean properties are translated to on/off.
            },  # Omitted properties are left unchanged.
        },
        "tank/vm": {
            "create": True,  # Create this zvol only if it does not exist.
            "type": "volume",  # Create a block volume rather than a filesystem.
            "volsize": "100G",  # Required for volumes; accepts a positive size such as 100G or 1T.
            "sparse": True,  # Create a sparse volume when true; defaults to false.
        },
        # "otherpool/archive": {
        #     "existing_pool": True,  # Required when the pool is not declared in zfs.pools.
        #     "create": False,  # Require this dataset to exist; do not create it.
        # },
    },
    "snapshots": {
        "baseline": {
            "dataset": "tank/data",  # Dataset on which to create the named snapshot.
            "create": True,  # Create the snapshot if absent; snapshots are never replaced.
        },
    },
    "snapshot_schedules": {
        "daily": {
            "dataset": "tank/data",  # Existing or explicitly managed dataset to snapshot.
            "prefix": "daily",  # Managed snapshot names use prefix-YYYYMMDDTHHMMSSZ.
            "keep": 7,  # Retain this many snapshots matching this exact prefix/timestamp format.
            "hour": 2,  # Cron schedule: run daily at 02:00 UTC/local system time.
            "minute": 0,  # Cron minute field; standard cron fields are supported.
            "present": True,  # Set false to remove this named cron job without deleting snapshots.
        },
    },
    "scrub_schedules": {
        "tank": {
            "day_of_week": 0,  # Cron schedule: Sunday.
            "hour": 3,  # Run at 03:00.
            "minute": 0,  # Cron minute field; standard cron fields are supported.
            "present": True,  # Set false to remove the scrub schedule.
        },
    },
}
```

Replace the example disk identifiers with verified device IDs from the target
host. Do not copy placeholder identifiers into a live inventory. Creating a
pool initializes its selected devices and can make existing data inaccessible;
verify device identity, backups, redundancy and recovery access before setting
`create: True`. Pool creation is intentionally explicit and is never inferred
from the presence of a device list.

## Configuration reference

All sections below are optional mappings and default to empty. The task is
disabled unless `zfs.enabled` is exactly `True`.

| Setting | Supported values and behavior |
| --- | --- |
| `zfs.enabled` | Boolean; defaults to `False`. Installs `zfsutils-linux` and `zfs-zed` when enabled. |
| `pools.NAME.create` | Boolean; defaults to `False`. Creates a missing pool only when true. Existing pools are never destroyed, exported, replaced or recreated. |
| `pools.NAME.devices` | List of unique `/dev/disk/by-id/...` paths for a simple data vdev. |
| `pools.NAME.vdevs` | List of vdev mappings with `type` and non-empty `devices`. Types: `mirror`, `raidz1`, `raidz2`, `raidz3`, `spare`, `log`, `cache`. A data vdev (mirror/RAIDZ) is required when using this form. |
| `pools.NAME.ashift` | Integer 9-16; defaults to 12 and is used only when creating the pool. |
| `pools.NAME.properties` | Mapping of ZFS pool property names to string, integer or boolean values. Only drifted selected properties are set. |
| `datasets.NAME.create` | Boolean; defaults to `False`. Creates a missing dataset only when true. |
| `datasets.NAME.existing_pool` | Boolean; defaults to `False`. Set true when the parent pool is external to this configuration. |
| `datasets.NAME.type` | `filesystem` (default) or `volume`. |
| `datasets.NAME.volsize` | Required positive size for a volume, e.g. `100G`; accepts K/M/G/T/P with optional B. |
| `datasets.NAME.sparse` | Boolean; defaults to false; adds sparse-volume creation when true. |
| `datasets.NAME.properties` | Mapping of selected ZFS dataset property names to string, integer or boolean values. Unlisted properties are untouched. Sizes such as `128k`, `1.5T` or `1TiB` are compared by exact value. Use `none`, not `0`, for no quota; ZFS rejects a zero quota. New datasets receive these properties at creation; ZFS refuses to change creation-only properties such as `volblocksize` or `casesensitivity` on an existing dataset, and the deployment then fails without recreating it. |
| `snapshots.NAME.dataset` | Required dataset name for a named snapshot. |
| `snapshots.NAME.create` | Boolean; defaults to false. Creates the named snapshot only when true; existing snapshots are preserved. |
| `snapshots.NAME.existing_pool` | Boolean; defaults to false. Set true when the dataset's pool is not declared in `pools`. |
| `snapshot_schedules.NAME.dataset` | Required dataset to snapshot. |
| `snapshot_schedules.NAME.prefix` | Snapshot prefix; defaults to `pyinfra`. Only exact names matching this prefix and a UTC timestamp are eligible for retention pruning. Enabled schedules for the same dataset must use different prefixes; otherwise they would prune each other's snapshots, so the deployment is refused. |
| `snapshot_schedules.NAME.keep` | Required positive integer retention count. |
| `snapshot_schedules.NAME.present` | Boolean; defaults to true. False, or deleting the schedule from the configuration, removes the managed cron entry but leaves snapshots intact. |
| `scrub_schedules.POOL.present` | Boolean; defaults to true. False, or deleting the schedule from the configuration, removes the managed cron entry; it does not stop an active scrub. |
| Schedule fields | Both schedule types accept the standard cron fields `minute`, `hour`, `day_of_month`, `month`, `day_of_week`, or `special_time`, using the shared cron configuration rules. |

For datasets, snapshots and schedules that refer to a pool not declared in
`zfs.pools`, set `existing_pool: True` on that declaration. Otherwise the
configuration is rejected before target mutations.

## Safety and lifecycle

- The task validates the complete ZFS configuration before scheduling changes.
- Pool and dataset creation is opt-in per object. Stable by-id device paths are
  required, duplicate devices and undersized vdev layouts are rejected.
- Existing pool/dataset properties are read first; only selected values that
  differ are reconciled. Unselected properties remain untouched.
- Existing pools, datasets and explicitly named snapshots are never destroyed
  or recreated. There is no pool destroy, export, import, device replacement,
  rollback or recursive dataset deletion feature.
- Scheduled snapshots create timestamped snapshots and prune only snapshots
  whose names exactly match the configured dataset, prefix and timestamp
  format. Other snapshots are not touched.
- Scheduled scrubs do not start a second scrub while a scrub or resilver is
  already in progress.
- Cron entries are matched by their exact name, and other crontab entries are
  preserved. Delete a schedule or set `present: False` to remove its entry;
  this does not remove its data.
- A retired entry is removed only if its name starts with
  `pyinfra-zfs-snapshot-` or `pyinfra-zfs-scrub-` and it still runs the
  installed ZFS manager. Otherwise it is kept with a warning.
- With `zfs.enabled: False` nothing is managed, and deployed schedules keep
  running. Remove the schedules and deploy before you disable ZFS management.
- Dry-run behavior follows pyinfra's operation planning; no real pool or
  dataset creation should be tested against production or personal disks.

The task installs ZFS utilities but does not partition disks, configure
boot-time imports, manage encryption keys, create boot environments, replicate
pools, or replace a dedicated backup strategy. Plan those responsibilities
separately.
