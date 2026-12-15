"""Verify browser resources on isolated policy and saved profile fixtures."""

import json
import sqlite3
import struct

import pytest

from helpers import browser_resources as browser


def test_policy_merges_preserve_unrelated_state(tmp_path):
    path = tmp_path / "policies.json"
    original = {"policies": {"DisableAppUpdate": True, "SearchEngines": {"Default": "Existing", "Add": [
        {"Name": "Existing", "URLTemplate": "https://example.test/?q={searchTerms}"}]},
        "ManagedBookmarks": [{"name": "Existing", "url": "https://example.test"}]}}
    path.write_text(json.dumps(original), encoding="utf-8")
    wanted = {"bookmarks": [{"name": "Docs", "url": "https://example.org/docs"}],
              "search_engines": {"New": {"url": "https://example.org/?q={searchTerms}", "alias": "ex"}}}
    before = path.read_bytes()
    assert browser.reconcile(path, wanted)
    assert path.read_bytes() == before
    assert browser.reconcile(path, wanted, apply=True)
    result = json.loads(path.read_text(encoding="utf-8"))["policies"]
    assert result["DisableAppUpdate"] and result["SearchEngines"]["Default"] == "Existing"
    assert result["ManagedBookmarks"][0] == original["policies"]["ManagedBookmarks"][0]
    assert result["ManagedBookmarks"][1]["children"] == wanted["bookmarks"]
    assert not browser.reconcile(path, wanted, apply=True)


def test_bookmarks_read_only(tmp_path):
    path = tmp_path / "places.sqlite"
    with sqlite3.connect(path) as database:
        database.executescript(
            "CREATE TABLE moz_bookmarks(id INTEGER,parent INTEGER,type INTEGER,title TEXT,guid TEXT,fk INTEGER,position INTEGER);"
            "CREATE TABLE moz_places(id INTEGER,url TEXT);"
            "INSERT INTO moz_places VALUES(1,'https://example.org/docs'),(2,'https://private.example/history');"
            "INSERT INTO moz_bookmarks VALUES(1,0,2,'Docs','folder',NULL,0),(2,1,1,'Example','book',1,0);"
        )
    before = path.read_bytes()
    assert browser.discover_bookmarks(path, ["Docs"]) == [{"name": "Docs", "children": [
        {"name": "Example", "url": "https://example.org/docs"}]}]
    assert path.read_bytes() == before


def moz_lz4(document):
    """Build a literal-only Mozilla LZ4 fixture."""
    payload = json.dumps(document).encode()
    remaining = len(payload) - 15
    return b"mozLz40\0" + struct.pack("<I", len(payload)) + b"\xf0" + b"\xff" * (remaining // 255) + bytes([remaining % 255]) + payload


def test_search_discovery_excludes_generated_metadata():
    data = moz_lz4({"engines": [{"_name": "Example", "_loadPath": "[user]",
                                "_urls": [{"template": "https://example.org/search", "params": [
                                    {"name": "q", "value": "{searchTerms}"}]}], "_metaData": {"alias": "ex", "private": "SYNTHETIC_ABC123"}}]})
    assert browser.discover_search(data, ["Example"]) == {"Example": {
        "url": "https://example.org/search?q={searchTerms}", "alias": "ex"}}


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://user:pass@example.org",
                                  "https://example.org/?token=SYNTHETIC_ABC123"])
def test_sensitive_bookmarks_are_refused(url):
    with pytest.raises(ValueError) as error:
        browser.normalize({"bookmarks": [{"name": "Bad", "url": url}]})
    assert "SYNTHETIC_ABC123" not in str(error.value)
