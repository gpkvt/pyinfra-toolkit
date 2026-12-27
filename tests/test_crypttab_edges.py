"""Exercise crypttab parsing and safety boundaries without block-device access."""

from pathlib import Path
from types import SimpleNamespace
import stat
import subprocess

import pytest

from helpers import crypttab_config as crypt


UUID = "11111111-2222-3333-4444-555555555555"
ENTRY = {"archive": {"uuid": UUID}}
RECORD = f"archive UUID={UUID} none luks,noauto,nofail"


@pytest.mark.parametrize("text", [
    "archive UUID=one none luks\narchive UUID=two none luks\n",
    "archive UUID=one none luks extra field\n",
    "archive UUID=one none luks extra\n",
])
def test_fields_rejects_duplicate_or_ambiguous_records(text):
    with pytest.raises(ValueError, match="Ambiguous crypttab records"):
        crypt.fields(text)


def test_fields_ignores_comments_and_blank_lines_and_parse_entry_normalizes():
    assert crypt.fields("# header\n\n" + RECORD + " # trailing comment\n") == {
        "archive": ["archive", "UUID=" + UUID, "none", "luks,noauto,nofail"]}
    assert crypt.parse_entry(["archive", "UUID=" + UUID.upper(), "none", "nofail,luks,noauto"]) == {
        "uuid": UUID, "options": ["luks", "noauto", "nofail"], "keyfile": False}


@pytest.mark.parametrize("record", [
    ["archive", "UUID=" + UUID, "none"],
    ["archive", "/dev/sda", "none", "luks,noauto,nofail"],
    ["archive", "UUID=" + UUID, "/etc/key", "luks,noauto,nofail"],
    ["archive", "UUID=" + UUID, "none", "luks"],
])
def test_parse_entry_rejects_unsupported_activation_or_keyfile(record):
    with pytest.raises(ValueError):
        crypt.parse_entry(record)


def test_key_paths_requires_exact_vault_reference():
    desired = crypt.normalize({"archive": {"uuid": UUID, "keyfile": True}})
    assert crypt.key_paths(desired, {"archive": {"keyfile": "/etc/cryptsetup-keys.d/archive.key"}}) == {
        "archive": "/etc/cryptsetup-keys.d/archive.key"}
    for secrets in ({}, {"archive": {}}, {"archive": {"keyfile": "/tmp/private.key"}},
                    {"archive": {"keyfile": "/etc/cryptsetup-keys.d/archive.key", "password": "secret"}}):
        with pytest.raises(ValueError):
            crypt.key_paths(desired, secrets)
    with pytest.raises(ValueError, match="Invalid crypttab secrets"):
        crypt.key_paths(desired, None)


def test_safe_info_rejects_wrong_owner_permissions_and_hardlinks(tmp_path):
    path = tmp_path / "crypttab"
    path.write_text(RECORD + "\n", encoding="utf-8")
    path.chmod(0o600)
    assert crypt.safe_info(path).st_mode & 0o777 == 0o600
    path.chmod(0o666)
    with pytest.raises(ValueError, match="Unsafe crypttab"):
        crypt.safe_info(path)
    path.chmod(0o600)
    alias = tmp_path / "alias"
    alias.hardlink_to(path)
    with pytest.raises(ValueError, match="Unsafe crypttab"):
        crypt.safe_info(path)


def test_validate_keyfile_checks_parent_and_restrictive_nonempty_file(tmp_path):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    path = keys / "archive.key"
    path.write_bytes(b"synthetic-key-material")
    path.chmod(0o600)
    crypt.validate_keyfile(str(path))
    path.chmod(0o644)
    with pytest.raises(ValueError, match="Unsafe crypttab keyfile permissions"):
        crypt.validate_keyfile(str(path))
    path.chmod(0o600)
    path.write_bytes(b"")
    with pytest.raises(ValueError, match="Unsafe crypttab keyfile permissions"):
        crypt.validate_keyfile(str(path))
    crypt.validate_keyfile("none")


def test_query_uses_fixed_read_only_process_options(monkeypatch):
    calls = []
    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout="metadata\n")
    monkeypatch.setattr(crypt.subprocess, "run", fake_run)
    assert crypt.query("lsblk", "--json") == "metadata\n"
    args, kwargs = calls[0]
    assert args == (("lsblk", "--json"),)
    assert kwargs["check"] is True and kwargs["capture_output"] is True
    assert kwargs["timeout"] == 20 and kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["env"]["LC_ALL"] == "C"


def test_device_nodes_checks_luks_identity_before_tree_discovery(monkeypatch):
    calls = []
    monkeypatch.setattr(crypt, "query", lambda *args: calls.append(args) or UUID.upper() + "\n")
    monkeypatch.setattr(crypt, "discover_nodes", lambda selected: [{"uuid": selected}])
    assert crypt.device_nodes(UUID) == [{"uuid": UUID}]
    assert calls == [("cryptsetup", "luksUUID", "/dev/disk/by-uuid/" + UUID)]
    monkeypatch.setattr(crypt, "query", lambda *_args: "different-uuid")
    with pytest.raises(ValueError, match="not the expected"):
        crypt.device_nodes(UUID)


def test_discover_nodes_rejects_malformed_or_wrong_luks_hierarchy(monkeypatch):
    for payload in ("not json", '{"blockdevices":[]}',
                    '{"blockdevices":[{"fstype":"ext4","uuid":"' + UUID + '"}]}',
                    '{"blockdevices":[{"fstype":"crypto_LUKS","uuid":"wrong"}]}',
                    '{"blockdevices":[{"fstype":"crypto_LUKS","uuid":"' + UUID + '"},{"fstype":"crypto_LUKS","uuid":"' + UUID + '"}]}'):
        monkeypatch.setattr(crypt, "query", lambda *_args, payload=payload: payload)
        with pytest.raises((ValueError, KeyError)):
            crypt.discover_nodes(UUID)


def test_block_identity_validates_alias_and_block_device_type(monkeypatch):
    assert crypt.block_identity("mapper-name") is None
    with pytest.raises(ValueError, match="Unsupported crypttab device identifier"):
        crypt.block_identity("UUID=../escape")
    monkeypatch.setattr(Path, "stat", lambda _self: SimpleNamespace(st_mode=stat.S_IFBLK | 0o600, st_rdev=42))
    assert crypt.block_identity("UUID=" + UUID) == 42
    monkeypatch.setattr(Path, "stat", lambda _self: SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_rdev=42))
    with pytest.raises(ValueError, match="not a block device"):
        crypt.block_identity("/dev/synthetic")


def test_same_mapping_compares_mapper_aliases_and_block_identity(monkeypatch):
    assert crypt.same_mapping("/dev/mapper/archive", "archive")
    assert not crypt.same_mapping(None, "archive")
    monkeypatch.setattr(crypt, "block_identity", lambda path: 42 if path in {
        "/dev/disk/by-uuid/" + UUID, "/dev/mapper/archive"} else None)
    assert crypt.same_mapping("/dev/disk/by-uuid/" + UUID, "archive")


def test_check_nodes_validates_mountpoint_shapes_and_existing_mapping():
    crypt.check_nodes([{"mountpoints": ["/mnt/archive"], "type": "part"}], "archive", False)
    crypt.check_nodes([{"mountpoints": [None], "type": "crypt", "path": "/dev/mapper/archive"}],
                      "archive", True)
    with pytest.raises(ValueError, match="Cannot verify LUKS mountpoints"):
        crypt.check_nodes([{"mountpoints": None}], "archive", False)
    with pytest.raises(ValueError, match="boot, system or swap"):
        crypt.check_nodes([{"mountpoints": ["/home"]}], "archive", False)
    with pytest.raises(ValueError, match="manual review"):
        crypt.check_nodes([{"mountpoints": [None], "type": "crypt", "path": "/dev/mapper/other"}],
                          "archive", True)


def test_plan_accepts_exact_existing_record_without_rewriting():
    hooks = crypt.CrypttabHooks(probe=lambda _uuid: [{"mountpoints": [None], "type": "part"}],
                                key_check=lambda _key: None, identity=lambda _source: None)
    assert crypt.plan(RECORD + "\n", crypt.normalize(ENTRY), {"archive": "none"}, hooks) == RECORD + "\n"
    assert crypt.plan("# keep\n", {}, {}, hooks) == "# keep\n"


def test_reconcile_empty_settings_and_unsafe_parent_are_noops_or_fail_closed(tmp_path):
    path = tmp_path / "crypttab"
    assert crypt.reconcile(path, {}, {}) is False
    victim = tmp_path / "victim"
    victim.mkdir()
    link = tmp_path / "linked"
    link.symlink_to(victim, target_is_directory=True)
    with pytest.raises(ValueError, match="Unsafe crypttab ancestor"):
        crypt.reconcile(link / "sub" / "crypttab", ENTRY, {})
