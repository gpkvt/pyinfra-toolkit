"""VSCodium profile parsing, filesystem and extension lifecycle edge cases."""

import io
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import editor_profiles as editor


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return path


def profile_root(tmp_path, flags=None):
    root = tmp_path / "User"
    profile = root / "profiles/generated-id"
    profile.mkdir(parents=True)
    record = {"name": "Development", "location": "generated-id"}
    if flags is not None:
        record["useDefaultFlags"] = flags
    write(root / "globalStorage/storage.json", json.dumps({"userDataProfiles": [record]}))
    return root, profile


def test_jsonc_comments_bom_trailing_commas_and_duplicate_keys():
    assert editor.parse_jsonc('\ufeff{ // comment\n "value": [1, 2,], /* block */ "ok": true, }') == {
        "value": [1, 2], "ok": True}
    with pytest.raises(ValueError, match="Duplicate"):
        editor.parse_jsonc('{"same": 1, "same": 2}')
    with pytest.raises(ValueError):
        editor.parse_jsonc('{"value": NaN}')


@pytest.mark.parametrize("value", [
    {"password": "SYNTHETIC_SECRET"}, {"nested": [{"api_key": "SYNTHETIC_SECRET"}]},
    {"body": "Bearer synthetic-token-value"}, {"text": "ghp_1234567890"},
])
def test_private_value_detects_sensitive_keys_and_values(value):
    assert editor.private_value(value)


def test_keybinding_and_extension_identity_validation():
    first = {"key": "ctrl+a", "command": "editor.action", "when": "editorTextFocus"}
    assert editor.binding_index([first]) == {("ctrl+a", "editor.action", "editorTextFocus"): 0}
    with pytest.raises(ValueError):
        editor.binding_index([first, first])
    for rule in (None, {"key": "ctrl+a"}, {"key": "", "command": "x"},
                 {"key": "ctrl+a", "command": "x", "extra": True}):
        with pytest.raises(ValueError):
            editor.key_identity(rule)
    assert editor.extension_ids(["Example.Extension", "example.extension"]) == ["example.extension"]
    for value in (None, "example.extension", ["../local.vsix"], ["example.extension@1.2"]):
        with pytest.raises(ValueError):
            editor.extension_ids(value)


@pytest.mark.parametrize("snippets", [
    [], {"../escape.json": {"Example": {"body": "hello"}}},
    {"example.json": []}, {"example.json": {"Example": {"unknown": "field", "body": "hello"}}},
    {"example.json": {"Example": {"body": 3}}},
    {"example.json": {"Example": {"body": ["ok", 3]}}},
])
def test_snippet_schema_rejects_invalid_definitions(snippets):
    with pytest.raises(ValueError):
        editor.normalize({"snippets": snippets})


def test_normalize_rejects_bad_profile_names_and_create_options():
    for settings in (
        {"create_profiles": "yes"}, {"profiles": []}, {"profiles": {" ": {}}},
        {"profiles": {"Development": {"settings": []}}},
        {"create_profiles": True, "profiles": {"-unsafe": {}}},
        {"create_profiles": True, "profiles": {"default": {}}},
    ):
        with pytest.raises(ValueError):
            editor.normalize(settings)


def test_safe_info_rejects_symlink_hardlink_foreign_owner_and_unsafe_directory(tmp_path, monkeypatch):
    target = write(tmp_path / "target", "data")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(ValueError):
        editor.safe_info(link)
    hardlink = tmp_path / "hardlink"
    os.link(target, hardlink)
    with pytest.raises(ValueError):
        editor.safe_info(hardlink)
    real_getuid = os.getuid
    monkeypatch.setattr(editor.os, "getuid", lambda: real_getuid() + 1)
    with pytest.raises(ValueError):
        editor.safe_info(target)
    monkeypatch.setattr(editor.os, "getuid", real_getuid)
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    with pytest.raises(ValueError):
        editor.safe_info(shared, directory=True)


def test_read_defaults_and_profile_registry_checks(tmp_path):
    root, profile = profile_root(tmp_path)
    info, original, value = editor.read(profile / "absent.json", {})
    assert info is None and original is None and value == {}
    assert editor.profile_directory(root, "Development", ()) == profile
    with pytest.raises(ValueError, match="inherits"):
        registry = root / "globalStorage/storage.json"
        registry.write_text(json.dumps({"userDataProfiles": [{
            "name": "Development", "location": "generated-id", "useDefaultFlags": {"settings": True}}]}))
        editor.profile_directory(root, "Development", ("settings",))
    with pytest.raises(ValueError, match="unique"):
        registry.write_text(json.dumps({"userDataProfiles": [
            {"name": "Development", "location": "generated-id"},
            {"name": "Development", "location": "generated-id"}]}))
        editor.profile_directory(root, "Development", ())


def test_merge_bindings_replaces_in_place_and_appends():
    current = [{"key": "ctrl+a", "command": "one"}, {"key": "ctrl+b", "command": "two"}]
    wanted = [{"key": "ctrl+a", "command": "one", "args": 1}, {"key": "ctrl+c", "command": "three"}]
    assert editor.merge_bindings(current, wanted) == [wanted[0], current[1], wanted[1]]


def test_resources_omit_empty_families_and_sort_snippets():
    entry = {"settings": {"editor.fontSize": 12}, "keybindings": [], "snippets": {
        "z.json": {"z": {"body": "z"}}, "a.json": {"a": {"body": "a"}}, "empty.json": {}}}
    assert [item[1] for item in editor.resources(entry)] == [
        "settings.json", "snippets/a.json", "snippets/z.json"]


def test_write_change_creates_private_file_and_preserves_mode(tmp_path):
    path = tmp_path / "User/settings.json"
    editor.write_change(path, None, None, b'{"editor.fontSize": 12}\n')
    assert path.stat().st_mode & 0o777 == 0o600
    original = path.read_bytes()
    path.chmod(0o640)
    info = editor.safe_info(path)
    editor.write_change(path, info, original, b'{"editor.fontSize": 14}\n')
    assert path.read_bytes() == b'{"editor.fontSize": 14}\n'
    assert path.stat().st_mode & 0o777 == 0o640
    assert not list(path.parent.glob(".pyinfra-editor-*"))


def test_write_change_refuses_concurrent_inode_replacement(tmp_path, monkeypatch):
    path = write(tmp_path / "User/settings.json", '{"editor.fontSize": 12}')
    info = editor.safe_info(path)
    original = path.read_bytes()
    real_safe_info = editor.safe_info
    def changed(candidate, directory=False):
        result = real_safe_info(candidate, directory)
        if candidate == path:
            return SimpleNamespace(st_ino=result.st_ino + 1, st_mode=result.st_mode, st_gid=result.st_gid)
        return result
    monkeypatch.setattr(editor, "safe_info", changed)
    with pytest.raises(ValueError, match="changed"):
        editor.write_change(path, info, original, b'{"editor.fontSize": 14}')
    assert path.read_bytes() == original
    assert not list(path.parent.glob(".pyinfra-editor-*"))


def test_saved_extensions_and_extension_plan_validate_registry(tmp_path):
    root, profile = profile_root(tmp_path)
    write(profile / "extensions.json", '[{"identifier":{"id":"Example.Z"}},{"identifier":{"id":"example.a"}}]')
    assert editor.saved_extensions(profile)[1] == ["example.a", "example.z"]
    settings = {"profiles": {"Development": {"extensions": ["example.new"]}}}
    assert editor.extension_plan(root, settings) == {"Development": ["example.new"]}
    with pytest.raises(ValueError, match="standard User"):
        editor.extension_plan(tmp_path / "other", settings)
    write(profile / "extensions.json", '[{"identifier":"invalid"}]')
    with pytest.raises(ValueError):
        editor.saved_extensions(profile)


def test_install_extensions_fails_closed_on_nonzero_cli_status(tmp_path, monkeypatch):
    root, _ = profile_root(tmp_path)
    monkeypatch.setattr(editor.subprocess, "run",
                        lambda command, **kwargs: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="installation failed"):
        editor.install_profile_extensions(root, {"profiles": {"Development": {"extensions": ["example.new"]}}})


def test_creation_dependencies_are_checked_without_launching_programs(monkeypatch):
    monkeypatch.setattr(editor.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(Path, "is_file", lambda self: str(self) == "/usr/share/codium/codium")
    monkeypatch.setattr(editor.os, "access", lambda *_: True)
    assert editor.creation_dependencies() == [
        "/usr/bin/xvfb-run", "/usr/bin/openbox", "/usr/bin/wmctrl", "/usr/share/codium/codium"]
    monkeypatch.setattr(editor.shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="requires"):
        editor.creation_dependencies()


def test_create_profile_uses_private_x_session_and_verifies_registry(tmp_path, monkeypatch):
    root = tmp_path / "User"
    captured = {}
    monkeypatch.setattr(editor, "require_closed", lambda _root: None)
    monkeypatch.setattr(editor, "creation_dependencies",
                        lambda: ["/usr/bin/xvfb-run", "/usr/bin/openbox", "/usr/bin/wmctrl", "/usr/share/codium/codium"])
    class Process:
        def __init__(self, command, **kwargs):
            captured["command"], captured["env"] = command, kwargs["env"]
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return None
        def wait(self, timeout):
            assert timeout == 160
            (root / "profiles/generated").mkdir(parents=True)
            write(root / "globalStorage/storage.json",
                  json.dumps({"userDataProfiles": [{"name": "Development", "location": "generated"}]}))
            return 0
    monkeypatch.setattr(editor.subprocess, "Popen", Process)
    editor.create_profile(root, "Development")
    assert "DISPLAY" not in captured["env"] and "WAYLAND_DISPLAY" not in captured["env"]
    assert captured["env"]["XDG_SESSION_TYPE"] == "x11"
    assert editor.profile_directory(root, "Development", ()) == root / "profiles/generated"


def test_main_invalid_mode_uses_generic_error(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(editor.sys, "argv", ["editor-profiles", "invalid", str(tmp_path)])
    monkeypatch.setattr(editor.sys, "stdin", io.StringIO('{"settings": {"token": "SYNTHETIC_SECRET"}}'))
    assert editor.main() == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "SYNTHETIC_SECRET" not in captured.err
