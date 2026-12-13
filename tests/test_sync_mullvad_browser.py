"""Tests for Mullvad Browser configuration reverse synchronization."""

import importlib.util
import json
import runpy
import sys

import pytest


from conftest import ROOT


SCRIPT = ROOT / "scripts/sync-mullvad-browser.py"


def load_sync_module():
    """Load the standalone command without executing its CLI."""
    spec = importlib.util.spec_from_file_location("sync_mullvad_browser", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture_browser(tmp_path):
    """Create a distribution directory with one known and one unknown XPI."""
    distro = tmp_path / "distribution"
    extensions = distro / "extensions"
    extensions.mkdir(parents=True)
    (extensions / "known@example.invalid.xpi").write_bytes(b"test add-on")
    (extensions / "unknown@example.invalid.xpi").write_bytes(b"test add-on")
    (distro / "user.js").write_text(
        '// user.js\n'
        'user_pref("extensions.installDistroAddons", true);\n'
        'user_pref("privacy.resistFingerprinting", true);\n'
        'user_pref("browser.startup.homepage", "https://private.example");\n',
        encoding="utf-8",
    )
    return distro


def test_literal_assignments_do_not_evaluate_python():
    sync = load_sync_module()
    source = (
        'other = undefined_function()\n'
        'mullvad_extensions = {"Known": {"id": "known@example.invalid", '
        '"url": "https://addons.example/known.xpi"}}\n'
        'mullvad_browser_prefs = {"privacy.resistFingerprinting": True}\n'
    )
    parsed = sync.literal_assignments(source)
    assert parsed["mullvad_extensions"]["Known"]["id"] == "known@example.invalid"
    assert parsed["mullvad_browser_prefs"] == {"privacy.resistFingerprinting": True}


def test_valid_url_rejects_http_and_credentials():
    sync = load_sync_module()
    assert sync.valid_url("https://addons.example/extension.xpi")
    assert not sync.valid_url("http://addons.example/extension.xpi")
    assert not sync.valid_url("https://user:secret@addons.example/xpi")


def test_browser_extensions_and_metadata(tmp_path):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "extensions.json").write_text(json.dumps({
        "addons": [
            {"id": "profile@example.invalid", "active": True,
             "sourceURI": "https://addons.example/profile.xpi"},
            {"id": "inactive@example.invalid", "active": False,
             "sourceURI": "https://addons.example/inactive.xpi"},
            {"id": "unsafe@example.invalid", "active": True,
             "sourceURI": "http://addons.example/unsafe.xpi"},
        ],
    }), encoding="utf-8")
    ids = sync.browser_extensions(distro, profile)
    assert {"known@example.invalid", "unknown@example.invalid",
            "profile@example.invalid"} <= ids
    assert "inactive@example.invalid" not in ids
    sources = sync.addon_sources(profile)
    assert sources["profile@example.invalid"].startswith("https://")
    assert "unsafe@example.invalid" not in sources


def test_browser_preferences_skip_sensitive_and_unknown_values(tmp_path):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    prefs = sync.browser_preferences(distro / "user.js")
    assert prefs["privacy.resistFingerprinting"] is True
    assert prefs["extensions.installDistroAddons"] is True
    assert "browser.startup.homepage" not in prefs


def test_replace_assignments_preserves_other_top_level_configuration():
    sync = load_sync_module()
    source = (
        'hostname = "example"  # preserve me\n'
        'mullvad_extensions = {}  # old value\n'
        'docker = {"homepage": {}}\n'
    )
    updated = sync.replace_assignments(source, {
        "mullvad_extensions": {"Example": {
            "id": "example@example.invalid",
            "url": "https://addons.example/example.xpi",
        }},
        "mullvad_browser_prefs": {"privacy.resistFingerprinting": True},
    })
    assert 'hostname = "example"  # preserve me' in updated
    assert 'docker = {"homepage": {}}' in updated
    assert sync.literal_assignments(updated)["mullvad_browser_prefs"] == {
        "privacy.resistFingerprinting": True
    }
    assert sync.replace_assignments(updated, {
        "mullvad_extensions": sync.literal_assignments(updated)["mullvad_extensions"],
        "mullvad_browser_prefs": {"privacy.resistFingerprinting": True},
    }) == updated


def test_synchronize_preserves_known_urls_and_reports_unknown(tmp_path):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    inventory = tmp_path / "workstation.py"
    original = (
        'desktop = {"enabled": False}\n'
        'mullvad_extensions = {"Known": {"id": "known@example.invalid", '
        '"url": "https://addons.example/known.xpi"}}\n'
    )
    inventory.write_text(original, encoding="utf-8")
    before, after, unresolved = sync.synchronize(
        distro, None, distro / "user.js", inventory
    )
    assert before == original
    assert unresolved == ["unknown@example.invalid"]
    parsed = sync.literal_assignments(after)
    assert parsed["mullvad_extensions"]["Known"]["url"] == (
        "https://addons.example/known.xpi"
    )
    assert parsed["mullvad_browser_prefs"]["privacy.resistFingerprinting"] is True
    assert 'desktop = {"enabled": False}' in after
    inventory.write_text(after, encoding="utf-8")
    assert sync.synchronize(distro, None, distro / "user.js", inventory)[1] == after


def test_synchronize_never_prunes_unresolved_extensions(tmp_path):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    inventory = tmp_path / "@local.py"
    inventory.write_text(
        'mullvad_extensions = {"Missing": {"id": "old@example.invalid", '
        '"url": "https://addons.example/old.xpi"}}\n',
        encoding="utf-8",
    )
    _, updated, missing = sync.synchronize(
        distro, None, distro / "user.js", inventory, prune=True
    )
    assert missing == ["known@example.invalid", "unknown@example.invalid"]
    assert sync.literal_assignments(updated)["mullvad_extensions"] == {}


def test_main_is_preview_only_until_write(tmp_path, capsys):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    inventory = tmp_path / "@local.py"
    inventory.write_text('mullvad_extensions = {}\n', encoding="utf-8")
    args = ["--inventory", str(inventory), "--distribution", str(distro),
            "--profile-root", str(tmp_path / "empty-profiles")]
    sync.main(args)
    assert inventory.read_text(encoding="utf-8") == 'mullvad_extensions = {}\n'
    output = capsys.readouterr().out
    assert "Preview only" in output
    assert "mullvad_browser_prefs:" in output
    sync.main([*args, "--write"])
    applied = inventory.read_text(encoding="utf-8")
    assert "mullvad_browser_prefs" in applied
    sync.main([*args, "--write"])
    assert inventory.read_text(encoding="utf-8") == applied
    assert "No changes." in capsys.readouterr().out


def test_profile_prefs_js_only_exports_safe_allowlisted_values(tmp_path):
    """Import UI/privacy toggles, never arbitrary private profile metadata."""
    sync = load_sync_module()
    prefs = tmp_path / "prefs.js"
    prefs.write_text(
        'user_pref("privacy.resistFingerprinting", true);\n'
        'user_pref("browser.tabs.warnOnClose", false);\n'
        'user_pref("browser.startup.homepage", "https://personal.example");\n'
        'user_pref("extensions.someAddon.token", "private");\n'
        'user_pref("network.proxy.http", "internal.example");\n',
        encoding="utf-8",
    )
    assert sync.browser_preferences(prefs) == {
        "privacy.resistFingerprinting": True,
        "browser.tabs.warnOnClose": False,
    }


def test_profile_sync_keeps_other_explicit_preferences(tmp_path):
    """Incomplete prefs.js never erases inventory preferences."""
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "prefs.js").write_text(
        'user_pref("privacy.resistFingerprinting", false);\n'
        'user_pref("browser.startup.homepage", "https://personal.example");\n',
        encoding="utf-8",
    )
    inventory = tmp_path / "workstation.py"
    inventory.write_text(
        'mullvad_extensions = {}\n'
        'mullvad_browser_prefs = {"browser.tabs.minWidth": 88}\n',
        encoding="utf-8",
    )
    sync.main([
        "--profile", str(profile), "--distribution", str(distro),
        "--inventory", str(inventory), "--write",
    ])
    values = sync.literal_assignments(inventory.read_text(encoding="utf-8"))
    assert values["mullvad_browser_prefs"] == {
        "browser.tabs.minWidth": 88,
        "privacy.resistFingerprinting": False,
    }


def test_example_inventory_contains_optional_managed_preferences():
    example = runpy.run_path(str(ROOT / "group_data/@local.py.example"))
    assert example["mullvad_browser_prefs"] == {}


def test_discover_profile_respects_defaults_and_refuses_ambiguity(tmp_path):
    sync = load_sync_module()
    (tmp_path / "a.default").mkdir()
    (tmp_path / "b.default").mkdir()
    ini = tmp_path / "profiles.ini"
    ini.write_text("[InstallA]\nDefault=a.default\n", encoding="utf-8")
    assert sync.discover_profile(tmp_path) == tmp_path / "a.default"
    ini.write_text("[InstallA]\nDefault=a.default\n[InstallB]\nDefault=b.default\n",
                   encoding="utf-8")
    with pytest.raises(ValueError, match="Multiple Mullvad profiles"):
        sync.discover_profile(tmp_path)


def test_browser_running_detects_mullvad_not_firefox_or_sync_script(tmp_path):
    sync = load_sync_module()
    process = tmp_path / "123"
    process.mkdir()
    (process / "comm").write_text("firefox\n", encoding="utf-8")
    executable = process / "exe"
    executable.symlink_to("/usr/lib/firefox/firefox")
    assert not sync.browser_running(tmp_path)
    executable.unlink()
    executable.symlink_to("/usr/lib/mullvad-browser/firefox")
    assert sync.browser_running(tmp_path)


def test_default_profile_sync_warns_and_exports_about_config(tmp_path, monkeypatch, capsys):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    root = tmp_path / "profiles"
    profile = root / "a.default"
    profile.mkdir(parents=True)
    (root / "profiles.ini").write_text("[InstallA]\nDefault=a.default\n", encoding="utf-8")
    (profile / "user.js").write_text(
        'user_pref("browser.tabs.minWidth", 90);\n'
        'user_pref("browser.download.useDownloadDir", false);\n', encoding="utf-8",
    )
    (profile / "prefs.js").write_text(
        'user_pref("browser.tabs.minWidth", 110);\n'
        'user_pref("gfx.webrender.all", true);\n'
        'user_pref("font.name.serif.x-western", "Liberation Serif");\n'
        'user_pref("custom.preference", 42);\n'
        'user_pref("network.proxy.http", "private");\n'
        'user_pref("browser.download.dir", "/home/private");\n'
        'user_pref("privacy.custom.token", "private");\n'
        'user_pref("browser.search.custom", "https://private.example");\n',
        encoding="utf-8",
    )
    inventory = tmp_path / "@local.py"
    inventory.write_text("mullvad_extensions = {}\n", encoding="utf-8")
    monkeypatch.setattr(sync, "browser_running", lambda: True)
    args = ["--inventory", str(inventory), "--distribution", str(distro),
            "--profile-root", str(root), "--include-pref", "custom.preference"]
    sync.main(args)
    assert "still running" in capsys.readouterr().err
    assert inventory.read_text(encoding="utf-8") == "mullvad_extensions = {}\n"
    sync.main([*args, "--write"])
    assert "still running" in capsys.readouterr().err
    prefs = sync.literal_assignments(inventory.read_text(encoding="utf-8"))["mullvad_browser_prefs"]
    assert prefs == {
        "browser.tabs.minWidth": 110,
        "browser.download.useDownloadDir": False,
        "gfx.webrender.all": True,
        "font.name.serif.x-western": "Liberation Serif",
        "custom.preference": 42,
    }


@pytest.mark.parametrize("filename", ["prefs.js", "user.js"])
def test_browser_preferences_exclude_startup_runtime_state(tmp_path, filename):
    """Startup bookkeeping is never exported, even with explicit inclusion."""
    sync = load_sync_module()
    source = tmp_path / filename
    source.write_text(
        'user_pref("toolkit.startup.last_success", 123456789);\n'
        'user_pref("browser.startup.lastColdStartupCheck", 123456789);\n'
        'user_pref("toolkit.startup.recent_crashes", 2);\n'
        'user_pref("browser.startup.page", 3);\n'
        'user_pref("browser.tabs.warnOnClose", false);\n',
        encoding="utf-8",
    )
    assert sync.browser_preferences(source, include=[
        "toolkit.startup.last_success", "browser.startup.lastColdStartupCheck",
    ]) == {"browser.startup.page": 3, "browser.tabs.warnOnClose": False}


def test_sync_removes_previously_imported_startup_state(tmp_path):
    """A subsequent sync cleans old runtime keys without losing real settings."""
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    source = profile / "prefs.js"
    source.write_text('user_pref("browser.startup.lastColdStartupCheck", 42);\n',
                      encoding="utf-8")
    inventory = tmp_path / "@local.py"
    inventory.write_text(
        'mullvad_extensions = {}\n'
        'mullvad_browser_prefs = {"toolkit.startup.last_success": 1, '
        '"browser.startup.lastColdStartupCheck": 2, "browser.startup.page": 3}\n',
        encoding="utf-8",
    )
    _, updated, _ = sync.synchronize(distro, profile, source, inventory)
    assert sync.literal_assignments(updated)["mullvad_browser_prefs"] == {
        "browser.startup.page": 3,
    }
    inventory.write_text(updated, encoding="utf-8")
    source.write_text('user_pref("browser.startup.lastColdStartupCheck", 99);\n',
                      encoding="utf-8")
    assert sync.synchronize(distro, profile, source, inventory)[1] == updated


def test_profile_discovery_prefers_explicit_default_absolute_path(tmp_path):
    sync = load_sync_module()
    root = tmp_path / "profiles"
    root.mkdir()
    relative = root / "relative"
    relative.mkdir()
    absolute = tmp_path / "absolute"
    absolute.mkdir()
    (root / "profiles.ini").write_text(
        f"[General]\nVersion=2\n[Profile0]\nPath=relative\n"
        f"[Profile1]\nPath={absolute}\nIsRelative=0\nDefault=1\n",
        encoding="utf-8",
    )
    assert sync.discover_profile(root) == absolute


@pytest.mark.parametrize("source", ["mullvad_extensions = dict()", "mullvad_browser_prefs = unknown"])
def test_nonliteral_inventory_is_rejected_without_execution(source):
    sync = load_sync_module()
    with pytest.raises(ValueError, match="must be a literal mapping"):
        sync.literal_assignments(source)


def test_duplicate_assignment_is_rejected():
    sync = load_sync_module()
    with pytest.raises(ValueError, match="Duplicate assignment"):
        sync.replace_assignments("mullvad_extensions = {}\nmullvad_extensions = {}\n",
                                 {"mullvad_extensions": {}})


def test_nonassignment_inventory_code_is_preserved():
    sync = load_sync_module()
    source = "import pathlib\n# keep me\nother = 1\nmullvad_extensions = {}\n"
    assert sync.literal_assignments(source) == {"mullvad_extensions": {}}
    assert sync.replace_assignments(source, {"mullvad_extensions": {}}) == source
    assert not sync.valid_url(None)


def test_profile_preferences_reject_bad_json_private_and_nonportable_settings(tmp_path):
    sync = load_sync_module()
    prefs = tmp_path / "prefs.js"
    prefs.write_text(
        'user_pref("browser.tabs.warnOnClose", bogus);\n'
        'user_pref("network.proxy.http", 123);\n'
        'user_pref("custom.unselected", true);\n'
        'user_pref("browser.tabs.customLabel", "arbitrary");\n'
        'user_pref("font.name.serif.x-western", "Liberation Serif");\n'
        'user_pref("privacy.resistFingerprinting", true);\n',
        encoding="utf-8",
    )
    assert sync.browser_preferences(prefs) == {
        "font.name.serif.x-western": "Liberation Serif",
        "privacy.resistFingerprinting": True,
    }
    assert sync.browser_preferences(prefs, include=["browser.tabs.customLabel"]) == {
        "font.name.serif.x-western": "Liberation Serif",
        "privacy.resistFingerprinting": True,
        "browser.tabs.customLabel": "arbitrary",
    }


@pytest.mark.parametrize("source, message", [
    ("mullvad_extensions = []\n", "extensions must be a literal mapping"),
    ('mullvad_extensions = {"Invalid": 42}\n', "Invalid configured extension"),
    ("mullvad_browser_prefs = []\n", "prefs must be a literal mapping"),
])
def test_sync_refuses_invalid_inventory_without_modification(tmp_path, source, message):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    inventory = tmp_path / "@local.py"
    inventory.write_text(source, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        sync.synchronize(distro, None, distro / "user.js", inventory)
    assert inventory.read_text(encoding="utf-8") == source


def test_sync_missing_inventory_refused(tmp_path):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    inventory = tmp_path / "missing.py"
    with pytest.raises(FileNotFoundError, match="Inventory file not found"):
        sync.synchronize(distro, None, distro / "user.js", inventory)
    assert not inventory.exists()


def test_sync_discovered_url_and_unresolved_prune_preserve_missing_preferences(tmp_path):
    sync = load_sync_module()
    distro = fixture_browser(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "extensions.json").write_text(json.dumps({"addons": [
        {"id": "known@example.invalid", "active": True,
         "sourceURI": "https://addons.example/known.xpi"},
    ]}), encoding="utf-8")
    inventory = tmp_path / "@local.py"
    source = (
        'mullvad_extensions = {"Unknown": {"id": "unknown@example.invalid", "url": None}}\n'
        'mullvad_browser_prefs = {"browser.tabs.minWidth": 88}\n'
    )
    inventory.write_text(source, encoding="utf-8")
    before, after, unresolved = sync.synchronize(
        distro, profile, profile / "missing.js", inventory, prune=True,
    )
    assert before == source == inventory.read_text(encoding="utf-8")
    assert unresolved == ["unknown@example.invalid"]
    assert sync.literal_assignments(after) == {
        "mullvad_extensions": {
            "Unknown": {"id": "unknown@example.invalid", "url": None},
            "known@example.invalid": {"id": "known@example.invalid",
                                      "url": "https://addons.example/known.xpi"},
        },
        "mullvad_browser_prefs": {"browser.tabs.minWidth": 88},
    }


def test_cli_invalid_inventory_is_reported_without_contents(tmp_path, capsys):
    sync = load_sync_module()
    inventory = tmp_path / "missing.py"
    with pytest.raises(SystemExit) as exc:
        sync.main(["--inventory", str(inventory)])
    assert exc.value.code == 1
    assert "values withheld" in capsys.readouterr().err
    assert not inventory.exists()


def test_cli_entrypoint_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert exc.value.code == 0
    assert "--write" in capsys.readouterr().out
