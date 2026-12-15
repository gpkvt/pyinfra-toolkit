"""Test VSCodium resource reconciliation using isolated saved profiles."""

import json

import pytest

from helpers import editor_profiles as editor


def test_default_resources_preserve_unrelated_values(tmp_path):
    path = tmp_path / "keybindings.json"
    path.write_text('[{"key":"ctrl+a","command":"old","args":1}, {"key":"ctrl+b","command":"keep"},]', encoding="utf-8")
    snippets = tmp_path / "snippets"
    snippets.mkdir()
    (snippets / "python.json").write_text('{"keep":{"body":"keep"}}', encoding="utf-8")
    wanted = {"keybindings": [{"key": "ctrl+a", "command": "old", "args": 2}],
              "snippets": {"python.json": {"add": {"body": ["line1", "line2"]}}}}
    original = path.read_bytes()
    assert editor.reconcile(tmp_path, wanted)
    assert path.read_bytes() == original
    assert editor.reconcile(tmp_path, wanted, apply=True)
    assert editor.parse_jsonc(path.read_text(encoding="utf-8")) == [
        {"key": "ctrl+a", "command": "old", "args": 2}, {"key": "ctrl+b", "command": "keep"}]
    assert editor.parse_jsonc((snippets / "python.json").read_text(encoding="utf-8")) == {
        "keep": {"body": "keep"}, "add": {"body": ["line1", "line2"]}}
    before = path.stat().st_mtime_ns
    assert not editor.reconcile(tmp_path, wanted, apply=True)
    assert path.stat().st_mtime_ns == before


def test_named_profile_resolved_by_name(tmp_path):
    profile = tmp_path / "profiles/generated-id"
    profile.mkdir(parents=True)
    storage = tmp_path / "globalStorage"
    storage.mkdir()
    registry = storage / "storage.json"
    registry.write_text(json.dumps({"userDataProfiles": [{"name": "Development", "location": "generated-id"}],
                                   "other": "keep"}), encoding="utf-8")
    (profile / "settings.json").write_text('{"editor.fontSize": 12, "editor.tabSize": 4}', encoding="utf-8")
    wanted = {"profiles": {"Development": {"settings": {"editor.fontSize": 14}}}}
    before = registry.read_bytes()
    assert editor.reconcile(tmp_path, wanted, apply=True)
    assert editor.discover(tmp_path, profiles=["Development"]) == {
        "profiles": {"Development": {"settings": {"editor.fontSize": 14, "editor.tabSize": 4}}}}
    assert registry.read_bytes() == before
    assert not editor.reconcile(tmp_path, wanted, apply=True)
    assert not (tmp_path / "settings.json").exists()


def test_missing_profile_refuses_all_writes(tmp_path):
    wanted = {"keybindings": [{"key": "ctrl+a", "command": "test"}],
              "profiles": {"Missing": {"settings": {"editor.fontSize": 14}}}}
    with pytest.raises(ValueError):
        editor.reconcile(tmp_path, wanted, apply=True)
    assert not (tmp_path / "keybindings.json").exists()


@pytest.mark.parametrize("settings", [
    {"snippets": {"../escape.json": {"example": {"body": "hello"}}}},
    {"profiles": {"Example": {"settings": {"apiKey": "SYNTHETIC_ABC123"}}}},
    {"keybindings": [{"key": "ctrl+a", "command": "test", "args": "token=SYNTHETIC_ABC123"}]},
    {"keybindings": [{"key": "ctrl+a", "command": "test"}, {"key": "ctrl+a", "command": "test"}]},
])
def test_invalid_or_sensitive_resources(settings):
    with pytest.raises(ValueError) as error:
        editor.normalize(settings)
    assert "SYNTHETIC_ABC123" not in str(error.value)
