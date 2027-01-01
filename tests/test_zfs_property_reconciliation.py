"""Verify exact property comparison and creation-time properties with a synthetic ZFS."""

import pytest

from helpers import zfs_manager as zfs

UNITS = "BKMGTPE"
SIZES = {"quota", "refquota", "recordsize", "volblocksize"}


def parse(value):
    """Interpret the synthetic size inputs used by these tests."""
    number = value.upper().removesuffix("IB") if value.upper().endswith("IB") else value.upper()
    unit = number[-1] if number[-1] in UNITS else "B"
    return int(float(number.rstrip(UNITS)) * 1024 ** UNITS.index(unit))


def display(number):
    """Round a byte count like normal, non-exact ZFS output."""
    unit = 0
    while number >= 1024 and unit < len(UNITS) - 1:
        number, unit = number / 1024, unit + 1
    text = str(int(number)) if number == int(number) else f"{number:.2f}"
    return text + UNITS[unit]


class FakeZfs:
    """Minimal stateful ZFS: rounded display, exact -p output, creation-only properties."""

    def __init__(self, **datasets):
        self.datasets = {name.replace("__", "/"): values for name, values in datasets.items()}
        self.commands = []

    def store(self, name, assignment):
        """Store sizes as bytes and everything else as text."""
        prop, value = assignment.split("=", 1)
        if prop in {"quota", "refquota"} and value == "0":
            raise RuntimeError("use 'none' to disable quota/refquota")
        self.datasets[name][prop] = (0 if value == "none" else parse(value)) if prop in SIZES else value

    def run(self, args, check=False):
        """Handle only the commands the manager is expected to use."""
        assert check == (args[1] == "get")
        self.commands.append(args)
        action, name = args[1], args[-1]
        if action == "list":
            return "\n".join(self.datasets) if "snapshot" not in args else ""
        if action == "get":
            value = self.datasets[name].get(args[-2], "default")
            if not isinstance(value, int):
                return value
            return str(value) if "-p" in args else display(value) if value else "none"
        if action == "create":
            self.datasets[name] = {"volblocksize": 8192} if "-V" in args else {}
            try:
                for index, argument in enumerate(args):
                    if argument == "-o":
                        self.store(name, args[index + 1])
            except RuntimeError:
                del self.datasets[name]
                raise
            return ""
        assert action == "set", args
        if args[2].startswith("volblocksize="):
            raise RuntimeError("volblocksize cannot be changed after creation")
        self.store(name, args[2])
        return ""

    @property
    def changes(self):
        """Return every command that would modify ZFS."""
        return [args for args in self.commands if args[1] not in {"list", "get"}]


@pytest.fixture(name="install")
def fixture_install(monkeypatch):
    """Use one fake instance for all manager commands."""
    def install(**datasets):
        fake = FakeZfs(**datasets)
        monkeypatch.setattr(zfs, "run", fake.run)
        return fake
    return install


def dataset(**options):
    """Declare one dataset on an externally managed pool."""
    return {"datasets": {"tank/data": {"existing_pool": True, **options}}}


@pytest.mark.parametrize(("value", "expected"), [
    ("0", 0), ("4096", 4096), ("512B", 512), ("128k", 131072), ("16K", 16384), ("1M", 1048576),
    ("1T", 2 ** 40), ("1TB", 2 ** 40), ("1TiB", 2 ** 40), ("1024G", 2 ** 40),
    ("1.5T", 3 * 2 ** 39), (".5G", 2 ** 29), ("1.", 1),
    ("none", None), ("on", None), ("", None), ("zstd-3", None), ("-1", None), ("1 G", None),
    ("1BB", None), ("1BiB", None), ("1X", None), ("1e3", None), ("\u0661G", None), ("1G\n", None), ("1\u212a", None),
])
def test_size_parsing_follows_zfs_input_rules(value, expected):
    assert zfs.size_bytes(value) == expected


@pytest.mark.parametrize(("prop", "value"), [
    ("quota", "1.5T"), ("quota", "1024G"), ("quota", "1TiB"), ("quota", 1649267441664),
    ("quota", "1.1T"), ("quota", "none"),
    ("recordsize", "128k"), ("recordsize", 131072), ("compression", "zstd"), ("atime", False),
])
def test_property_is_set_once_and_then_reported_as_current(install, prop, value):
    fake = install(tank__data={})
    config = dataset(properties={prop: value})
    zfs.apply(config)
    assert len(fake.changes) == 1
    assert not zfs.state(config)
    zfs.apply(config)
    assert len(fake.changes) == 1


def test_differences_hidden_by_rounded_output_are_reconciled(install):
    fake = install(tank__data={"quota": 3 * 2 ** 39 + 2 ** 20})
    assert display(fake.datasets["tank/data"]["quota"]) == "1.50T"
    config = dataset(properties={"quota": "1.50T"})
    assert zfs.state(config) == [("dataset-property", "tank/data", "quota")]
    zfs.apply(config)
    assert fake.datasets["tank/data"]["quota"] == 3 * 2 ** 39


def test_zero_quota_matches_an_unset_quota_but_cannot_be_applied(install):
    fake = install(tank__data={"quota": 0})
    assert not zfs.state(dataset(properties={"quota": 0}))
    fake.datasets["tank/data"]["quota"] = 1024
    with pytest.raises(RuntimeError, match="use 'none'"):
        zfs.apply(dataset(properties={"quota": 0}))
    assert fake.datasets["tank/data"]["quota"] == 1024
    del fake.datasets["tank/data"]
    with pytest.raises(RuntimeError, match="use 'none'"):
        zfs.apply(dataset(create=True, properties={"quota": 0}))
    assert not fake.datasets


def test_user_properties_are_compared_as_text(install):
    fake = install(tank__data={"example:size": "1024"})
    zfs.apply(dataset(properties={"example:size": "1K"}))
    assert fake.changes == [["zfs", "set", "example:size=1K", "tank/data"]]
    assert not any("-p" in args for args in fake.commands)


def test_numeric_value_replaces_an_unset_or_textual_value(install):
    install(tank__data={"copies": "default"})
    assert zfs.property_changes("dataset", "tank/data", {"copies": 2}) == {"copies": "2"}


def test_exact_lookup_failure_is_not_treated_as_current(monkeypatch):
    monkeypatch.setattr(zfs, "run", lambda *_args, **_kwargs: None)
    with pytest.raises(RuntimeError, match="Cannot read ZFS pool property 'quota'"):
        zfs.property_changes("pool", "tank", {"quota": "1.5T"})


def test_pool_properties_use_exact_output(monkeypatch):
    commands = []
    monkeypatch.setattr(zfs, "run", lambda args, check=False: commands.append(args) or "1099511627776")
    assert not zfs.property_changes("pool", "tank", {"dedup_table_quota": "1T"})
    assert commands == [["zpool", "get", "-H", "-p", "-o", "value", "dedup_table_quota", "tank"]]


def test_volume_block_size_is_selected_at_creation(install):
    fake = install()
    config = dataset(create=True, type="volume", volsize="100G", sparse=True,
                     properties={"volblocksize": "16K", "compression": "lz4"})
    zfs.apply(config)
    assert fake.datasets["tank/data"] == {"volblocksize": 16384, "compression": "lz4"}
    assert [args[1] for args in fake.changes] == ["create"]
    assert not zfs.state(config)


def test_filesystem_creation_only_properties_are_passed_to_create(install):
    fake = install()
    zfs.apply(dataset(create=True, properties={"casesensitivity": "insensitive", "atime": False}))
    assert fake.changes == [["zfs", "create", "-p", "-o", "casesensitivity=insensitive",
                             "-o", "atime=off", "tank/data"]]


def test_volume_size_is_passed_to_create_only_once(install):
    fake = install()
    zfs.apply(dataset(create=True, type="volume", volsize="1G", properties={"volsize": "1G"}))
    assert fake.changes[0] == ["zfs", "create", "-p", "-V", "1G", "tank/data"]


def test_changed_block_size_on_an_existing_volume_fails_without_recreating_it(install):
    fake = install(tank__data={"volblocksize": 8192})
    config = dataset(create=True, type="volume", volsize="1G", properties={"volblocksize": "16K"})
    with pytest.raises(RuntimeError, match="cannot be changed after creation"):
        zfs.apply(config)
    assert [args[1] for args in fake.changes] == ["set"]
    assert fake.datasets["tank/data"] == {"volblocksize": 8192}
