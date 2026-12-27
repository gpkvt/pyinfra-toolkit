"""Cover mount configuration malformed input and conservative fstab edge cases."""

import pytest

from helpers import mount_config


VALID = {"source": "UUID=fixture-123", "fstype": "ext4", "options": ["defaults", "nofail"], "dump": 0, "passno": 0}


@pytest.mark.parametrize("path", [None, 5, "", "mnt/archive", "/mnt/../srv/data", "/mnt//archive",
                                  "/mnt/archive/", "/mnt/archive space", "/mnt/archive;bad"])
def test_data_path_rejects_noncanonical_or_nonstring_values(path):
    assert not mount_config.data_path(path)


@pytest.mark.parametrize("source,kind,options", [
    (None, "ext4", ["defaults", "nofail"]),
    (5, "ext4", ["defaults", "nofail"]),
    ("server:/export", "nfs", []),
    ("server:/export", "nfs", ["rw", "nofail"]),
    ("/srv/source", "none", []),
    ("/srv/source", "none", ["bind"]),
    ("UUID=fixture-123", "ext4", ["defaults", "nofail"]),
])
def test_source_valid_rejects_invalid_source_or_unsupported_filesystem(source, kind, options):
    assert not mount_config.source_valid(source, kind, options)


def test_normalize_applies_defaults_and_preserves_explicit_options():
    assert mount_config.normalize({"/mnt/archive": {"source": "UUID=fixture-123", "fstype": "ext4"}}[
        "/mnt/archive"]) == VALID
    entry = {**VALID, "options": ["ro", "noauto"], "dump": 1, "passno": 2}
    assert mount_config.normalize({"/srv/data": entry})["/srv/data"] == entry


@pytest.mark.parametrize("entry", [
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": None},
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": "defaults,nofail"},
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": [1, "nofail"]},
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": ["defaults", "nofail"], "dump": "0"},
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": ["defaults", "nofail"], "passno": False},
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": ["token=fixture-secret", "nofail"]},
    {"source": "UUID=fixture-123", "fstype": "ext4", "options": ["defaults", "nofail"], "source_extra": "ignored"},
])
def test_normalize_rejects_wrong_option_types_secrets_and_extra_fields(entry):
    with pytest.raises(ValueError):
        mount_config.normalize({"/mnt/archive": entry})


def test_entries_ignores_comments_and_short_records_without_mountpoint():
    assert mount_config.entries(["# UUID=ignored /mnt/no ext4 defaults 0 0", "short",
                                 "UUID=fixture-123 /mnt/archive ext4 defaults,nofail 0 0"]) == {
        "/mnt/archive": [("UUID=fixture-123 /mnt/archive ext4 defaults,nofail 0 0",
                          ["UUID=fixture-123", "/mnt/archive", "ext4", "defaults,nofail", "0", "0"])]}


@pytest.mark.parametrize("fields", [
    ["UUID=fixture-123", "/mnt/archive", "ext4", "defaults,nofail", "bad", "0"],
    ["UUID=fixture-123", "/mnt/archive", "ext4", "defaults,nofail", "0", "bad"],
    ["UUID=fixture-123", "/boot", "ext4", "defaults,nofail", "0", "0"],
    ["server:/export", "/mnt/archive", "nfs", "rw", "0", "0"],
])
def test_parse_entry_rejects_bad_numeric_fields_or_unsafe_records(fields):
    with pytest.raises(ValueError):
        mount_config.parse_entry(fields)


def test_discover_skips_unsupported_and_sensitive_entries_but_keeps_valid_records():
    lines = ["UUID=fixture-123 /mnt/archive ext4 defaults,nofail 0 0",
             "server:/export /mnt/nfs nfs rw 0 0",
             "UUID=fixture-123 /mnt/secret ext4 credentials=/root/secret,nofail 0 0",
             "UUID=fixture-123 /boot ext4 defaults,nofail 0 0",
             "UUID=fixture-123 /mnt/archive ext4 defaults,nofail 0 0"]
    result = mount_config.discover(lines)
    assert set(result) == {"/mnt/archive"}


def test_changes_noop_for_empty_desired_and_rejects_sensitive_existing_record():
    assert mount_config.changes([], {}) == {}
    line = "UUID=fixture-123 /mnt/archive ext4 credentials=/root/secret,nofail 0 0"
    desired = {"/mnt/archive": {**VALID, "options": ["ro", "nofail"]}}
    with pytest.raises(ValueError, match="sensitive"):
        mount_config.changes([line], desired)


def test_changes_refuses_existing_source_or_filesystem_replacement():
    for line in ["UUID=other /mnt/archive ext4 defaults,nofail 0 0",
                 "UUID=fixture-123 /mnt/archive xfs defaults,nofail 0 0"]:
        with pytest.raises(ValueError, match="Refusing to replace"):
            mount_config.changes([line], {"/mnt/archive": VALID})
