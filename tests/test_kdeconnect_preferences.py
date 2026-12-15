"""Verify KDE Connect preferences without contacting or pairing devices."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.portable_preferences import desired_text, normalize, selected_preferences, reconcile, discover_kde_plugins


def test_kdeconnect_preserves_unrelated_configuration():
    original = "[General]\nname=Old\nkeyAlgorithm=RSA\ncustomDevices=192.0.2.1\n[Other]\nkeep=yes\n"
    wanted = {"General.name": "Workstation", "General.customDevices": "192.0.2.10, 192.0.2.11"}
    updated = desired_text("kdeconnect", original, wanted)
    assert "keyAlgorithm=RSA\n" in updated
    assert "[Other]\nkeep=yes\n" in updated
    assert selected_preferences("kdeconnect", updated) == wanted
    assert desired_text("kdeconnect", updated, wanted) == updated


@pytest.mark.parametrize("options", [{"General.keyAlgorithm": "EC"}, {"General.name": "test\nkey=bad"},
                                      {"General.customDevices": "https://example.test"}, {"General.customDevices": "@Invalid()"}])
def test_invalid_kdeconnect_settings(options):
    with pytest.raises(ValueError):
        normalize({"kdeconnect": options})


DEVICE = "0123456789abcdef0123456789abcdef"


def test_kde_plugin_reconciliation_preserves_pairing(tmp_path):
    root = tmp_path / "kdeconnect"
    directory = root / DEVICE
    directory.mkdir(parents=True)
    trusted = root / "trusted_devices"
    trusted.write_text(f"[{DEVICE}]\ncertificate=SYNTHETIC_ABC123\n", encoding="utf-8")
    config = directory / "config"
    config.write_text("[Plugins]\nkdeconnect_clipboardEnabled=true\nkdeconnect_runcommandEnabled=false\n"
                      "[Other]\nkeep=yes\n", encoding="utf-8")
    config.chmod(0o600)
    wanted = {DEVICE: {"kdeconnect_clipboard": False, "kdeconnect_battery": True}}
    before = config.read_bytes(), trusted.read_bytes()
    assert reconcile(root, "kdeconnect_plugins", wanted)
    assert (config.read_bytes(), trusted.read_bytes()) == before
    assert reconcile(root, "kdeconnect_plugins", wanted, apply=True)
    current = config.read_text(encoding="utf-8")
    assert discover_kde_plugins(current) == wanted[DEVICE]
    assert "kdeconnect_runcommandEnabled=false\n" in current and "[Other]\nkeep=yes\n" in current
    assert trusted.read_bytes() == before[1]
    assert config.stat().st_mode & 0o777 == 0o600
    before_time = config.stat().st_mtime_ns
    assert not reconcile(root, "kdeconnect_plugins", wanted, apply=True)
    assert config.stat().st_mtime_ns == before_time


def test_kde_plugin_creation_requires_pairing(tmp_path):
    root = tmp_path / "kdeconnect"
    directory = root / DEVICE
    directory.mkdir(parents=True)
    trusted = root / "trusted_devices"
    trusted.write_text("[other]\ncertificate=SYNTHETIC_ABC123\n", encoding="utf-8")
    wanted = {DEVICE: {"kdeconnect_ping": True}}
    with pytest.raises(ValueError, match="paired"):
        reconcile(root, "kdeconnect_plugins", wanted, apply=True)
    assert not (directory / "config").exists()
    trusted.write_text(f"[{DEVICE}]\ncertificate=SYNTHETIC_ABC123\n", encoding="utf-8")
    assert reconcile(root, "kdeconnect_plugins", wanted, apply=True)
    assert (directory / "config").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("options", [{"../other": {"kdeconnect_ping": True}}, {DEVICE: {"kdeconnect_runcommand": True}},
                                    {DEVICE: {"kdeconnect_ping": "true"}}])
def test_invalid_kde_plugin_preferences(options):
    with pytest.raises(ValueError):
        normalize({"kdeconnect_plugins": options})


def test_kde_plugin_sync_is_additive(tmp_path):
    module = load_module("scripts/sync-preferences.py", "kde_plugins_collector")
    config = tmp_path / DEVICE / "config"
    config.parent.mkdir()
    config.write_text("[Plugins]\nkdeconnect_clipboardEnabled=true\nkdeconnect_pingEnabled=true\n"
                      "kdeconnect_runcommandEnabled=true\n[Other]\nsecret=SYNTHETIC_ABC123\n", encoding="utf-8")
    source = f"portable_preferences = {{'kdeconnect_plugins': {{'{DEVICE}': {{'kdeconnect_clipboard': False}}}}}}\n"
    args = SimpleNamespace(preference_file=[("kdeconnect_plugins", str(config))], verbose=False, diff=True)
    inventory = tmp_path / "inventory.py"
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "portable_preferences")[0] == {
        "kdeconnect_plugins": {DEVICE: {"kdeconnect_clipboard": False, "kdeconnect_ping": True}},
    }
    assert "SYNTHETIC_ABC123" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


@pytest.mark.parametrize("text", ["[Plugins][$i]\nkdeconnect_pingEnabled=false\n",
                                  "[Plugins]\nkdeconnect_pingEnabled[$i]=false\n"])
def test_kde_qualified_plugin_directives_require_review(text):
    with pytest.raises(ValueError, match="manual review"):
        discover_kde_plugins(text)
    with pytest.raises(ValueError, match="manual review"):
        desired_text("kdeconnect_device", text, {"kdeconnect_ping": True})


@pytest.mark.parametrize("header", ["[Other Section]", "[Other][Nested]"])
def test_kde_ambiguous_group_boundaries_are_refused(header):
    value = f"[Plugins]\nkdeconnect_pingEnabled=true\n{header}\nkdeconnect_pingEnabled=false\n"
    with pytest.raises(ValueError, match="group header"):
        discover_kde_plugins(value)
