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
    assert not harness.fact_requests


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
