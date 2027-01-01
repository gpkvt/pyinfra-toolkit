"""Safe, idempotent declarative ZFS pool and dataset management.

Only creates pools/datasets/snapshots explicitly requested. Never destroys,
exports, imports, replaces devices, or recursively deletes ZFS data.
"""
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import PurePosixPath


POOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]*")
DATASET_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]*(?:/[A-Za-z0-9_.:-]+)*")
PROPERTY_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_:.-]*")
SIZE_VALUE = re.compile(r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:B|([KMGTPEZ])(?:I?B)?)?", re.ASCII | re.IGNORECASE)


def _pool_devices(name, pool):
    """Validate vdev layouts and return unique stable pool device paths."""
    devices = pool.get("devices", [])
    vdevs = pool.get("vdevs", [])
    if not isinstance(devices, list) or not isinstance(vdevs, list):
        raise ValueError(f"zfs.pools.{name}.devices and vdevs must be lists")
    if devices and vdevs:
        raise ValueError(f"zfs.pools.{name} must use devices or vdevs, not both")
    all_devices = list(devices)
    if vdevs and not any(
        isinstance(vdev, dict) and isinstance(vdev.get("type"), str)
        and vdev.get("type") in {"mirror", "raidz1", "raidz2", "raidz3"}
        for vdev in vdevs
    ):
        raise ValueError(f"ZFS pool {name!r} requires a data vdev")
    for vdev in vdevs:
        if not isinstance(vdev, dict) or not isinstance(vdev.get("type"), str) or vdev.get("type") not in {"mirror", "raidz1", "raidz2", "raidz3", "spare", "log", "cache"}:
            raise ValueError(f"Invalid ZFS vdev layout for pool {name!r}")
        members = vdev.get("devices")
        if not isinstance(members, list) or not members:
            raise ValueError(f"ZFS vdev {name!r} requires a non-empty devices list")
        minimum = {"mirror": 2, "raidz1": 3, "raidz2": 4, "raidz3": 5}.get(vdev["type"], 1)
        if len(members) < minimum:
            raise ValueError(f"ZFS {vdev['type']} vdev in pool {name!r} requires at least {minimum} devices")
        all_devices.extend(members)
    if any(
        not isinstance(device, str) or not device.startswith("/dev/disk/by-id/")
        or "\x00" in device or device.endswith("/") or ".." in PurePosixPath(device).parts
        for device in all_devices
    ):
        raise ValueError(f"zfs.pools.{name}.devices must contain stable /dev/disk/by-id paths")
    if len(set(all_devices)) != len(all_devices):
        raise ValueError(f"ZFS pool {name!r} repeats a device across vdevs")
    return all_devices


def _validate_pool_properties(name, pool):
    """Validate portable ZFS pool properties."""
    properties = pool.get("properties", {})
    if not isinstance(properties, dict) or any(
        not isinstance(key, str) or not PROPERTY_NAME.fullmatch(key) or not isinstance(value, (str, int, bool))
        or isinstance(value, str) and ("\x00" in value or "\n" in value or "\r" in value)
        for key, value in properties.items()
    ):
        raise ValueError(f"Invalid properties for ZFS pool {name!r}")


def _validate_pools(pools):
    """Validate pool definitions, layouts, stable devices and properties."""
    for name, pool in pools.items():
        if not isinstance(name, str) or not POOL_NAME.fullmatch(name) or name in {".", ".."} or not isinstance(pool, dict):
            raise ValueError(f"Invalid ZFS pool definition: {name!r}")
        if not isinstance(pool.get("create", False), bool):
            raise ValueError(f"zfs.pools.{name}.create must be a boolean")
        ashift = pool.get("ashift", 12)
        if isinstance(ashift, bool) or not isinstance(ashift, int) or not 9 <= ashift <= 16:
            raise ValueError(f"zfs.pools.{name}.ashift must be an integer from 9 to 16")
        devices = _pool_devices(name, pool)
        if pool.get("create", False) and not devices:
            raise ValueError(f"zfs.pools.{name}.devices or vdevs is required when create is true")
        _validate_pool_properties(name, pool)

def _validate_datasets(datasets, pools):
    """Validate filesystem and volume datasets against declared pools."""
    for name, dataset in datasets.items():
        if not isinstance(name, str) or not DATASET_NAME.fullmatch(name) or not isinstance(dataset, dict):
            raise ValueError(f"Invalid ZFS dataset definition: {name!r}")
        if not isinstance(dataset.get("existing_pool", False), bool):
            raise ValueError(f"zfs.datasets.{name}.existing_pool must be a boolean")
        if any(part in {".", ".."} for part in name.split("/")):
            raise ValueError(f"Invalid ZFS dataset path: {name!r}")
        if name.split("/", 1)[0] not in pools and not dataset.get("existing_pool", False):
            raise ValueError(f"Dataset {name!r} requires a pool definition or existing_pool: true")
        if not isinstance(dataset.get("create", False), bool):
            raise ValueError(f"zfs.datasets.{name}.create must be a boolean")
        dataset_type = dataset.get("type", "filesystem")
        if not isinstance(dataset_type, str) or dataset_type not in {"filesystem", "volume"}:
            raise ValueError(f"Dataset {name!r} type must be filesystem or volume")
        if dataset_type == "volume" and (
            isinstance(dataset.get("volsize"), bool)
            or not isinstance(dataset.get("volsize"), (str, int))
            or not re.fullmatch(r"[1-9][0-9]*[KMGTP]?B?", str(dataset.get("volsize")), re.IGNORECASE)
        ):
            raise ValueError(f"ZFS volume {name!r} requires volsize")
        if "sparse" in dataset and not isinstance(dataset["sparse"], bool):
            raise ValueError(f"ZFS dataset {name!r} sparse must be a boolean")
        properties = dataset.get("properties", {})
        if not isinstance(properties, dict) or any(
            not isinstance(key, str) or not PROPERTY_NAME.fullmatch(key)
            or not isinstance(value, (str, int, bool))
            or isinstance(value, str) and ("\x00" in value or "\n" in value or "\r" in value)
            for key, value in properties.items()
        ):
            raise ValueError(f"Invalid properties for ZFS dataset {name!r}")

def _validate_snapshots(snapshots, pools):
    """Validate explicitly named snapshots and their datasets."""
    for name, snapshot in snapshots.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", name) or not isinstance(snapshot, dict):
            raise ValueError(f"Invalid ZFS snapshot definition: {name!r}")
        if not isinstance(snapshot.get("create", False), bool):
            raise ValueError(f"zfs.snapshots.{name}.create must be a boolean")
        dataset = snapshot.get("dataset")
        if not isinstance(dataset, str) or not DATASET_NAME.fullmatch(dataset):
            raise ValueError(f"Snapshot {name!r} requires a valid dataset")
        if not isinstance(snapshot.get("existing_pool", False), bool):
            raise ValueError(f"zfs.snapshots.{name}.existing_pool must be a boolean")
        if any(part in {".", ".."} for part in dataset.split("/")):
            raise ValueError(f"Invalid ZFS snapshot dataset: {dataset!r}")
        if dataset.split("/", 1)[0] not in pools and not snapshot.get("existing_pool", False):
            raise ValueError(f"Snapshot {name!r} requires a pool definition or existing_pool: true")

def _validate_snapshot_schedules(snapshot_schedules, pools):
    """Validate timestamped snapshot schedules and retention boundaries."""
    targets = {}
    for name, schedule in snapshot_schedules.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or not isinstance(schedule, dict):
            raise ValueError(f"Invalid ZFS snapshot schedule: {name!r}")
        if not isinstance(schedule.get("present", True), bool):
            raise ValueError(f"zfs.snapshot_schedules.{name}.present must be a boolean")
        dataset = schedule.get("dataset")
        prefix = schedule.get("prefix", "pyinfra")
        keep = schedule.get("keep")
        if not isinstance(dataset, str) or not DATASET_NAME.fullmatch(dataset):
            raise ValueError(f"Snapshot schedule {name!r} requires a valid dataset")
        if not isinstance(schedule.get("existing_pool", False), bool):
            raise ValueError(f"zfs.snapshot_schedules.{name}.existing_pool must be a boolean")
        if any(part in {".", ".."} for part in dataset.split("/")):
            raise ValueError(f"Invalid ZFS snapshot schedule dataset: {dataset!r}")
        if dataset.split("/", 1)[0] not in pools and not schedule.get("existing_pool", False):
            raise ValueError(f"Snapshot schedule {name!r} requires a pool definition or existing_pool: true")
        if not isinstance(prefix, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", prefix):
            raise ValueError(f"Snapshot schedule {name!r} prefix must be alphanumeric/dot/dash/underscore")
        if isinstance(keep, bool) or not isinstance(keep, int) or keep < 1:
            raise ValueError(f"Snapshot schedule {name!r} keep must be a positive integer")
        if schedule.get("present", True):
            other = targets.setdefault((dataset, prefix), name)
            if other != name:
                raise ValueError(
                    f"Snapshot schedules {other!r} and {name!r} share dataset {dataset!r} and prefix {prefix!r}; "
                    "use distinct prefixes so they cannot prune each other's snapshots"
                )

def _validate_scrub_schedules(scrub_schedules, pools):
    """Validate pool scrub schedules and lifecycle settings."""
    for name, schedule in scrub_schedules.items():
        if not isinstance(name, str) or not POOL_NAME.fullmatch(name) or not isinstance(schedule, dict):
            raise ValueError(f"Invalid ZFS scrub schedule: {name!r}")
        if not isinstance(schedule.get("existing_pool", False), bool):
            raise ValueError(f"zfs.scrub_schedules.{name}.existing_pool must be a boolean")
        if not isinstance(schedule.get("present", True), bool):
            raise ValueError(f"zfs.scrub_schedules.{name}.present must be a boolean")
        if name not in pools and not schedule.get("existing_pool", False):
            raise ValueError(f"Scrub schedule for {name!r} requires a pool definition or existing_pool: true")

def validate(config):
    """Validate all desired state before any ZFS mutation."""
    if not isinstance(config, dict):
        raise ValueError("zfs configuration must be a mapping")
    sections = {
        "pools": config.get("pools", {}),
        "datasets": config.get("datasets", {}),
        "snapshots": config.get("snapshots", {}),
        "snapshot_schedules": config.get("snapshot_schedules", {}),
        "scrub_schedules": config.get("scrub_schedules", {}),
    }
    for label, entries in sections.items():
        if not isinstance(entries, dict):
            raise ValueError(f"zfs.{label} must be a mapping")
    pools, datasets = sections["pools"], sections["datasets"]
    snapshots = sections["snapshots"]
    snapshot_schedules, scrub_schedules = sections["snapshot_schedules"], sections["scrub_schedules"]
    _validate_pools(pools)
    _validate_datasets(datasets, pools)
    _validate_snapshots(snapshots, pools)
    _validate_snapshot_schedules(snapshot_schedules, pools)
    _validate_scrub_schedules(scrub_schedules, pools)
    return pools, datasets, snapshots, snapshot_schedules, scrub_schedules





def run(args, check=False):
    """Run ZFS CLI commands, raising on failures and returning stdout."""
    result = subprocess.run(args, check=False, capture_output=True, text=True)
    if result.returncode:
        if check:
            return None
        raise RuntimeError(f"{' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def exists(kind, name):
    """Distinguish a missing object from a broken/unavailable ZFS command."""
    command = ["zpool", "list", "-H", "-o", "name"] if kind == "pool" else [
        "zfs", "list", "-H", "-t", "snapshot" if kind == "snapshot" else "filesystem,volume", "-o", "name"
    ]
    return name in run(command).splitlines()


def get_property(kind, name, prop, *, exact=False):
    """Read one property; exact output is unrounded, such as bytes instead of 1.50T."""
    return run([
        "zpool" if kind == "pool" else "zfs", "get", "-H", *(["-p"] if exact else []),
        "-o", "value", prop, name,
    ], check=True)


def property_text(value):
    """Render a configured property value as ZFS command input."""
    return ("on" if value else "off") if isinstance(value, bool) else str(value)


def size_bytes(value):
    """Parse a ZFS number such as 128k, 1.5T or 1TiB; return None for other text."""
    match = SIZE_VALUE.fullmatch(value)
    if not match:
        return None
    number, unit = match.groups()
    scale = 1024 ** ("KMGTPEZ".index(unit.upper()) + 1 if unit else 0)
    # ZFS uses floating point only for decimal input and truncates the result.
    return int(float(number) * scale) if "." in number else int(number) * scale


def property_changes(kind, name, properties):
    """Return only property values that differ from current target state."""
    changes = {}
    for prop, value in properties.items():
        desired = property_text(value)
        # User properties contain a colon and are arbitrary text, never sizes.
        size = None if ":" in prop else size_bytes(desired)
        if size is None:
            current = get_property(kind, name, prop)
        else:
            current = get_property(kind, name, prop, exact=True)
        if current is None:
            raise RuntimeError(f"Cannot read ZFS {kind} property {prop!r} on {name!r}")
        if current != desired and (size is None or size_bytes(current) != size):
            changes[prop] = desired
    return changes


def _pool_state(pools):
    """Check declared pools and stage only creation or changed property work."""
    needed = []
    for name, settings in pools.items():
        pool_exists = exists("pool", name)
        if not pool_exists and settings.get("create", False):
            needed.append(("pool-create", name))
        elif not pool_exists:
            raise RuntimeError(f"Configured ZFS pool {name!r} does not exist (set create: true to create it)")
        else:
            needed.extend(("pool-property", name, prop)
                         for prop in property_changes("pool", name, settings.get("properties", {})))
    return needed


def _dataset_state(datasets):
    """Check declared datasets and stage only creation or changed property work."""
    needed = []
    for name, settings in datasets.items():
        dataset_exists = exists("dataset", name)
        if not dataset_exists and settings.get("create", False):
            needed.append(("dataset-create", name))
        elif not dataset_exists:
            raise RuntimeError(f"Configured ZFS dataset {name!r} does not exist (set create: true to create it)")
        else:
            needed.extend(("dataset-property", name, prop)
                         for prop in property_changes("dataset", name, settings.get("properties", {})))
    return needed


def _snapshot_state(snapshots, datasets):
    """Check explicit snapshots and stage creation only when requested."""
    needed = []
    for name, settings in snapshots.items():
        dataset = settings["dataset"]
        if dataset not in datasets and not exists("dataset", dataset):
            raise RuntimeError(f"Snapshot {name!r} requires existing dataset {dataset!r} or a managed dataset")
        full_name = f"{dataset}@{name}"
        if not exists("snapshot", full_name):
            if settings.get("create", False):
                needed.append(("snapshot-create", full_name))
            else:
                raise RuntimeError(f"Configured ZFS snapshot {full_name!r} does not exist (set create: true to create it)")
    return needed


def _snapshot_schedule_state(schedules, datasets):
    """Ensure every enabled snapshot schedule has a usable dataset."""
    for name, settings in schedules.items():
        if not settings.get("present", True):
            continue
        dataset = settings["dataset"]
        managed = dataset in datasets and datasets[dataset].get("create", False)
        if not managed and not exists("dataset", dataset):
            raise RuntimeError(f"Snapshot schedule {name!r} requires existing dataset {dataset!r} or a managed dataset with create: true")


def _scrub_schedule_state(schedules, pools):
    """Ensure every enabled scrub schedule has a usable pool."""
    for name, settings in schedules.items():
        if not settings.get("present", True):
            continue
        managed = name in pools and pools[name].get("create", False)
        if not managed and not exists("pool", name):
            raise RuntimeError(f"Scrub schedule requires existing pool {name!r} or a managed pool with create: true")


def state(config):
    """Read live ZFS state and return needed/current; unexpected errors fail closed."""
    pools, datasets, snapshots, snapshot_schedules, scrub_schedules = validate(config)
    needed = _pool_state(pools)
    needed.extend(_dataset_state(datasets))
    needed.extend(_snapshot_state(snapshots, datasets))
    _snapshot_schedule_state(snapshot_schedules, datasets)
    _scrub_schedule_state(scrub_schedules, pools)
    return needed


def apply(config):
    """Create missing explicitly requested objects and reconcile selected properties."""
    pools, datasets, snapshots, _snapshot_schedules, _scrub_schedules = validate(config)
    for name, settings in pools.items():
        if not exists("pool", name) and settings.get("create", False):
            vdev_args = list(settings.get("devices", []))
            for vdev in settings.get("vdevs", []):
                vdev_args.extend([vdev["type"], *vdev["devices"]])
            run(["zpool", "create", "-o", f"ashift={settings.get('ashift', 12)}", name, *vdev_args])
        for prop, value in property_changes("pool", name, settings.get("properties", {})).items():
            run(["zpool", "set", f"{prop}={value}", name])
    for name, settings in datasets.items():
        if not exists("dataset", name) and settings.get("create", False):
            create_args = ["zfs", "create", "-p"]
            if settings.get("type", "filesystem") == "volume":
                if settings.get("sparse", False):
                    create_args.append("-s")
                create_args.extend(["-V", str(settings["volsize"])])
            # Some properties, such as volblocksize, can only be set at creation.
            # volsize is already supplied by -V.
            for prop, value in settings.get("properties", {}).items():
                if prop != "volsize":
                    create_args.extend(["-o", f"{prop}={property_text(value)}"])
            run([*create_args, name])
        for prop, value in property_changes("dataset", name, settings.get("properties", {})).items():
            run(["zfs", "set", f"{prop}={value}", name])
    for name, settings in snapshots.items():
        full_name = f"{settings['dataset']}@{name}"
        if not exists("snapshot", full_name) and settings.get("create", False):
            run(["zfs", "snapshot", full_name])


def scheduled_snapshot(dataset, prefix, keep):
    """Create timestamped snapshots and prune only exact managed-prefix timestamps."""
    if (
        not isinstance(dataset, str)
        or not DATASET_NAME.fullmatch(dataset)
        or any(part in {".", ".."} for part in dataset.split("/"))
    ):
        raise ValueError("Invalid scheduled snapshot dataset")
    if not isinstance(prefix, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", prefix):
        raise ValueError("Invalid scheduled snapshot prefix")
    if isinstance(keep, bool) or not isinstance(keep, int) or keep < 1:
        raise ValueError("Snapshot retention must be a positive integer")
    run(["zfs", "list", "-H", "-t", "filesystem,volume", "-o", "name", dataset])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    full_name = f"{dataset}@{prefix}-{stamp}"
    if not exists("snapshot", full_name):
        run(["zfs", "snapshot", full_name])
    output = run(["zfs", "list", "-H", "-t", "snapshot", "-o", "name", "-s", "creation", "-r", dataset])
    managed = [
        name for name in output.splitlines()
        if name.startswith(f"{dataset}@")
        and re.fullmatch(re.escape(prefix) + r"-\d{8}T\d{6}Z", name.partition("@")[2])
    ]
    for old in managed[:-keep]:
        run(["zfs", "destroy", old])


def scrub(pool):
    """Start a scrub only when the pool has no scrub or resilver already running."""
    if not isinstance(pool, str) or not POOL_NAME.fullmatch(pool):
        raise ValueError("Invalid ZFS pool name for scrub")
    status = run(["zpool", "status", pool])
    if re.search(r"(?:scrub|resilver) in progress", status, re.IGNORECASE):
        return
    run(["zpool", "scrub", pool])


def main():
    if sys.argv[1:] and sys.argv[1] == "snapshot" and len(sys.argv) == 5:
        scheduled_snapshot(sys.argv[2], sys.argv[3], int(sys.argv[4]))
        return
    if sys.argv[1:] and sys.argv[1] == "scrub" and len(sys.argv) == 3:
        scrub(sys.argv[2])
        return
    config = json.load(sys.stdin)
    pending = state(config)
    if sys.argv[1:] == ["status"]:
        print("needed" if pending else "current")
    elif sys.argv[1:] == ["apply"]:
        apply(config)
        print("applied" if pending else "current")
    else:
        raise ValueError("Usage: zfs_manager.py status|apply|snapshot|scrub")


if __name__ == "__main__":
    main()
