"""Verify systemd-boot staging using temporary files, never the real ESP."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment

from helpers import systemd_boot as boot


def layout(tmp_path):
    esp = tmp_path / "esp"
    xboot = tmp_path / "boot"
    (esp / "loader").mkdir(parents=True)
    (xboot / "loader/entries").mkdir(parents=True)
    loader = esp / "loader/loader.conf"
    loader.write_text("# keep\ndefault existing.conf\ntimeout 3\nauto-firmware yes\n", encoding="utf-8")
    entry = xboot / "loader/entries/linux-current.conf"
    entry.write_text("title Linux\nlinux /vmlinuz\ninitrd /initrd.img\noptions root=UUID=private quiet\n", encoding="utf-8")
    return esp, xboot, loader, entry


def test_stages_only_selected_existing_files(tmp_path):
    esp, xboot, loader, entry = layout(tmp_path)
    wanted = {"loader": {"timeout": 5, "editor": False}, "entries": {"linux-current.conf": {"title": "Workstation"}}}
    def probe():
        return esp, xboot

    before = loader.read_bytes(), entry.read_bytes()
    assert boot.reconcile(wanted, probe=probe)
    assert (loader.read_bytes(), entry.read_bytes()) == before
    assert boot.reconcile(wanted, apply=True, probe=probe)
    assert loader.read_text() == "# keep\ndefault existing.conf\ntimeout 5\nauto-firmware yes\neditor no\n"
    assert entry.read_text() == "title Workstation\nlinux /vmlinuz\ninitrd /initrd.img\noptions root=UUID=private quiet\n"
    stamps = loader.stat().st_mtime_ns, entry.stat().st_mtime_ns
    assert not boot.reconcile(wanted, apply=True, probe=probe)
    assert (loader.stat().st_mtime_ns, entry.stat().st_mtime_ns) == stamps


@pytest.mark.parametrize("settings", [{"loader": {"timeout": 0}}, {"loader": {"default": "other"}},
                                     {"loader": {"editor": True}}, {"entries": {"linux+3.conf": {"title": "Linux"}}},
                                     {"entries": {"../x.conf": {"title": "Linux"}}}])
def test_unsafe_policy_refused(settings):
    with pytest.raises(ValueError):
        boot.normalize(settings)


def test_ambiguous_entry_preflight(tmp_path):
    esp, xboot, loader, entry = layout(tmp_path)
    (esp / "loader/entries").mkdir()
    (esp / "loader/entries" / entry.name).write_bytes(entry.read_bytes())
    original = loader.read_bytes()
    with pytest.raises(ValueError, match="ambiguous"):
        boot.reconcile({"loader": {"timeout": 5}, "entries": {entry.name: {"title": "Other"}}},
                       apply=True, probe=lambda: (esp, xboot))
    assert loader.read_bytes() == original


def test_missing_or_symlinked_loader_refused(tmp_path):
    esp, xboot, loader, entry = layout(tmp_path)
    loader.unlink()
    with pytest.raises(FileNotFoundError):
        boot.reconcile({"loader": {"timeout": 5}}, apply=True, probe=lambda: (esp, xboot))
    loader.symlink_to(entry)
    before = entry.read_bytes()
    with pytest.raises(ValueError):
        boot.reconcile({"loader": {"timeout": 5}}, apply=True, probe=lambda: (esp, xboot))
    assert entry.read_bytes() == before


def test_discovery_preserves_declared_settings(tmp_path):
    _, _, loader, _ = layout(tmp_path)
    module = load_module("scripts/sync-systemd.py", "test_boot_sync")
    args = SimpleNamespace(boot_loader_file=loader, verbose=False, diff=True)
    inventory = tmp_path / "inventory.py"
    source = "systemd_boot = {'loader': {'editor': False}}\n"
    updated = module.collect_boot(tmp_path, inventory, source, args)
    assert assignment(updated, "systemd_boot")[0] == {"loader": {"timeout": 3, "editor": False}}
    assert "existing.conf" not in updated
    assert module.collect_boot(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


def test_boot_paths_require_visible_mounts(tmp_path, monkeypatch):
    esp, xboot, _, _ = layout(tmp_path)
    original_is_dir = Path.is_dir

    def is_dir(path):
        return path == Path("/sys/firmware/efi") or original_is_dir(path)

    def query(*args):
        return {("bootctl", "--quiet", "is-installed"): "",
                ("bootctl", "--print-esp-path"): str(esp),
                ("bootctl", "--print-boot-path"): str(xboot)}[args]

    monkeypatch.setattr(Path, "is_dir", is_dir)
    monkeypatch.setattr(boot, "query", query)
    monkeypatch.setattr(Path, "is_mount", lambda path: path == esp)
    with pytest.raises(ValueError, match="independently mounted"):
        boot.boot_paths()
    monkeypatch.setattr(Path, "is_mount", lambda path: path in {esp, xboot})
    assert boot.boot_paths() == (esp, xboot)


def test_missing_entry_refused_without_writing_loader(tmp_path):
    esp, xboot, loader, entry = layout(tmp_path)
    entry.unlink()
    before = loader.read_bytes()
    with pytest.raises(FileNotFoundError):
        boot.reconcile({"loader": {"timeout": 5}, "entries": {entry.name: {"title": "Linux"}}},
                       apply=True, probe=lambda: (esp, xboot))
    assert loader.read_bytes() == before
