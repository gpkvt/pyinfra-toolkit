"""Verify automatic saved preference discovery against isolated filesystem and bus fixtures."""

from types import SimpleNamespace
from pathlib import Path

import pytest

from conftest import load_module
import preference_discovery as discovery
import sync_common
import sync_inventory
from helpers import portable_preferences as prefs


def saved(root, relative, text):
    """Create one ordinary fixture source."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture(name="layout")
def fixture_layout(tmp_path):
    """Never read the real home, /etc or bus during tests."""
    home, etc = tmp_path / "home", tmp_path / "etc"
    home.mkdir()
    etc.mkdir()
    return home, etc


def options(**kwargs):
    """Default discovery options with no interactive output."""
    return SimpleNamespace(verbose=False, diff=True, **kwargs)


def test_all_safe_families_and_sensitive_exclusions(layout, monkeypatch, capsys):
    home, etc = layout
    wanted = {
        "pipewire": {"default.clock.rate": 48000, "default.clock.quantum": 1024},
        "wireplumber": {"bluetooth.autoswitch-to-headset-profile": False},
        "fontconfig": {"hinting": True, "monospace": ["DejaVu Sans Mono"]},
        "gtk3": {"Settings.gtk-font-name": "Noto Sans 11"},
        "gtk4": {"Settings.gtk-cursor-theme-size": 24},
        "mc": {"Midnight-Commander.editor_tab_spacing": 4},
    }
    saved(etc, "pipewire/pipewire.conf.d/20-clock.conf", prefs.render("pipewire", {"default.clock.rate": 48000}))
    saved(home, ".config/pipewire/pipewire.conf.d/30-quantum.conf", prefs.render("pipewire", {"default.clock.quantum": 1024}))
    saved(home, ".config/wireplumber/wireplumber.conf.d/10-audio.conf", prefs.render("wireplumber", wanted["wireplumber"]))
    saved(etc, "fonts/conf.d/90-local.conf", prefs.render("fontconfig", {"hinting": True}))
    saved(home, ".config/fontconfig/fonts.conf", prefs.render("fontconfig", {"monospace": ["DejaVu Sans Mono"]}))
    saved(home, ".config/gtk-3.0/settings.ini", "[Settings]\ngtk-font-name=Noto Sans 11\n")
    saved(home, ".config/gtk-4.0/settings.ini", "[Settings]\ngtk-cursor-theme-size=24\n")
    saved(home, ".config/mc/ini", "[Midnight-Commander]\neditor_tab_spacing=4\n")
    saved(home, ".config/rclone/rclone.conf", "[private]\ntype=sftp\nhost=example.org\npass=fixture-secret\n")
    saved(home, ".config/kdeconnect/config", "[General]\nname=Test\n")
    saved(etc, "ssh/sshd_config", "Port 2222\n")
    monkeypatch.setattr(prefs, "bluez_objects", lambda: pytest.fail("No default bus query"))
    assert discovery.discover_safe(options(), set(), home, etc) == wanted
    assert "close Midnight Commander" in capsys.readouterr().err
    assert discovery.discover_safe(options(preference_family=["gtk3", "mc"],
                                           exclude_preference_family=["mc"]), set(), home, etc) == {"gtk3": wanted["gtk3"]}
    assert discovery.discover_safe(options(preference_family=["gtk3"]), {"gtk3"}, home, etc) == {}


def test_conflicting_fragments_and_unsafe_sources_skip_only_family(layout, capsys):
    home, etc = layout
    source = saved(etc, "pipewire/pipewire.conf.d/10-clock.conf", prefs.render("pipewire", {"default.clock.rate": 48000}))
    saved(home, ".config/pipewire/pipewire.conf.d/20-clock.conf", prefs.render("pipewire", {"default.clock.rate": 44100}))
    saved(home, ".config/gtk-4.0/settings.ini", "[Settings]\ngtk-cursor-theme-size=24\n")
    link = home / ".config/gtk-3.0/settings.ini"
    link.parent.mkdir(parents=True)
    link.symlink_to(source)
    result = discovery.discover_safe(options(), set(), home, etc)
    assert result == {"gtk4": {"Settings.gtk-cursor-theme-size": 24}}
    captured = capsys.readouterr()
    assert "Warning: pipewire:" in captured.err and "Warning: gtk3:" in captured.err
    assert "Warning: gtk4:" not in captured.err
    assert "entire automatic family skipped" in captured.err
    assert source.read_text(encoding="utf-8") == prefs.render("pipewire", {"default.clock.rate": 48000})


@pytest.mark.parametrize("family,text", [
    ("pipewire", "context.properties = {\n nested = {\n default.clock.rate = 48000\n }\n}\n"),
    ("pipewire", "context.properties = {\n default.clock.rate = 48000\n"),
    ("fontconfig", '<fontconfig><match target="font"><edit name="hinting" mode="assign"><bool>true</bool></edit>'
                   '<edit name="hinting" mode="assign"><bool>false</bool></edit></match></fontconfig>'),
])
def test_ambiguous_source_syntax_refused(family, text):
    with pytest.raises(ValueError):
        discovery.validate_source(family, text)


def test_default_preview_write_and_repeat(layout, tmp_path, monkeypatch, capsys):
    home, etc = layout
    module = load_module("scripts/sync-preferences.py", "automatic_preference_collector")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    source = "portable_preferences = {'gtk3': {'Settings.gtk-font-name': 'Existing 10'}}\nother = True\n"
    inventory.write_text(source, encoding="utf-8")
    path = saved(home, ".config/gtk-3.0/settings.ini",
                 "[Settings]\ngtk-font-name=Noto Sans 11\ngtk-cursor-theme-size=32\ngtk-modules=fixture-private-7261\n")
    original = path.read_bytes()
    monkeypatch.setattr(module, "discover_safe", lambda args, explicit: discovery.discover_safe(args, explicit, home, etc))
    monkeypatch.setattr(sync_inventory, "repository_root", lambda: tmp_path)
    sync_inventory.run_sync(module.collect, argv=[], options=module.add_options)
    assert inventory.read_text(encoding="utf-8") == source
    captured = capsys.readouterr()
    assert "gtk-cursor-theme-size" in captured.out
    assert "not represented in inventory" in captured.err
    assert "fixture-private-7261" not in captured.out + captured.err
    sync_inventory.run_sync(module.collect, argv=["--write"], options=module.add_options)
    updated = inventory.read_text(encoding="utf-8")
    assert sync_inventory.assignment(updated, "portable_preferences")[0] == {
        "gtk3": {"Settings.gtk-font-name": "Existing 10", "Settings.gtk-cursor-theme-size": 32}}
    assert "other = True" in updated and "fixture-private-7261" not in updated
    before = inventory.read_bytes(), inventory.stat().st_mtime_ns
    sync_inventory.run_sync(module.collect, argv=["--write"], options=module.add_options)
    assert (inventory.read_bytes(), inventory.stat().st_mtime_ns) == before
    assert path.read_bytes() == original
    monkeypatch.setattr(module, "discover_safe", lambda *_: pytest.fail("Automatic discovery disabled"))
    sync_inventory.run_sync(module.collect, argv=["--no-discover-preferences"], options=module.add_options)
    sync_inventory.run_sync(module.collect, argv=["--preference-file", "gtk3", str(path)], options=module.add_options)


def test_kdeconnect_opt_in_only_trusted_devices(layout, tmp_path, monkeypatch):
    home, _ = layout
    module = load_module("scripts/sync-preferences.py", "kde_auto_collector")
    trusted, unrelated = "a" * 32, "b" * 32
    registry = saved(home, ".config/kdeconnect/trusted_devices", f"[{trusted}]\ncertificate=fixture-private-8192\n")
    saved(home, ".config/kdeconnect/config", "[General]\nname=Workstation\n")
    saved(home, f".config/kdeconnect/{trusted}/config", "[Plugins]\nkdeconnect_pingEnabled=true\n")
    saved(home, f".config/kdeconnect/{trusted}/kdeconnect_clipboard/config", "[General]\nautoShare=false\nsendPassword=false\n")
    saved(home, f".config/kdeconnect/{unrelated}/config", "[Plugins]\nkdeconnect_pingEnabled=true\n")
    monkeypatch.setattr(Path, "home", lambda: home)
    args = options(preference_file=[], discover_preferences=False, discover_kdeconnect=True)
    inventory = tmp_path / "inventory.py"
    original = registry.read_bytes()
    result = module.collect(tmp_path, inventory, "other = 1\n", args)
    assert sync_inventory.assignment(result, "portable_preferences")[0] == {
        "kdeconnect": {"General.name": "Workstation"},
        "kdeconnect_plugins": {trusted: {"kdeconnect_ping": True}},
        "kdeconnect_plugin_settings": {trusted: {"kdeconnect_clipboard": {"autoShare": False, "sendPassword": False}}},
    }
    assert unrelated not in result and "fixture-private-8192" not in result
    assert registry.read_bytes() == original and not inventory.exists()


def test_bluetooth_opt_in_uses_one_read_only_snapshot(monkeypatch, tmp_path):
    module = load_module("scripts/sync-preferences.py", "bluez_auto_collector")
    adapter, paired, unpaired = "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02", "AA:BB:CC:DD:EE:03"
    adapter_path = "/org/bluez/hci0"
    objects = {adapter_path: {"org.bluez.Adapter1": {"Address": {"type": "s", "data": adapter}}}}
    for address, is_paired in ((paired, True), (unpaired, False)):
        objects[adapter_path + "/dev_" + address.replace(":", "_")] = {"org.bluez.Device1": {
            "Address": {"type": "s", "data": address}, "Adapter": {"type": "o", "data": adapter_path},
            "Paired": {"type": "b", "data": is_paired}, "Alias": {"type": "s", "data": "Keyboard"},
            "Trusted": {"type": "b", "data": False}}}
    calls = []

    def snapshot():
        calls.append(True)
        return objects

    monkeypatch.setattr(prefs, "bluez_objects", snapshot)
    monkeypatch.setattr(prefs, "bluez_call", lambda *_: pytest.fail("Unexpected D-Bus operation"))
    args = options(preference_file=[], discover_preferences=False, discover_bluetooth=True)
    result = module.collect(tmp_path, tmp_path / "inventory.py", "", args)
    assert sync_inventory.assignment(result, "portable_preferences")[0] == {
        "bluetooth_devices": {adapter: {paired: {"Alias": "Keyboard", "Trusted": False}}}}
    assert calls == [True] and unpaired not in result
    objects.clear()
    assert module.collect(tmp_path, tmp_path / "inventory.py", result, args) == result


def test_kde_boolean_privacy_policy_is_not_a_credential(layout, tmp_path, monkeypatch, capsys):
    home, _ = layout
    module = load_module("scripts/sync-preferences.py", "kde_privacy_sync")
    device = "a" * 32
    saved(home, ".config/kdeconnect/trusted_devices", f"[{device}]\ncertificate=fixture-private-8192\n")
    saved(home, f".config/kdeconnect/{device}/kdeconnect_clipboard/config", "[General]\nsendPassword=false\n")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    inventory.write_text("other = True\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(sync_inventory, "repository_root", lambda: tmp_path)
    argv = ["--no-discover-preferences", "--discover-kdeconnect"]
    sync_inventory.run_sync(module.collect, argv=argv, options=module.add_options)
    output = capsys.readouterr()
    assert "sendPassword: False" in output.out and "fixture-private-8192" not in output.out + output.err
    assert inventory.read_text(encoding="utf-8") == "other = True\n"
    sync_inventory.run_sync(module.collect, argv=[*argv, "--write"], options=module.add_options)
    assert sync_inventory.assignment(inventory.read_text(encoding="utf-8"), "portable_preferences")[0] == {
        "kdeconnect_plugin_settings": {device: {"kdeconnect_clipboard": {"sendPassword": False}}}}
    path = ("portable_preferences", "kdeconnect_plugin_settings", device, "kdeconnect_clipboard", "sendPassword")
    assert sync_common.display_value(path, False) == "False"
    assert sync_common.display_value(path, "fixture-secret-8192") == "[redacted]"
    assert sync_common.display_value(("portable_preferences", "sendPassword"), False) == "[redacted]"
    bad = {"kdeconnect_plugin_settings": {device: {"kdeconnect_clipboard": {"sendPassword": "fixture-secret-8192"}}}}
    assert sync_common.sensitive_changes("", f"portable_preferences = {bad!r}")


def test_explicit_family_replaces_auto_source_selection(layout, tmp_path, monkeypatch):
    home, etc = layout
    module = load_module("scripts/sync-preferences.py", "mixed_preference_collector")
    saved(home, ".config/gtk-3.0/settings.ini", "[Settings]\ngtk-font-name=Automatic 10\n")
    saved(home, ".config/gtk-4.0/settings.ini", "[Settings]\ngtk-cursor-theme-size=24\n")
    explicit = saved(tmp_path, "reviewed.ini", "[Settings]\ngtk-font-name=Reviewed 11\n")
    monkeypatch.setattr(module, "discover_safe", lambda args, families: discovery.discover_safe(args, families, home, etc))
    args = options(preference_file=[("gtk3", str(explicit))], discover_preferences=True)
    source = module.collect(tmp_path, tmp_path / "inventory.py", "", args)
    assert sync_inventory.assignment(source, "portable_preferences")[0] == {
        "gtk3": {"Settings.gtk-font-name": "Reviewed 11"}, "gtk4": {"Settings.gtk-cursor-theme-size": 24}}
