"""Validate crypttab planning on temporary files without block device access."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from helpers import crypttab_config as crypt
from sync_inventory import assignment

UUID = "11111111-2222-3333-4444-555555555555"
SETTINGS = {"archive": {"uuid": UUID}}
LINE = f"archive\tUUID={UUID}\tnone\tluks,noauto,nofail\n"


def probe(uuid):
    assert uuid == UUID
    return [{"path": "/dev/synthetic", "type": "part", "mountpoints": [None]}]


def no_key(path):
    assert path == "none"


def test_preview_apply_noop(tmp_path):
    path = tmp_path / "crypttab"
    original = "# existing\nother UUID=other none luks\n"
    path.write_text(original, encoding="utf-8")
    path.chmod(0o640)
    assert crypt.reconcile(path, SETTINGS, {}, probe=probe, key_check=no_key)
    assert path.read_text() == original
    assert crypt.reconcile(path, SETTINGS, {}, apply=True, probe=probe, key_check=no_key)
    assert path.read_text() == original + LINE
    assert path.stat().st_mode & 0o777 == 0o640
    before = path.stat().st_mtime_ns
    assert not crypt.reconcile(path, SETTINGS, {}, apply=True, probe=probe, key_check=no_key)
    assert path.stat().st_mtime_ns == before


@pytest.mark.parametrize("original", [
    f"archive UUID={UUID} none luks\n",
    f"other UUID={UUID} none luks,noauto,nofail\n",
    LINE + LINE,
])
def test_existing_conflicts_refused(tmp_path, original):
    path = tmp_path / "crypttab"
    path.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        crypt.reconcile(path, SETTINGS, {}, apply=True, probe=probe, key_check=no_key)
    assert path.read_text() == original


def test_boot_and_unsafe_path_refused(tmp_path):
    path = tmp_path / "crypttab"
    with pytest.raises(ValueError):
        crypt.reconcile(path, SETTINGS, {}, apply=True,
                        probe=lambda _: [{"type": "part", "mountpoints": ["/"]}], key_check=no_key)
    assert not path.exists()
    victim = tmp_path / "victim"
    victim.write_text("unchanged", encoding="utf-8")
    path.symlink_to(victim)
    with pytest.raises(ValueError):
        crypt.reconcile(path, SETTINGS, {}, apply=True, probe=probe, key_check=no_key)
    assert victim.read_text() == "unchanged"


@pytest.mark.parametrize("entry", [{"uuid": "bad"}, {"uuid": UUID, "options": ["luks"]},
                                  {"uuid": UUID, "keyfile": "/tmp/key"}])
def test_bad_options(entry):
    with pytest.raises(ValueError):
        crypt.normalize({"archive": entry})


def test_vault_key_reference_only():
    desired = crypt.normalize({"archive": {"uuid": UUID, "keyfile": True}})
    assert crypt.key_paths(desired, {"archive": {"keyfile": "/etc/cryptsetup-keys.d/archive.key"}}) == {
        "archive": "/etc/cryptsetup-keys.d/archive.key",
    }
    with pytest.raises(ValueError):
        crypt.key_paths(desired, {"archive": {"keyfile": "/tmp/SYNTHETIC_ABC123"}})


def test_sync_preserves_inventory_and_refuses_keyfiles(tmp_path):
    module = load_module("scripts/sync-mounts.py", "test_crypttab_sync")
    fstab = tmp_path / "fstab"
    fstab.write_text("", encoding="utf-8")
    path = tmp_path / "crypttab"
    path.write_text(LINE, encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(fstab_file=fstab, crypttab_file=path, crypttab_name=["archive"], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, "# keep\n", args)
    assert assignment(updated, "crypttab")[0] == crypt.normalize(SETTINGS)
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
    path.write_text(LINE.replace("\tnone\t", "\t/etc/cryptsetup-keys.d/private.key\t"), encoding="utf-8")
    with pytest.raises(ValueError):
        module.collect(tmp_path, inventory, "", args)


def test_read_only_probe_commands(monkeypatch):
    def read(*args):
        if args == ("cryptsetup", "luksUUID", "/dev/disk/by-uuid/" + UUID):
            return UUID + "\n"
        assert args == ("lsblk", "--json", "--paths", "--output", "PATH,TYPE,MOUNTPOINTS", "/dev/disk/by-uuid/" + UUID)
        return '{"blockdevices":[{"type":"part","mountpoints":[null]}]}'
    monkeypatch.setattr(crypt, "query", read)
    assert crypt.device_nodes(UUID) == [{"type": "part", "mountpoints": [None]}]
