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


def profile_fixture(tmp_path, shared=False):
    root = tmp_path / "User"
    profile = root / "profiles/generated-id"
    profile.mkdir(parents=True)
    storage = root / "globalStorage"
    storage.mkdir()
    record = {"name": "Development", "location": "generated-id"}
    if shared:
        record["useDefaultFlags"] = {"extensions": True}
    (storage / "storage.json").write_text(json.dumps({"userDataProfiles": [record]}), encoding="utf-8")
    (profile / "extensions.json").write_text('[{"identifier":{"id":"example.existing"}}]', encoding="utf-8")
    return root, profile


def test_named_extensions_are_previewed_and_installed_only_when_missing(tmp_path, monkeypatch):
    root, profile = profile_fixture(tmp_path)
    wanted = {"profiles": {"Development": {"extensions": ["example.existing", "example.new"]}}}
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert kwargs["capture_output"]
        (profile / "extensions.json").write_text(
            '[{"identifier":{"id":"example.existing"}},{"identifier":{"id":"example.new"}}]', encoding="utf-8")
        return editor.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(editor.subprocess, "run", run)
    assert editor.reconcile(root, wanted)
    assert not calls
    assert editor.reconcile(root, wanted, apply=True)
    assert calls == [["codium", "--user-data-dir", str(root.parent), "--profile", "Development",
                      "--install-extension", "example.new"]]
    assert not editor.reconcile(root, wanted, apply=True)
    assert len(calls) == 1
    assert editor.discover(root, profiles=["Development"]) == wanted


def test_named_extension_inheritance_refused(tmp_path):
    root, _ = profile_fixture(tmp_path, shared=True)
    with pytest.raises(ValueError, match="inherits"):
        editor.reconcile(root, {"profiles": {"Development": {"extensions": ["example.new"]}}})


@pytest.mark.parametrize("value", ["--force", "/tmp/local.vsix", "example.extension@1.2", "example.extension\n"])
def test_invalid_named_extension_ids(value):
    with pytest.raises(ValueError):
        editor.normalize({"profiles": {"Development": {"extensions": [value]}}})


def test_named_extension_install_must_be_verified(tmp_path, monkeypatch):
    root, _ = profile_fixture(tmp_path)
    wanted = {"profiles": {"Development": {"extensions": ["example.new"]}}}
    monkeypatch.setattr(editor.subprocess, "run", lambda *args, **kwargs: editor.subprocess.CompletedProcess(args[0], 0))
    with pytest.raises(ValueError, match="verified"):
        editor.reconcile(root, wanted, apply=True)


def test_create_profile_preview_then_apply(tmp_path, monkeypatch):
    root = tmp_path / "User"
    wanted = {"create_profiles": True, "profiles": {"Development": {"settings": {"editor.fontSize": 14}}}}
    calls = []

    def create(directory, name):
        calls.append(name)
        profile = directory / "profiles/generated"
        profile.mkdir(parents=True)
        storage = directory / "globalStorage"
        storage.mkdir()
        (storage / "storage.json").write_text(json.dumps({"userDataProfiles": [{"name": name, "location": "generated"}]}),
                                               encoding="utf-8")

    monkeypatch.setattr(editor, "create_profile", create)
    assert editor.reconcile(root, wanted)
    assert not calls and not root.exists()
    assert editor.reconcile(root, wanted, apply=True)
    assert calls == ["Development"]
    assert json.loads((root / "profiles/generated/settings.json").read_text()) == {"editor.fontSize": 14}
    assert not editor.reconcile(root, wanted, apply=True)
    assert calls == ["Development"]


def test_create_profile_failure_prevents_resource_writes(tmp_path, monkeypatch):
    root = tmp_path / "User"
    wanted = {"create_profiles": True, "keybindings": [{"key": "ctrl+a", "command": "test"}],
              "profiles": {"Development": {"settings": {"editor.fontSize": 14}}}}
    monkeypatch.setattr(editor, "create_profile", lambda *_: None)
    with pytest.raises(ValueError):
        editor.reconcile(root, wanted, apply=True)
    assert not root.exists()


def test_create_profile_refuses_case_collision(tmp_path):
    root, _ = profile_fixture(tmp_path)
    with pytest.raises(ValueError, match="conflicts"):
        editor.reconcile(root, {"create_profiles": True, "profiles": {"development": {}}})
