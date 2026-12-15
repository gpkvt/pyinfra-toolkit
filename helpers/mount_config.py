"""Conservative persistent data-mount configuration without activating mounts."""

import re
from pathlib import PurePosixPath

MOUNT_TYPES = frozenset({"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "vfat", "exfat", "ntfs3", "nfs", "nfs4", "none"})
SECRET = re.compile(r"pass(?:word|wd|phrase)?=|credentials?=|token=|secret=|key=|://[^/\s@]+@", re.I)
PATH = r"/[A-Za-z0-9_.+@/-]+"


def data_path(path):
    """Only permit normalized persistent paths, not boot or system mountpoints."""
    return isinstance(path, str) and bool(re.fullmatch(PATH, path)) and (
        ".." not in PurePosixPath(path).parts and str(PurePosixPath(path)) == path
    )


def mountpoint(path):
    """Limit unattended management to explicit non-system data-mount directories."""
    return data_path(path) and any(path.startswith(prefix + "/") for prefix in ("/mnt", "/media", "/srv"))


def source_valid(source, kind, options):
    """Require stable disk identifiers, reviewed NFS exports or absolute bind sources."""
    if not isinstance(source, str):
        return False
    if kind == "none":
        return data_path(source) and ("bind" in options or "rbind" in options)
    if kind in {"nfs", "nfs4"}:
        return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*:/[A-Za-z0-9_.+@/-]*", source))
    return bool(re.fullmatch(r"(?:UUID|PARTUUID|LABEL|PARTLABEL)=[A-Za-z0-9_.+-]+", source)) or (
        data_path(source) and source.startswith("/dev/disk/by-")
    )


def normalize(settings):
    """Reject ambiguous, boot-critical, inline-credential and boot-blocking entries."""
    if not isinstance(settings, dict):
        raise ValueError("mounts must be a mapping")
    normalized = {}
    for target, entry in settings.items():
        if not mountpoint(target) or not isinstance(entry, dict) or set(entry) - {"source", "fstype", "options", "dump", "passno"}:
            raise ValueError("Only supported data mountpoints and mount fields may be managed")
        source, kind = entry.get("source"), entry.get("fstype")
        options = entry.get("options", ["defaults", "nofail"])
        dump, passno = entry.get("dump", 0), entry.get("passno", 0)
        if not isinstance(kind, str) or kind not in MOUNT_TYPES or not isinstance(options, list) or not options or not all(
            isinstance(option, str) and re.fullmatch(r"[A-Za-z0-9_.=:/+-]+", option) and not SECRET.search(option)
            for option in options
        ):
            raise ValueError("Unsupported mount type or option")
        if len(options) != len(set(options)) or not ({"nofail", "noauto"} & set(options)):
            raise ValueError("Data mounts require unique options and nofail or noauto")
        if not source_valid(source, kind, options) or SECRET.search(source):
            raise ValueError("Unsupported mount source")
        valid_dump = isinstance(dump, int) and not isinstance(dump, bool) and dump in {0, 1}
        valid_pass = isinstance(passno, int) and not isinstance(passno, bool) and passno in {0, 2}
        if not (valid_dump and valid_pass):
            raise ValueError("Invalid data-mount dump or fsck pass")
        normalized[target] = {"source": source, "fstype": kind, "options": options, "dump": dump, "passno": passno}
    return normalized


def entries(lines):
    """Index fstab mountpoints, retaining untouched lines including unsupported entries."""
    values = {}
    for line in lines:
        content = line.split("#", 1)[0].split()
        if len(content) >= 2:
            values.setdefault(content[1], []).append((line, content))
    return values


def parse_entry(fields):
    """Normalize one supported fstab record, leaving other formats unmanaged."""
    if len(fields) != 6:
        raise ValueError("Unsupported fstab record")
    source, target, kind, options, dump, passno = fields
    return normalize({target: {"source": source, "fstype": kind, "options": options.split(","),
                               "dump": int(dump), "passno": int(passno)}})[target]


def discover(lines):
    """Import only unambiguous supported non-system mountpoints."""
    result = {}
    for target, candidates in entries(lines).items():
        if len(candidates) != 1 or not mountpoint(target):
            continue
        try:
            result[target] = parse_entry(candidates[0][1])
        except ValueError:
            continue
    return result


def changes(lines, desired):
    """Plan additions/options updates; never replace a source or filesystem type."""
    configured = normalize(desired)
    actual = entries(lines)
    result = {}
    for target, entry in sorted(configured.items()):
        candidates = actual.get(target, [])
        if len(candidates) > 1:
            raise ValueError("Duplicate mountpoint in fstab; resolve manually")
        suffix = ""
        if candidates:
            original, fields = candidates[0]
            current = parse_entry(fields)
            if (current["source"], current["fstype"]) != (entry["source"], entry["fstype"]):
                raise ValueError("Refusing to replace an existing mount source or filesystem type")
            if current == entry:
                continue
            if SECRET.search(original):
                raise ValueError("Existing mount record may contain sensitive data")
            comment = original.partition("#")[2]
            if "\\" in comment or "&" in comment:
                raise ValueError("Existing mount comment needs manual review before replacement")
            suffix = " #" + comment if comment else ""
        result[target] = (
            f'{entry["source"]}\t{target}\t{entry["fstype"]}\t'
            f'{",".join(entry["options"])}\t{entry["dump"]}\t{entry["passno"]}{suffix}'
        )
    return result
