"""Cover persistent data mount validation, conservative discovery and change planning."""

import pytest

from helpers import mount_config


VALID = {"source": "UUID=1234-abcd", "fstype": "ext4", "options": ["defaults", "nofail"], "dump": 0, "passno": 0}


@pytest.mark.parametrize("path", ["/mnt/archive", "/media/backup", "/srv/data/drive1"])
def test_mountpoint_accepts_explicit_data_directories(path):
    assert mount_config.mountpoint(path)


@pytest.mark.parametrize("path", ["/", "/boot", "/etc", "/var", "/mnt", "/media", "/srv",
                                  "/mnt/../etc", "/mnt//data", "/mnt/data/", "relative", "/mnt/data space"])
def test_mountpoint_rejects_system_or_ambiguous_paths(path):
    assert not mount_config.mountpoint(path)


@pytest.mark.parametrize("source,kind,options", [
    ("UUID=1234-abcd", "ext4", ["defaults", "nofail"]),
    ("PARTUUID=part-123", "xfs", ["defaults", "noauto"]),
    ("server.example.org:/export/data", "nfs", ["rw", "nofail"]),
    ("server-1:/export/data", "nfs4", ["rw", "noauto"]),
    ("/srv/source", "none", ["bind", "nofail"]),
    ("/srv/source", "none", ["rbind", "noauto"]),
    ("/dev/disk/by-id/ata-disk", "ext4", ["defaults", "nofail"]),
])
def test_source_valid_accepts_stable_reviewed_sources(source, kind, options):
    assert mount_config.source_valid(source, kind, options)


@pytest.mark.parametrize("source,kind,options", [
    ("/dev/sda1", "ext4", ["defaults", "nofail"]),
    ("disk=secret", "ext4", ["defaults", "nofail"]),
    ("user:password@server:/export", "nfs", ["rw", "nofail"]),
    ("server:/export", "nfs", ["rw", "nofail"]),
    ("relative/path", "none", ["bind", "nofail"]),
    ("/srv/source", "none", ["defaults", "nofail"]),
    ("server:/export", "ext4", ["defaults", "nofail"]),
])
def test_source_valid_rejects_unstable_or_unsafe_sources(source, kind, options):
    assert not mount_config.source_valid(source, kind, options)


@pytest.mark.parametrize("entry", [
    {"source": "UUID=1234", "fstype": "unknown", "options": ["defaults", "nofail"]},
    {"source": "UUID=1234", "fstype": "ext4", "options": []},
    {"source": "UUID=1234", "fstype": "ext4", "options": ["defaults"]},
    {"source": "UUID=1234", "fstype": "ext4", "options": ["defaults", "nofail", "nofail"]},
    {"source": "UUID=1234", "fstype": "ext4", "options": ["credentials=/root/secret", "nofail"]},
    {"source": "UUID=1234", "fstype": "ext4", "options": ["defaults", "nofail"], "dump": True},
    {"source": "UUID=1234", "fstype": "ext4", "options": ["defaults", "nofail"], "passno": 1},
    {"source": "server:/export", "fstype": "nfs", "options": ["rw", "nofail"], "extra": "ignored"},
])
def test_normalize_rejects_invalid_mount_fields(entry):
    with pytest.raises(ValueError):
        mount_config.normalize({"/mnt/archive": entry})


def test_normalize_rejects_non_mapping_and_system_mount_targets():
    with pytest.raises(ValueError):
        mount_config.normalize([])
    with pytest.raises(ValueError):
        mount_config.normalize({"/boot": VALID})


def test_entries_indexes_mountpoint_and_preserves_duplicate_records():
    lines = ["# comment", "UUID=one /mnt/archive ext4 defaults,nofail 0 0",
             "UUID=two /mnt/archive ext4 defaults,nofail 0 0", "tmpfs /run tmpfs defaults 0 0"]
    result = mount_config.entries(lines)
    assert len(result["/mnt/archive"]) == 2
    assert result["/run"][0][0] == lines[3]
    assert "/not-present" not in result


def test_parse_entry_normalizes_valid_fstab_record_and_rejects_unsupported_shapes():
    assert mount_config.parse_entry(["UUID=1234", "/mnt/archive", "ext4", "defaults,nofail", "0", "0"]) == {
        **VALID, "source": "UUID=1234"}
    with pytest.raises(ValueError):
        mount_config.parse_entry(["UUID=1234", "/mnt/archive"])


def test_discover_imports_only_single_supported_data_records():
    lines = ["UUID=1234 /mnt/archive ext4 defaults,nofail 0 0",
             "UUID=system /boot ext4 defaults 0 0",
             "UUID=one /mnt/duplicate ext4 defaults,nofail 0 0",
             "UUID=two /mnt/duplicate ext4 defaults,nofail 0 0",
             "server:/export /srv/nfs nfs rw,nofail 0 0"]
    result = mount_config.discover(lines)
    assert set(result) == {"/mnt/archive", "/srv/nfs"}
    assert result["/mnt/archive"]["source"] == "UUID=1234"


def test_changes_adds_mount_and_keeps_identical_record_as_noop():
    assert mount_config.changes([], {"/mnt/archive": VALID})["/mnt/archive"].startswith("UUID=1234")
    line = "UUID=1234-abcd\t/mnt/archive\text4\tdefaults,nofail\t0\t0"
    assert not mount_config.changes([line], {"/mnt/archive": VALID})


def test_changes_updates_only_options_and_preserves_reviewed_comment():
    line = "UUID=1234-abcd /mnt/archive ext4 defaults,nofail 0 0 # reviewed"
    desired = {"/mnt/archive": {**VALID, "options": ["ro", "nofail"]}}
    changed = mount_config.changes([line], desired)
    assert changed["/mnt/archive"].endswith("# reviewed")
    assert "ro,nofail" in changed["/mnt/archive"]


@pytest.mark.parametrize("line", [
    "UUID=old /mnt/archive ext4 defaults,nofail 0 0",
    "UUID=1234-abcd /mnt/archive xfs defaults,nofail 0 0",
    "UUID=1234-abcd /mnt/archive ext4 credentials=secret,nofail 0 0",
    "UUID=1234-abcd /mnt/archive ext4 defaults,nofail 0 0 # path\\unsafe",
    "UUID=1234-abcd /mnt/archive ext4 defaults,nofail 0 0 # comment&unsafe",
])
def test_changes_refuses_source_type_or_unsafe_existing_record_replacement(line):
    desired = {"/mnt/archive": {**VALID, "options": ["ro", "nofail"]}}
    with pytest.raises(ValueError):
        mount_config.changes([line], desired)


def test_changes_refuses_duplicate_mountpoint_records():
    lines = ["UUID=one /mnt/archive ext4 defaults,nofail 0 0",
             "UUID=two /mnt/archive ext4 defaults,nofail 0 0"]
    with pytest.raises(ValueError, match="Duplicate mountpoint"):
        mount_config.changes(lines, {"/mnt/archive": VALID})
