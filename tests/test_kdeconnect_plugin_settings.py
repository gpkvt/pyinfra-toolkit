"""Test KDE Connect's separate QSettings plugin files without devices."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment

from helpers import kdeconnect_preferences as kde
from helpers.portable_preferences import normalize, reconcile

DEVICE = "0123456789abcdef0123456789abcdef"
CLIPBOARD = "kdeconnect_clipboard"
NOTIFICATIONS = "kdeconnect_sendnotifications"


def paired(tmp_path):
    root = tmp_path / "kdeconnect"
    (root / DEVICE).mkdir(parents=True)
    (root / "trusted_devices").write_text(f"[{DEVICE}]\ncertificate=SYNTHETIC_ABC123\n", encoding="utf-8")
    return root


def test_plugin_options_preserve_private_data(tmp_path):
    root = paired(tmp_path)
    path = root / DEVICE / CLIPBOARD / "config"
    path.parent.mkdir()
    path.write_text("[General]\nautoShare=true\nsendUnknown=true\n[Other]\nsecret=SYNTHETIC_ABC123\n", encoding="utf-8")
    path.chmod(0o600)
    wanted = {DEVICE: {CLIPBOARD: {"autoShare": False, "sendPassword": False},
                       NOTIFICATIONS: {"generalUrgency": 1}}}
    original = path.read_bytes()
    trust = (root / "trusted_devices").read_bytes()
    assert reconcile(root, "kdeconnect_plugin_settings", wanted)
    assert path.read_bytes() == original
    assert not (root / DEVICE / NOTIFICATIONS).exists()
    assert reconcile(root, "kdeconnect_plugin_settings", wanted, apply=True)
    assert kde.discover(CLIPBOARD, path.read_text()) == wanted[DEVICE][CLIPBOARD]
    assert kde.discover(NOTIFICATIONS, (root / DEVICE / NOTIFICATIONS / "config").read_text()) == wanted[DEVICE][NOTIFICATIONS]
    assert "secret=SYNTHETIC_ABC123" in path.read_text()
    assert "sendUnknown=true" in path.read_text()
    assert (root / "trusted_devices").read_bytes() == trust
    before = path.stat().st_mtime_ns
    assert not reconcile(root, "kdeconnect_plugin_settings", wanted, apply=True)
    assert path.stat().st_mtime_ns == before


def test_untrusted_or_unsafe_paths_refused(tmp_path):
    root = paired(tmp_path)
    path = root / DEVICE / CLIPBOARD
    victim = tmp_path / "victim"
    victim.mkdir()
    path.symlink_to(victim, target_is_directory=True)
    wanted = {DEVICE: {CLIPBOARD: {"autoShare": False}}}
    with pytest.raises(ValueError):
        reconcile(root, "kdeconnect_plugin_settings", wanted, apply=True)
    assert not list(victim.iterdir())
    path.unlink()
    (root / "trusted_devices").write_text("[other]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="paired"):
        reconcile(root, "kdeconnect_plugin_settings", wanted, apply=True)
    assert not path.exists()


@pytest.mark.parametrize("text", ["[General][$i]\nautoShare=true\n", "[General]\nautoShare[$i]=true\n",
                                 "[General]\nautoShare=true\nautoShare=false\n"])
def test_qualified_or_duplicate_settings_refused(text):
    with pytest.raises(ValueError):
        kde.discover(CLIPBOARD, text)


@pytest.mark.parametrize("settings", [{"autoShare": 1}, {"unknown": False}, {"maxClipboardFileSizeMB": -1}])
def test_bad_options(settings):
    with pytest.raises(ValueError):
        normalize({"kdeconnect_plugin_settings": {DEVICE: {CLIPBOARD: settings}}})


def test_sync_multiple_plugin_files(tmp_path):
    root = paired(tmp_path)
    first, second = [root / DEVICE / plugin / "config" for plugin in (CLIPBOARD, NOTIFICATIONS)]
    for path, content in ((first, "[General]\nautoShare=false\nsecret=SYNTHETIC_ABC123\n"),
                          (second, "[General]\ngeneralUrgency=1\n")):
        path.parent.mkdir()
        path.write_text(content, encoding="utf-8")
    module = load_module("scripts/sync-preferences.py", "plugin_setting_sync")
    args = SimpleNamespace(preference_file=[("kdeconnect_plugin_settings", str(path)) for path in (first, second)],
                           verbose=False, diff=True)
    inventory = tmp_path / "inventory.py"
    source = f"portable_preferences = {{'kdeconnect_plugin_settings': {{'{DEVICE}': {{'{CLIPBOARD}': {{'autoShare': True}}}}}}}}\n"
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "portable_preferences")[0] == {"kdeconnect_plugin_settings": {
        DEVICE: {CLIPBOARD: {"autoShare": True}, NOTIFICATIONS: {"generalUrgency": 1}},
    }}
    assert "SYNTHETIC_ABC123" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
