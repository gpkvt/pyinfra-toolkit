"""Verify selected portable preference policies and private reconciliation."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.portable_preferences import normalize, render, reconcile, selected_preferences, merge_ini, merge_gpg


DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": [], "systemd_settings": {},
                 "systemd_units": {}, "mounts": {}, "network_profiles": {}})


@pytest.mark.parametrize("family,values", [
    ("pipewire", {"default.clock.rate": 48000, "default.clock.allowed-rates": [44100, 48000]}),
    ("wireplumber", {"bluetooth.autoswitch-to-headset-profile": False}),
    ("sshd", {"PasswordAuthentication": "no", "Port": 2222}),
    ("pam_limits", {"@audio": {"nofile": {"soft": 4096, "hard": 8192}}}),
    ("sddm", {"Theme.Current": "example"}),
    ("fontconfig", {"hinting": True, "monospace": ["DejaVu Sans Mono"]}),
])
def test_render_and_import_roundtrip(family, values):
    assert selected_preferences(family, render(family, values)) == values


@pytest.mark.parametrize("settings", [
    {"sshd": {"PermitRootLogin": "yes"}},
    {"sshd": {"Port": "22\nMatch all"}},
    {"pipewire": {"default.clock.rate": True}},
    {"gpg": {"default-key": "secret"}},
    {"pam_limits": {"*": {"nofile": {"soft": 10, "hard": 1}}}},
    {"fontconfig": {"monospace": ["<unsafe>"]}},
])
def test_invalid_preferences(settings):
    with pytest.raises(ValueError):
        normalize(settings)


def test_existing_merges_preserve_unrelated_values():
    lines = ["# keep", "[General]", "ControllerMode=dual", "Other=synthetic-private-value", "[Policy]", "AutoEnable=true"]
    desired = {"General.ControllerMode": "le", "Policy.AutoEnable": False}
    merged = merge_ini(lines, desired)
    assert merged == ["# keep", "[General]", "ControllerMode=le", "Other=synthetic-private-value", "[Policy]", "AutoEnable=false"]
    assert merge_ini(merged, desired) == merged
    assert merge_gpg(["# keep", "no-comments", "unknown synthetic-private-value"], {"no-comments": False, "keyid-format": "long"}) == [
        "# keep", "unknown synthetic-private-value", "keyid-format long",
    ]


def test_private_reconcile_preview_and_idempotency(tmp_path):
    path = tmp_path / "main.conf"
    path.write_text("[Policy]\nAutoEnable=true\nOther=synthetic-private-value\n", encoding="utf-8")
    original = path.read_bytes()
    path.chmod(0o600)
    assert reconcile(path, "bluetooth", {"Policy.AutoEnable": False})
    assert path.read_bytes() == original
    assert reconcile(path, "bluetooth", {"Policy.AutoEnable": False}, apply=True)
    assert path.read_text(encoding="utf-8") == "[Policy]\nAutoEnable=false\nOther=synthetic-private-value\n"
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.stat().st_mtime_ns
    assert not reconcile(path, "bluetooth", {"Policy.AutoEnable": False}, apply=True)
    assert path.stat().st_mtime_ns == before


def test_conflicting_unmanaged_dropin_refused(tmp_path):
    path = tmp_path / "dropin"
    path.write_text("unmanaged", encoding="utf-8")
    with pytest.raises(ValueError, match="unmanaged"):
        reconcile(path, "sshd", {"PasswordAuthentication": "no"}, apply=True)
    assert path.read_text(encoding="utf-8") == "unmanaged"


@pytest.mark.parametrize("status,expected", [("current", False), ("needed", True)])
def test_deploy_schedules_only_confirmed_drift(pyinfra_task_harness, status, expected):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    def read(command, **kwargs):
        assert "status" in command
        assert kwargs["_sudo"] and kwargs["_sudo_user"] == "tester"
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout=status)
    harness.host.run_shell_command = read
    harness.load("system.py", {**DEFAULTS, "username": "tester", "homedir": "/home/tester",
                 "portable_preferences": {"gpg_agent": {"default-cache-ttl": 600}}})
    assert bool(harness.calls) is expected
    if expected:
        _, _, kwargs = harness.calls[0]
        assert kwargs["_if"]()
        assert kwargs["_sudo_user"] == "tester"
    assert harness.fact_requests == [("FileContents", None)]


def test_import_preserves_declared_and_excludes_unrelated(tmp_path):
    module = load_module("scripts/sync-preferences.py", "portable_preference_collector")
    path = tmp_path / "main.conf"
    path.write_text("[General]\nControllerMode=dual\nOther=synthetic-private-value\n[Policy]\nAutoEnable=false\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    source = "portable_preferences = {'bluetooth': {'General.ControllerMode': 'le'}}\n"
    args = SimpleNamespace(preference_file=[("bluetooth", str(path))], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "portable_preferences")[0] == {"bluetooth": {"General.ControllerMode": "le", "Policy.AutoEnable": False}}
    assert "synthetic-private-value" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


@pytest.mark.parametrize("family", ["gtk3", "gtk4"])
def test_gtk_create_preview_and_noop(tmp_path, family):
    path = tmp_path / "settings.ini"
    options = {"Settings.gtk-font-name": "Noto Sans 11", "Settings.gtk-enable-animations": False}
    assert reconcile(path, family, options)
    assert not path.exists()
    assert reconcile(path, family, options, apply=True)
    assert selected_preferences(family, path.read_text(encoding="utf-8")) == options
    assert path.read_text(encoding="utf-8").startswith("[Settings]\n")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert not reconcile(path, family, options, apply=True)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("raw", ["true", "false", "1", "0"])
def test_gtk_equivalent_boolean_noop(tmp_path, raw):
    path = tmp_path / "settings.ini"
    original = f"# note\n[Settings]\ngtk-enable-animations={raw}\n"
    path.write_text(original, encoding="utf-8")
    before = path.stat().st_mtime_ns
    assert not reconcile(path, "gtk3", {"Settings.gtk-enable-animations": raw in {"true", "1"}}, apply=True)
    assert path.read_text(encoding="utf-8") == original
    assert path.stat().st_mtime_ns == before


def test_gtk_preserves_unrelated_sections_and_permissions(tmp_path):
    path = tmp_path / "settings.ini"
    original = "[Settings]\ngtk-font-name=Old 10\ngtk-modules=synthetic-private-value\n[Other Section]\ngtk-font-name=keep\n"
    path.write_text(original, encoding="utf-8")
    path.chmod(0o600)
    wanted = {"Settings.gtk-font-name": "Noto Sans 11", "Settings.gtk-cursor-theme-size": 24}
    assert reconcile(path, "gtk4", wanted)
    assert path.read_text(encoding="utf-8") == original
    assert reconcile(path, "gtk4", wanted, apply=True)
    updated = path.read_text(encoding="utf-8")
    assert "[Other Section]\ngtk-font-name=keep\n" in updated
    assert "gtk-modules=synthetic-private-value\n" in updated
    assert selected_preferences("gtk4", updated) == wanted
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("options", [
    {"Settings.gtk-modules": "arbitrary-module"}, {"Settings.gtk-font-name": "a\nb"},
    {"Settings.gtk-font-name": "ghp_SYNTHETIC_ABC123"}, {"Settings.gtk-font-name": "trailing "},
    {"Settings.gtk-cursor-theme-size": True}, {"Settings.gtk-cursor-theme-size": 257},
    {"Settings.gtk-enable-animations": 1}, {"Settings.gtk-application-prefer-dark-theme": True},
])
def test_invalid_gtk4_preferences(options):
    with pytest.raises(ValueError) as error:
        normalize({"gtk4": options})
    assert "ghp_SYNTHETIC_ABC123" not in str(error.value)


def test_gtk_duplicate_and_link_refused(tmp_path):
    path = tmp_path / "settings.ini"
    original = "[Settings]\ngtk-font-name=First\ngtk-font-name=Second\n"
    path.write_text(original, encoding="utf-8")
    options = {"Settings.gtk-font-name": "Third"}
    with pytest.raises(ValueError, match="Duplicate"):
        reconcile(path, "gtk3", options, apply=True)
    link = tmp_path / "link.ini"
    link.symlink_to(path)
    with pytest.raises(ValueError, match="Unsafe"):
        reconcile(link, "gtk3", options, apply=True)
    assert path.read_text(encoding="utf-8") == original


def test_gtk_sync_preserves_existing_and_skips_unsupported(tmp_path):
    module = load_module("scripts/sync-preferences.py", "gtk_preference_collector")
    path = tmp_path / "settings.ini"
    path.write_text("[Settings]\ngtk-font-name=Noto Sans 11\ngtk-application-prefer-dark-theme=1\n"
                    "gtk-enable-animations=yes\ngtk-modules=synthetic-private-value\n", encoding="utf-8")
    source = "portable_preferences = {'gtk3': {'Settings.gtk-font-name': 'Existing 10'}}\n"
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(preference_file=[("gtk3", str(path))], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "portable_preferences")[0] == {
        "gtk3": {"Settings.gtk-font-name": "Existing 10", "Settings.gtk-application-prefer-dark-theme": True},
    }
    assert "synthetic-private-value" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


@pytest.mark.parametrize("status", ["needed", "current"])
def test_gtk_deploy_owner_scoped_read_only_preparation(pyinfra_task_harness, status):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    def read(command, **kwargs):
        assert " status gtk4 /home/tester/.config/gtk-4.0/settings.ini" in command
        assert kwargs["_sudo"] and kwargs["_sudo_user"] == "tester"
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout=status)
    harness.host.run_shell_command = read
    harness.load("system.py", {**DEFAULTS, "username": "tester", "homedir": "/home/tester",
                 "portable_preferences": {"gtk4": {"Settings.gtk-cursor-theme-size": 24}}})
    assert bool(harness.calls) is (status == "needed")
    if status == "needed":
        _, _, kwargs = harness.calls[0]
        assert " apply gtk4 /home/tester/.config/gtk-4.0/settings.ini" in kwargs["commands"][0]
        assert kwargs["_if"]()
        assert kwargs["_sudo_user"] == "tester"
    assert harness.fact_requests == [("FileContents", None)]


@pytest.mark.parametrize("raw", ["2_4", "٢٤", "yes", "TRUE"])
def test_gtk_import_rejects_non_glib_literals(raw):
    key = "gtk-cursor-theme-size" if raw in {"2_4", "٢٤"} else "gtk-enable-animations"
    assert not selected_preferences("gtk3", f"[Settings]\n{key}={raw}\n")


def test_gtk_glib_string_whitespace_and_escape_semantics(tmp_path):
    path = tmp_path / "settings.ini"
    options = {"Settings.gtk-font-name": "Noto Sans 11", "Settings.gtk-cursor-theme-size": 24}
    original = "[Settings]\ngtk-font-name=Noto\\sSans 11\ngtk-cursor-theme-size=24 \n"
    path.write_text(original, encoding="utf-8")
    assert not reconcile(path, "gtk3", options, apply=True)
    assert path.read_text(encoding="utf-8") == original
    path.write_text("[Settings]\ngtk-font-name=Noto Sans 11 \ngtk-cursor-theme-size=24 \n", encoding="utf-8")
    assert reconcile(path, "gtk3", options, apply=True)
    assert path.read_text(encoding="utf-8") == "[Settings]\ngtk-font-name=Noto Sans 11\ngtk-cursor-theme-size=24 \n"
    assert not reconcile(path, "gtk3", options, apply=True)


@pytest.mark.parametrize("family,values", [
    ("pipewire", {"clock.power-of-two-quantum": False, "settings.check-rate": True}),
    ("wireplumber", {"stream.default-playback-volume": 0.4, "device.routes.default-source-volume": 0.0,
                    "linking.pause-playback": True, "bluetooth.profile-preference": "latency"}),
    ("sddm", {"General.Numlock": "on", "Theme.CursorSize": 24, "Theme.Font": "Noto Sans 11",
              "Theme.EnableAvatars": False, "Wayland.EnableHiDPI": True}),
    ("fontconfig", {"aliases": {"Arial": ["Liberation Sans", "DejaVu Sans"]}, "autohint": True, "lcdfilter": "lcdlight"}),
])
def test_extended_preference_roundtrip_and_noop(tmp_path, family, values):
    path = tmp_path / "settings"
    assert reconcile(path, family, values)
    assert not path.exists()
    assert reconcile(path, family, values, apply=True)
    assert selected_preferences(family, path.read_text(encoding="utf-8")) == values
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert not reconcile(path, family, values, apply=True)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("family,options", [
    ("wireplumber", {"stream.default-playback-volume": True}),
    ("wireplumber", {"stream.default-playback-volume": 1.1}),
    ("wireplumber", {"stream.default-capture-volume": float("nan")}),
    ("wireplumber", {"bluetooth.profile-preference": "bad"}),
    ("sddm", {"Theme.Font": "x\n[Autologin]"}),
    ("sddm", {"General.InputMethod": "arbitrary"}),
    ("fontconfig", {"aliases": {"Arial": ["Arial"]}}),
    ("fontconfig", {"aliases": {"sans-serif": ["Other"]}}),
    ("fontconfig", {"aliases": {"Arial": ["<unsafe>"]}}),
])
def test_extended_preferences_reject_unsafe_values(family, options):
    with pytest.raises(ValueError):
        normalize({family: options})


def test_fontconfig_selected_alias_import():
    content = """<fontconfig>
    <alias><family>Arial</family><prefer><family>Liberation Sans</family></prefer></alias>
    <alias binding="strong"><family>Other</family><prefer><family>Example</family></prefer></alias>
    <match target="font"><test name="family"><string>Other</string></test><edit name="hinting" mode="assign"><bool>true</bool></edit></match>
    </fontconfig>"""
    assert selected_preferences("fontconfig", content) == {"aliases": {"Arial": ["Liberation Sans"]}}


def test_mc_preferences_and_skin_preserve_sections(tmp_path):
    path = tmp_path / "ini"
    original = "[Midnight-Commander]\nuse_internal_edit=1\n[Panels]\nshow_dot_files=true\nother=synthetic-private-value\n"
    path.write_text(original, encoding="utf-8")
    path.chmod(0o600)
    wanted = {"Midnight-Commander.use_internal_edit": True, "Panels.show_dot_files": False}
    assert reconcile(path, "mc", wanted)
    assert path.read_text(encoding="utf-8") == original
    assert reconcile(path, "mc", wanted, apply=True)
    updated = path.read_text(encoding="utf-8")
    assert f"skin={tmp_path}/solarized.ini\n[Panels]" in updated
    assert "use_internal_edit=1" in updated
    assert "other=synthetic-private-value" in updated
    assert selected_preferences("mc", updated) == wanted
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.stat().st_mtime_ns
    assert not reconcile(path, "mc", wanted, apply=True)
    assert path.stat().st_mtime_ns == before


@pytest.mark.parametrize("legacy", [None, "skin = /old/solarized.ini\n"])
def test_mc_first_install_and_legacy_skin(tmp_path, legacy):
    path = tmp_path / "ini"
    if legacy is not None:
        path.write_text(legacy, encoding="utf-8")
    wanted = {"Panels.show_backups": False}
    assert reconcile(path, "mc", wanted, apply=True)
    content = path.read_text(encoding="utf-8")
    assert f"[Midnight-Commander]\nskin={tmp_path}/solarized.ini" in content
    assert "/old/" not in content
    assert selected_preferences("mc", content) == wanted
    assert not reconcile(path, "mc", wanted, apply=True)


@pytest.mark.parametrize("options", [
    {"Midnight-Commander.skin": "/arbitrary"}, {"Midnight-Commander.confirm_delete": False},
    {"Midnight-Commander.editor_tab_spacing": 0}, {"Panels.show_dot_files": "true"},
])
def test_mc_rejects_unmanaged_or_invalid_preferences(options):
    with pytest.raises(ValueError):
        normalize({"mc": options})


def test_mc_sync_imports_selected_preferences_not_skin_or_history(tmp_path):
    module = load_module("scripts/sync-preferences.py", "mc_preference_collector")
    path = tmp_path / "ini"
    path.write_text("[Midnight-Commander]\nskin=/home/private/solarized.ini\neditor_tab_spacing=4\n"
                    "[Panels]\nshow_dot_files=0\n[Dirs]\nother=synthetic-private-value\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    source = "portable_preferences = {'mc': {'Midnight-Commander.editor_tab_spacing': 8}}\n"
    args = SimpleNamespace(preference_file=[("mc", str(path))], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "portable_preferences")[0] == {
        "mc": {"Midnight-Commander.editor_tab_spacing": 8, "Panels.show_dot_files": False},
    }
    assert "/home/private" not in updated and "synthetic-private-value" not in updated
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
