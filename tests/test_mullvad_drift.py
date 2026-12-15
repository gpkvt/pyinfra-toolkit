"""Verify saved Mullvad browser policy without launching an application."""

import json

from helpers import mullvad_config


def test_distribution_and_profile_preferences(tmp_path):
    distribution = tmp_path / "distribution"
    distribution.mkdir()
    root = tmp_path / "profiles"
    profile = root / "example.default-release"
    profile.mkdir(parents=True)
    prefs = {"browser.tabs.minWidth": 110}
    rendered = mullvad_config.render_preferences(prefs)
    (distribution / "user.js").write_text(rendered, encoding="utf-8")
    target = profile / "user.js"
    assert mullvad_config.preferences_current(prefs, distribution, root, tmp_path) is False
    block = "// BEGIN PYINFRA MULLVAD PREFERENCES\n" + rendered + "// END PYINFRA MULLVAD PREFERENCES\n"
    target.write_text("// unrelated local preference\n" + block, encoding="utf-8")
    original = target.read_bytes()
    assert mullvad_config.preferences_current(prefs, distribution, root, tmp_path) is True
    assert target.read_bytes() == original
    target.write_text(block + "// later local setting\n", encoding="utf-8")
    assert mullvad_config.preferences_current(prefs, distribution, root, tmp_path) is False


def test_extension_source_and_installed_profile(tmp_path):
    distribution = tmp_path / "distribution"
    extensions = distribution / "extensions"
    extensions.mkdir(parents=True)
    root = tmp_path / "profiles"
    profile = root / "example.default-release"
    profile.mkdir(parents=True)
    desired = {"Example": {"id": "test@example.invalid", "url": "https://example.invalid/test.xpi"}}
    _, identifier, _, _, _, digest = mullvad_config.extension_entries(desired, str(extensions))[0]
    xpi = extensions / (identifier + ".xpi")
    marker = extensions / (identifier + ".xpi.source-sha256")
    xpi.write_bytes(b"fixture")
    marker.write_text(digest + "\n", encoding="utf-8")
    assert mullvad_config.extensions_current(desired, distribution, root, tmp_path) is True
    marker.unlink()
    assert mullvad_config.extensions_current(desired, distribution, root, tmp_path) is None
    registry = profile / "extensions.json"
    registry.write_text(json.dumps({"addons": []}), encoding="utf-8")
    assert mullvad_config.extensions_current(desired, distribution, root, tmp_path) is False
    registry.write_text(json.dumps({"addons": [{"id": identifier, "type": "extension", "location": "app-profile"}]}),
                        encoding="utf-8")
    assert mullvad_config.extensions_current(desired, distribution, root, tmp_path) is True


def test_custom_outside_home_is_not_read(tmp_path):
    assert mullvad_config.safe_location("/etc", "/unused", tmp_path, tmp_path, distribution=True) is None


def test_custom_distribution_resources_are_read_only(tmp_path):
    home = tmp_path / "home"
    distribution = home / "browser/distribution"
    distribution.mkdir(parents=True)
    desired = {"bookmarks": [{"name": "Docs", "url": "https://example.test/docs"}]}
    configured = {"mullvad_browser_dir": str(distribution)}
    path = distribution / "policies.json"
    assert mullvad_config.resources_current(desired, configured, tmp_path, home, True) is False
    assert not path.exists()
    path.write_text(json.dumps({"policies": {"ManagedBookmarks": [
        {"name": "Pyinfra Toolkit", "children": desired["bookmarks"]}]}}), encoding="utf-8")
    before = path.read_bytes()
    assert mullvad_config.resources_current(desired, configured, tmp_path, home, True) is True
    assert mullvad_config.resources_current(desired, configured, tmp_path, home, False) is None
    assert path.read_bytes() == before
    assert mullvad_config.resources_current(desired, {"mullvad_browser_dir": "/etc"}, tmp_path, home, True) is None
