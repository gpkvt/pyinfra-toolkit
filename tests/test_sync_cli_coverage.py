"""Exercise explicit inventory synchronization and freshness audit entry points."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import load_module

audit = load_module("scripts/audit-freshness.py", "test_audit_freshness_cli")
browser_sync = load_module("scripts/sync-browser-resources.py", "test_sync_browser_resources_cli")
editor_sync = load_module("scripts/sync-editor-profiles.py", "test_sync_editor_profiles_cli")


def test_audit_metadata_query_preserves_skopeo_bytes_and_uses_local_query(monkeypatch):
    calls = []
    monkeypatch.setattr(audit, "query", lambda *args: calls.append(("query", args)) or "local")
    monkeypatch.setattr(audit.subprocess, "run",
                        lambda *args, **kwargs: SimpleNamespace(stdout=b"raw-manifest"))
    assert audit.metadata_query("bootctl", "status") == "local"
    assert audit.metadata_query("/usr/bin/skopeo", "inspect", "docker://postgres") == b"raw-manifest"
    assert calls == [("query", ("bootctl", "status"))]


def test_audit_main_json_and_text_outputs_only_requested_metadata(tmp_path, monkeypatch, capsys):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("group_data = {}\n", encoding="utf-8")
    monkeypatch.setattr(audit, "repository_root", lambda: tmp_path)
    monkeypatch.setattr(audit, "declarations", lambda paths: {"homedir": str(tmp_path)})
    monkeypatch.setattr(audit.pwd, "getpwuid", lambda _uid: SimpleNamespace(pw_name="fixture"))
    monkeypatch.setattr(audit.os, "getuid", lambda: 1000)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    rows = [{"setting": "docker.example.image", "status": "different"}]
    monkeypatch.setattr(audit, "freshness", lambda _data, _home, options: rows)
    assert audit.main(["--inventory", str(inventory), "--public-image", "postgres:16", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == rows
    assert audit.main(["--inventory", str(inventory), "--public-plugin", "owner/repo"]) == 0
    output = capsys.readouterr().out
    assert "different does not imply older" in output and "docker.example.image: different" in output


def test_audit_main_fails_generically_when_no_inventory_is_selected(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(audit, "repository_root", lambda: tmp_path)
    with pytest.raises(SystemExit) as exc:
        audit.main([])
    assert exc.value.code == 1
    assert capsys.readouterr().err == (
        "Freshness audit failed: select readable local inventory and reviewed public references.\n")


def browser_args(**overrides):
    values = {"bookmark_folder": [], "search_engine": [], "browser_profile": None,
              "verbose": False, "diff": True}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_browser_sync_no_selection_is_read_only_and_reports_discovery(monkeypatch):
    reports = []
    monkeypatch.setattr(browser_sync, "report_discovery", lambda _args, message: reports.append(message))
    source = "group_data = {}\n"
    assert browser_sync.collect(Path("/repo"), Path("/repo/inventory.py"), source, browser_args()) == source
    assert reports and "select bookmark folders" in reports[0]


def test_browser_sync_requires_unprivileged_user_and_explicit_profile(monkeypatch, tmp_path):
    monkeypatch.setattr(browser_sync.os, "getuid", lambda: 0)
    with pytest.raises(ValueError, match="browser user"):
        browser_sync.collect(tmp_path, tmp_path / "inventory.py", "", browser_args(bookmark_folder=["Docs"]))
    monkeypatch.setattr(browser_sync.os, "getuid", lambda: 1000)
    with pytest.raises(ValueError, match="explicit closed"):
        browser_sync.collect(tmp_path, tmp_path / "inventory.py", "", browser_args(bookmark_folder=["Docs"]))


def test_browser_sync_imports_selected_resources_and_preserves_existing(monkeypatch, tmp_path):
    real_getuid = browser_sync.os.getuid
    monkeypatch.setattr(browser_sync.os, "getuid", real_getuid)
    monkeypatch.setattr(browser_sync, "assignment", lambda *_: ({"bookmarks": [{"name": "Existing", "url": "https://old.example"}]}, None))
    monkeypatch.setattr(browser_sync, "configured", lambda *_: [])
    monkeypatch.setattr(browser_sync, "discover_bookmarks", lambda *_: [
        {"name": "Existing", "url": "https://changed.example"}, {"name": "New", "url": "https://new.example"}])
    monkeypatch.setattr(browser_sync, "discover_search", lambda *_: {"Example": {"url": "https://example.org/?q={searchTerms}"}})
    monkeypatch.setattr(browser_sync, "normalize", lambda value: value)
    monkeypatch.setattr(browser_sync, "contains_secret", lambda _value: False)
    monkeypatch.setattr(browser_sync, "replace_value", lambda source, _key, value: source + json.dumps(value))
    reports = []
    monkeypatch.setattr(browser_sync, "report_discovery", lambda _args, message: reports.append(message))
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "search.json.mozlz4").write_bytes(b"synthetic-search-index")
    source = "group_data = {}\n"
    result = browser_sync.collect(tmp_path, tmp_path / "inventory.py", source,
                                  browser_args(bookmark_folder=["Docs"], search_engine=["Example"], browser_profile=profile))
    assert result.startswith(source)
    assert "https://old.example" in result and "https://new.example" in result
    assert "https://changed.example" not in result
    assert reports and "history" in reports[0]


def test_browser_sync_rejects_multiple_declarations_and_secret_data(monkeypatch, tmp_path):
    monkeypatch.setattr(browser_sync.os, "getuid", lambda: 1000)
    monkeypatch.setattr(browser_sync, "assignment", lambda *_: ({}, None))
    monkeypatch.setattr(browser_sync, "configured", lambda *_: ["one.py", "two.py"])
    args = browser_args(bookmark_folder=["Docs"], browser_profile=tmp_path)
    with pytest.raises(ValueError, match="declaring"):
        browser_sync.collect(tmp_path, tmp_path / "inventory.py", "", args)
    monkeypatch.setattr(browser_sync, "configured", lambda *_: [])
    monkeypatch.setattr(browser_sync, "discover_bookmarks", lambda *_: [])
    monkeypatch.setattr(browser_sync, "contains_secret", lambda _value: True)
    with pytest.raises(ValueError, match="credentials"):
        browser_sync.collect(tmp_path, tmp_path / "inventory.py", "", args)


def test_browser_sync_options_register_explicit_selection_flags():
    parser = argparse.ArgumentParser()
    browser_sync.options(parser)
    args = parser.parse_args(["--browser-profile", "/tmp/profile", "--bookmark-folder", "Docs",
                              "--search-engine", "Example"])
    assert args.bookmark_folder == ["Docs"] and args.search_engine == ["Example"]


def test_editor_merge_missing_recurses_and_adds_only_new_identities():
    current = {"keybindings": [{"key": "ctrl+a", "command": "one"}],
               "extensions": ["example.old"], "profiles": {"Dev": {"settings": {"font": 12}}}}
    additions = {"keybindings": [{"key": "ctrl+a", "command": "one"}, {"key": "ctrl+b", "command": "two"}],
                 "extensions": ["example.old", "example.new"],
                 "profiles": {"Dev": {"settings": {"font": 14, "tabs": 4}}}}
    merged = editor_sync.merge_missing(current, additions)
    assert merged["keybindings"] == [current["keybindings"][0], additions["keybindings"][1]]
    assert merged["extensions"] == ["example.old", "example.new"]
    assert merged["profiles"]["Dev"]["settings"] == {"font": 12, "tabs": 4}


def editor_args(**overrides):
    values = {"editor_keybindings": False, "editor_snippet": [], "editor_profile": [],
              "editor_user_dir": None, "verbose": False, "diff": True}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_editor_sync_no_selection_is_read_only_and_reports_discovery(monkeypatch):
    reports = []
    monkeypatch.setattr(editor_sync, "report_discovery", lambda _args, message: reports.append(message))
    source = "group_data = {}\n"
    assert editor_sync.collect(Path("/repo"), Path("/repo/inventory.py"), source, editor_args()) == source
    assert reports and "select keybindings" in reports[0]


def test_editor_sync_requires_unprivileged_user_and_unique_inventory_declaration(monkeypatch, tmp_path):
    monkeypatch.setattr(editor_sync.os, "getuid", lambda: 0)
    with pytest.raises(ValueError, match="editor account"):
        editor_sync.collect(tmp_path, tmp_path / "inventory.py", "", editor_args(editor_keybindings=True))
    monkeypatch.setattr(editor_sync.os, "getuid", lambda: 1000)
    monkeypatch.setattr(editor_sync, "assignment", lambda *_: ({}, None))
    monkeypatch.setattr(editor_sync, "configured", lambda *_: ["one.py", "two.py"])
    with pytest.raises(ValueError, match="declaring"):
        editor_sync.collect(tmp_path, tmp_path / "inventory.py", "", editor_args(editor_keybindings=True))


def test_editor_sync_imports_only_missing_values_and_rejects_secrets(monkeypatch, tmp_path):
    monkeypatch.setattr(editor_sync.os, "getuid", lambda: 1000)
    current = {"keybindings": [{"key": "ctrl+a", "command": "one"}]}
    monkeypatch.setattr(editor_sync, "assignment", lambda *_: (current, None))
    monkeypatch.setattr(editor_sync, "configured", lambda *_: [])
    monkeypatch.setattr(editor_sync, "discover", lambda *_: {"keybindings": [
        {"key": "ctrl+a", "command": "one"}, {"key": "ctrl+b", "command": "two"}]})
    monkeypatch.setattr(editor_sync, "contains_secret", lambda _value: False)
    monkeypatch.setattr(editor_sync, "normalize", lambda value: value)
    monkeypatch.setattr(editor_sync, "replace_value", lambda source, _key, value: source + json.dumps(value))
    reports = []
    monkeypatch.setattr(editor_sync, "report_discovery", lambda _args, message: reports.append(message))
    result = editor_sync.collect(tmp_path, tmp_path / "inventory.py", "group_data = {}\n",
                                 editor_args(editor_keybindings=True))
    assert "ctrl+a" in result and "ctrl+b" in result
    assert reports and "existing declarations retained" in reports[0]
    monkeypatch.setattr(editor_sync, "contains_secret", lambda _value: True)
    with pytest.raises(ValueError, match="sensitive"):
        editor_sync.collect(tmp_path, tmp_path / "inventory.py", "", editor_args(editor_keybindings=True))


def test_editor_sync_options_register_explicit_resource_selection_flags():
    parser = argparse.ArgumentParser()
    editor_sync.options(parser)
    args = parser.parse_args(["--editor-keybindings", "--editor-snippet", "python.json",
                              "--editor-profile", "Development", "--editor-user-dir", "/tmp/User"])
    assert args.editor_keybindings and args.editor_snippet == ["python.json"]
    assert args.editor_profile == ["Development"]
