"""Browser resource validation, parser and atomic reconciliation edge cases."""

import io
import json
from pathlib import Path
import sqlite3
import struct

import pytest

from helpers import browser_resources as browser


def lz4_literal(document):
    payload = json.dumps(document).encode()
    remaining = len(payload) - 15
    extension = b""
    while remaining >= 255:
        extension += b"\xff"
        remaining -= 255
    extension += bytes([remaining]) if len(payload) >= 15 else b""
    token = bytes([min(len(payload), 15) << 4])
    return b"mozLz40\0" + struct.pack("<I", len(payload)) + token + extension + payload


@pytest.mark.parametrize("value", [None, "", "  ", "x" * 257, "token ghp_1234567890", "line\nbreak"])
def test_title_rejects_empty_oversized_or_secret_labels(value):
    assert not browser.title(value)


@pytest.mark.parametrize("value", [
    "javascript:alert(1)", "file:///etc/passwd", "https://user:pass@example.org",
    "https://example.org/?access_token=secret", "https://example.org/#signature=secret",
    "https://example.org/?q=ghp_1234567890", "https://example.org/" + "x" * 4100,
])
def test_checked_url_rejects_unsafe_schemes_credentials_and_sensitive_values(value):
    with pytest.raises(ValueError):
        browser.checked_url(value)


def test_checked_url_allows_http_bookmarks_but_requires_https_search():
    assert browser.checked_url("http://example.org/docs") == "http://example.org/docs"
    with pytest.raises(ValueError):
        browser.checked_url("http://example.org/?q={searchTerms}", search=True)


def test_bookmark_tree_rejects_duplicate_names_extra_fields_and_depth():
    with pytest.raises(ValueError, match="ambiguous"):
        browser.bookmark_entries([{"name": "same", "url": "https://a.example"},
                                  {"name": "same", "url": "https://b.example"}])
    with pytest.raises(ValueError, match="Unsupported"):
        browser.bookmark_entries([{"name": "bad", "url": "https://a.example", "extra": True}])
    nested = [{"name": "folder", "children": []}]
    for _ in range(21):
        nested = [{"name": "folder", "children": nested}]
    with pytest.raises(ValueError, match="Invalid bookmark tree"):
        browser.bookmark_entries(nested)


@pytest.mark.parametrize("entries", [
    [], {"bad": {"url": "https://example.org/?q={searchTerms}", "unknown": True}},
    {"bad": {"url": "https://example.org/search"}},
    {"bad": {"url": "https://example.org/?q={searchTerms}", "alias": "bad alias"}},
    {"one": {"url": "https://example.org/?q={searchTerms}", "alias": "same"},
     "two": {"url": "https://example.org/?q={searchTerms}", "alias": "same"}},
    {"bad": {"url": "https://example.org/?q={searchTerms}", "post_data": "token=ghp_1234567890&query={searchTerms}"}},
    {"bad": {"url": "https://example.org/?q={searchTerms}", "post_data": "query=missing"}},
])
def test_search_entries_rejects_unsupported_or_sensitive_definitions(entries):
    with pytest.raises(ValueError):
        browser.search_entries(entries)


def test_search_entries_accepts_post_with_unique_alias():
    entry = {"url": "https://example.org/search", "post_data": "q={searchTerms}", "alias": "ex"}
    assert browser.search_entries({"Example": entry}) == {"Example": entry}


def test_normalize_rejects_unknown_top_level_policy_settings():
    with pytest.raises(ValueError):
        browser.normalize({"history": True})


def test_unique_object_rejects_duplicate_json_keys():
    with pytest.raises(ValueError, match="Duplicate"):
        json.loads('{"policies": {}, "policies": {}}', object_pairs_hook=browser.unique_object)


def test_merge_bookmarks_recurses_and_refuses_ambiguous_or_conflicting_entries():
    existing = [{"name": "Folder", "children": [{"name": "A", "url": "https://a.example"}]}]
    wanted = [{"name": "Folder", "children": [{"name": "B", "url": "https://b.example"}]}]
    merged = browser.merge_bookmarks(existing, wanted)
    assert [entry["name"] for entry in merged[0]["children"]] == ["A", "B"]
    with pytest.raises(ValueError, match="Ambiguous"):
        browser.merge_bookmarks([{"name": "Folder"}, {"name": "Folder"}], wanted)
    with pytest.raises(ValueError, match="Conflicting"):
        browser.merge_bookmarks([{"name": "Folder", "url": "https://old.example"}], wanted)


@pytest.mark.parametrize("original", [
    "[]", '{"other": {}}', '{"policies": []}',
    '{"policies": {"ManagedBookmarks": "not-a-list"}}',
    '{"policies": {"SearchEngines": {"Add": "not-a-list"}}}',
])
def test_merge_policy_rejects_malformed_existing_policy(original):
    with pytest.raises(ValueError):
        browser.merge_policy(original, {
            "bookmarks": [{"name": "Docs", "url": "https://docs.example"}],
            "search_engines": {"Docs": {"url": "https://docs.example/?q={searchTerms}"}},
        })


def test_merge_policy_refuses_duplicate_or_conflicting_search_aliases():
    settings = {"search_engines": {"New": {"url": "https://example.org/?q={searchTerms}", "alias": "ex"}}}
    with pytest.raises(ValueError, match="alias"):
        browser.merge_policy(json.dumps({"policies": {"SearchEngines": {"Add": [
            {"Name": "Existing", "URLTemplate": "https://old.example/?q={searchTerms}", "Alias": "ex"}]}}}), settings)
    duplicate = {"policies": {"SearchEngines": {"Add": [
        {"Name": "New", "URLTemplate": "https://example.org/?q={searchTerms}"},
        {"Name": "New", "URLTemplate": "https://example.org/?q={searchTerms}"}]}}}
    with pytest.raises(ValueError, match="Conflicting"):
        browser.merge_policy(json.dumps(duplicate), settings)


def test_safe_file_rejects_links_hardlinks_and_oversized_files(tmp_path):
    target = tmp_path / "target"
    target.write_text("data", encoding="utf-8")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="Unsafe"):
        browser.safe_file(link)
    hardlink = tmp_path / "hardlink"
    hardlink.hardlink_to(target)
    with pytest.raises(ValueError, match="Unsafe"):
        browser.safe_file(hardlink)
    large = tmp_path / "large"
    large.write_bytes(b"12345")
    with pytest.raises(ValueError, match="Unsafe"):
        browser.safe_file(large, maximum=4)


def test_safe_file_rejects_foreign_owner(tmp_path, monkeypatch):
    path = tmp_path / "profile"
    path.write_text("data", encoding="utf-8")
    real_getuid = browser.os.getuid
    monkeypatch.setattr(browser.os, "getuid", lambda: real_getuid() + 1)
    with pytest.raises(ValueError, match="Unsafe"):
        browser.safe_file(path)


def test_reconcile_empty_preview_and_atomic_create_noop(tmp_path):
    path = tmp_path / "distribution" / "policies.json"
    path.parent.mkdir(mode=0o700)
    assert not browser.reconcile(path, {})
    assert not path.exists()
    settings = {"bookmarks": [{"name": "Docs", "url": "https://docs.example"}]}
    assert browser.reconcile(path, settings)
    assert not path.exists()
    assert browser.reconcile(path, settings, apply=True)
    assert path.exists() and path.stat().st_mode & 0o777 == 0o644
    before = path.stat().st_mtime_ns
    assert not browser.reconcile(path, settings, apply=True)
    assert path.stat().st_mtime_ns == before
    assert not list(path.parent.glob(".pyinfra-policy-*"))


def test_reconcile_refuses_concurrent_replacement_and_cleans_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "distribution" / "policies.json"
    path.parent.mkdir(mode=0o700)
    path.write_text('{"policies": {}}', encoding="utf-8")
    real_replace = browser.os.replace
    def race(_source, _destination):
        path.write_text('{"policies": {"unrelated": true}}', encoding="utf-8")
        raise ValueError("synthetic concurrent update")
    monkeypatch.setattr(browser.os, "replace", race)
    with pytest.raises(ValueError, match="concurrent"):
        browser.reconcile(path, {"bookmarks": [{"name": "Docs", "url": "https://docs.example"}]}, apply=True)
    assert json.loads(path.read_text(encoding="utf-8"))["policies"]["unrelated"] is True
    assert not list(path.parent.glob(".pyinfra-policy-*"))
    monkeypatch.setattr(browser.os, "replace", real_replace)


def test_discover_bookmarks_requires_unique_folder_and_closed_database(tmp_path):
    path = tmp_path / "places.sqlite"
    with sqlite3.connect(path) as database:
        database.executescript(
            "CREATE TABLE moz_bookmarks(id INTEGER,parent INTEGER,type INTEGER,title TEXT,guid TEXT,fk INTEGER,position INTEGER);"
            "CREATE TABLE moz_places(id INTEGER,url TEXT);"
            "INSERT INTO moz_bookmarks VALUES(1,0,2,'Docs','folder1',NULL,0),(2,0,2,'Docs','folder2',NULL,1);"
        )
    with pytest.raises(ValueError, match="unique"):
        browser.discover_bookmarks(path, ["Docs"])
    Path(str(path) + "-wal").write_bytes(b"pending")
    with pytest.raises(ValueError, match="Close the browser"):
        browser.discover_bookmarks(path, ["folder1"])


@pytest.mark.parametrize("source", [
    b"invalid", b"mozLz40\0", b"mozLz40\0" + struct.pack("<I", browser.MAX_BYTES + 1),
    b"mozLz40\0" + struct.pack("<I", 2) + b"0abc",
    b"mozLz40\0" + struct.pack("<I", 15) + b"\xf0",
    b"mozLz40\0" + struct.pack("<I", 4) + b"\x00\x00\x00",
    b"mozLz40\0" + struct.pack("<I", 5) + b"\x10x",
])
def test_decompress_search_rejects_malformed_or_oversized_blocks(source):
    with pytest.raises(ValueError):
        browser.decompress_search(source)


def test_search_discovery_rejects_builtin_ambiguous_and_unsupported_engines():
    builtin = lz4_literal({"engines": [{"_name": "Example", "_loadPath": "[app]", "_urls": [{"template": "https://example.org/?q={searchTerms}"}]}]})
    with pytest.raises(ValueError, match="unique"):
        browser.discover_search(builtin, ["Example"])
    duplicate = lz4_literal({"engines": [
        {"_name": "Example", "_loadPath": "[user]", "_urls": [{"template": "https://example.org/?q={searchTerms}"}]},
        {"_name": "Example", "_loadPath": "[policy]", "_urls": [{"template": "https://example.org/?q={searchTerms}"}]},
    ]})
    with pytest.raises(ValueError, match="unique"):
        browser.discover_search(duplicate, ["Example"])
    multiple = lz4_literal({"engines": [{"_name": "Example", "_loadPath": "[user]", "_urls": [
        {"template": "https://example.org/?q={searchTerms}"},
        {"template": "https://example.org/other?q={searchTerms}"}]}]})
    with pytest.raises(ValueError, match="Unsupported"):
        browser.discover_search(multiple, ["Example"])


def test_search_parameters_and_engine_entry_preserve_template_and_method():
    get_source = lz4_literal({"engines": [{
        "_name": "Example", "_loadPath": "[user]", "_definedAliases": ["ex"],
        "_urls": [{"template": "https://example.org/find?lang=en#results", "params": [
            {"name": "q", "value": "{searchTerms}"}, {"name": "source", "value": "browser"}]}],
    }]})
    assert browser.discover_search(get_source, ["Example"]) == {
        "Example": {"url": "https://example.org/find?lang=en&q={searchTerms}&source=browser#results", "alias": "ex"}}
    post_source = lz4_literal({"engines": [{
        "_name": "Post", "_loadPath": "[policy]", "_metaData": {"alias": "post"},
        "_urls": [{"template": "https://example.org/search", "method": "POST",
                   "params": [{"name": "q", "value": "{searchTerms}"}]}],
    }]})
    assert browser.discover_search(post_source, ["Post"]) == {
        "Post": {"url": "https://example.org/search", "post_data": "q={searchTerms}", "alias": "post"}}
    unsupported = lz4_literal({"engines": [{
        "_name": "Bad", "_loadPath": "[user]",
        "_urls": [{"template": "https://example.org/search", "method": "PUT"}],
    }]})
    with pytest.raises(ValueError, match="Unsupported"):
        browser.discover_search(unsupported, ["Bad"])


def test_search_parameters_rejects_dynamic_or_malformed_entries():
    for params in ("not-a-list", [{"name": "q", "value": "x", "extra": True}]):
        source = lz4_literal({"engines": [{
            "_name": "Bad", "_loadPath": "[user]",
            "_urls": [{"template": "https://example.org/search?q={searchTerms}", "params": params}],
        }]})
        with pytest.raises(ValueError):
            browser.discover_search(source, ["Bad"])
