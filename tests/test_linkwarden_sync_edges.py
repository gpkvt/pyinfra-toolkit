"""Regression tests for Linkwarden synchronization failure and fallback behavior."""
# pylint: disable=protected-access,redefined-outer-name
import runpy
import sys
import types
from pathlib import Path

import pytest

from test_linkwarden_bookmarks import SPEC, loaded_module  # pylint: disable=unused-import


def test_repeated_pagination_cursor_fails_closed(loaded_module, monkeypatch):
    calls = []

    def response(url, _token):
        calls.append(url)
        return {"data": {"links": [{"id": 1}], "nextCursor": 7}}

    monkeypatch.setattr(loaded_module, "api_json", response)
    with pytest.raises(RuntimeError, match="cursor repeated"):
        loaded_module.fetch_links("https://links.example", "token")
    assert calls == ["https://links.example/api/v1/search",
                     "https://links.example/api/v1/search?cursor=7"]


@pytest.mark.parametrize("failure", ["oversized", "unavailable"])
def test_discovery_falls_back_to_conventional_icon(loaded_module, monkeypatch, failure):
    class Response:
        headers = {"Content-Type": "text/html"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size):
            return b"x" * size

    def request(*_args, **_kwargs):
        if failure == "unavailable":
            raise OSError("offline")
        return Response()

    monkeypatch.setattr(loaded_module.urllib.request, "urlopen", request)
    assert loaded_module.discover_favicon_urls("https://example.test/page") == [
        "https://example.test/favicon.ico",
    ]


def test_download_image_network_failure_returns_no_icon(loaded_module, monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise OSError("offline")

    monkeypatch.setattr(loaded_module.urllib.request, "urlopen", unavailable)
    assert loaded_module._download_image("https://example.test/icon") is None


@pytest.mark.parametrize("fallback", [None, (b"png", ".png")], ids=["unavailable", "available"])
def test_icon_fallback_uses_token_only_for_linkwarden(loaded_module, monkeypatch, tmp_path, fallback):
    target = "https://example.test/page"
    urls = ["https://example.test/first.png", "https://example.test/favicon.ico"]
    monkeypatch.setattr(loaded_module, "discover_favicon_urls", lambda _url: urls)
    requests = []

    def download(url, headers=None):
        requests.append((url, headers))
        return fallback if url.startswith("https://links.example/api/") else None

    monkeypatch.setattr(loaded_module, "_download_image", download)
    cache = {}
    result = loaded_module.download_favicon(
        "https://links.example", target, "synthetic-token", tmp_path / "icons/unused.ico",
        icon_cache=cache,
    )
    assert requests[:2] == [(url, None) for url in urls]
    assert requests[2] == (
        "https://links.example/api/v1/getFavicon?url=https%3A%2F%2Fexample.test%2Fpage",
        {"Authorization": "Bearer synthetic-token", "Accept": "image/*"},
    )
    if fallback:
        assert result == "/icons/" + loaded_module.favicon_filename(target, ".png")
        assert (tmp_path / "icons" / Path(result).name).read_bytes() == b"png"
        assert cache == {"https://example.test": result}
    else:
        assert result is None and not cache
        assert not list((tmp_path / "icons").iterdir())


def test_disk_cached_icon_populates_memory_cache(loaded_module, monkeypatch, tmp_path):
    target = "https://example.test/page"
    name = loaded_module.favicon_filename(target, ".png")
    (tmp_path / name).write_bytes(b"existing")
    monkeypatch.setattr(loaded_module, "discover_favicon_urls",
                        lambda *_args: pytest.fail("cached icon must not be fetched"))
    cache = {}
    assert loaded_module.download_favicon(
        "https://links.example", target, "token", tmp_path / "unused.ico", icon_cache=cache,
    ) == f"/icons/{name}"
    assert cache == {"https://example.test": f"/icons/{name}"}


def test_icon_created_during_download_is_not_rewritten(loaded_module, monkeypatch, tmp_path):
    target = "https://example.test/page"
    name = loaded_module.favicon_filename(target, ".png")
    final = tmp_path / name
    monkeypatch.setattr(loaded_module, "discover_favicon_urls", lambda _url: [target])

    def download(_url):
        final.write_bytes(b"png")
        return b"png", ".png"

    monkeypatch.setattr(loaded_module, "_download_image", download)
    monkeypatch.setattr(loaded_module.os, "replace",
                        lambda *_args: pytest.fail("identical icon must not be replaced"))
    assert loaded_module.download_favicon(
        "https://links.example", target, "token", tmp_path / "unused.ico",
    ) == f"/icons/{name}"
    assert final.read_bytes() == b"png"


def test_invalid_bookmark_records_are_skipped_before_icon_download(loaded_module, monkeypatch, tmp_path):
    links = [
        None, {"type": "file"},
        {"type": "url", "url": "file:///tmp/local", "collection": {"name": "Reading"}},
        {"type": "url", "url": "https://no-title.example", "name": " ", "collection": {}},
        {"type": "url", "url": "https://no-collection.example", "collection": None},
        {"type": "url", "url": "https://no-category.example", "collection": {"name": " "}},
    ]
    monkeypatch.setattr(loaded_module, "download_favicon",
                        lambda *_args, **_kwargs: pytest.fail("invalid bookmark must not fetch icons"))
    assert loaded_module.build_bookmark_groups(
        links, "https://links.example", "token", tmp_path,
        blacklist=[None], exclude_categories=[None, " "],
    ) == []


def test_service_icon_discovery_skips_invalid_entries_and_respects_preview(loaded_module, monkeypatch, tmp_path):
    services = [
        None, {"Not a list": {}}, {"Services": [
            None, {"Invalid": 42}, {"No URL": {}},
            {"Local": {"href": "file:///tmp/local"}},
            {"Valid": {"href": "https://example.test"}},
        ]},
    ]
    calls = []

    def unavailable(_base, url, *_args, **_kwargs):
        calls.append(url)

    monkeypatch.setattr(loaded_module, "download_favicon", unavailable)
    assert loaded_module.collect_service_favicons(
        services, "https://links.example", "token", tmp_path, download_icons=False,
    ) == {}
    assert not calls
    assert loaded_module.collect_service_favicons(
        services, "https://links.example", "token", tmp_path,
    ) == {}
    assert calls == ["https://example.test"]


@pytest.mark.parametrize("source, message", [
    ("other = {}\n", "Could not locate docker"),
    ("docker = {}\n", "Could not locate Homepage services"),
    ('docker = {"homepage": {"services": [None, {"Bad": 1}, {"Good": [None, '
     '{"Other": {}}, {"Target": 1}, {"Valid": {}}]}]}}\n', "Could not update all"),
])
def test_service_reference_update_rejects_missing_or_malformed_inventory(
    loaded_module, tmp_path, source, message,
):
    config = tmp_path / "@local.py"
    config.write_text(source, encoding="utf-8")
    assert loaded_module.update_service_icon_references(config, {}) is False
    with pytest.raises(RuntimeError, match=message):
        loaded_module.update_service_icon_references(
            config, {"Target": "/icons/new.png", "Valid": "/icons/valid.png"},
        )
    assert config.read_text(encoding="utf-8") == source


def test_bookmark_update_rejects_reversed_markers(loaded_module, tmp_path):
    config = tmp_path / "@local.py"
    source = f"{loaded_module.END}\n{loaded_module.BEGIN}\n"
    config.write_text(source, encoding="utf-8")
    with pytest.raises(RuntimeError, match="out of order"):
        loaded_module.update_managed_bookmarks(config, [])
    assert config.read_text(encoding="utf-8") == source


@pytest.mark.parametrize("docker, message", [
    ({"homepage": {}}, "docker.linkwarden is missing"),
    ({"linkwarden": {}}, "docker.homepage is missing"),
])
def test_sync_settings_require_both_services(loaded_module, docker, message):
    with pytest.raises(ValueError, match=message):
        loaded_module.resolve_sync_settings({"docker": docker}, {})


@pytest.mark.parametrize("domain", ["links.example/", "https://links.example/"])
def test_cli_lists_links_without_sync(loaded_module, monkeypatch, tmp_path, capsys, domain):
    script = tmp_path / "scripts/sync-linkwarden.py"
    monkeypatch.setattr(loaded_module, "__file__", str(script))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", [str(script), "--list-links"])
    monkeypatch.setattr(loaded_module.runpy, "run_path", lambda _path: {
        "docker": {"linkwarden": {"domain": domain}, "homepage": {}},
    })
    monkeypatch.setattr(loaded_module.subprocess, "run", lambda *_args, **_kwargs:
                        types.SimpleNamespace(stdout='{"docker": {"linkwarden": {"api_key": "test-token"}}}'))
    common = types.ModuleType("common")
    common.select_host_secrets = lambda document, _host: document
    monkeypatch.setitem(sys.modules, "common", common)
    monkeypatch.setattr(loaded_module, "list_links", lambda base, token: f"{base} {token == 'test-token'}")
    monkeypatch.setattr(loaded_module, "synchronize", lambda *_args, **_kwargs:
                        pytest.fail("listing must not synchronize"))
    loaded_module.main()
    assert capsys.readouterr().out == "https://links.example True\n"
    assert not list(tmp_path.iterdir())


def test_cli_missing_configuration_errors_without_sync(loaded_module, monkeypatch, tmp_path, capsys):
    script = tmp_path / "scripts/sync-linkwarden.py"
    monkeypatch.setattr(loaded_module, "__file__", str(script))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", [str(script), "--write"])
    monkeypatch.setattr(loaded_module.runpy, "run_path", lambda _path: {})
    monkeypatch.setattr(loaded_module.subprocess, "run", lambda *_args, **_kwargs:
                        types.SimpleNamespace(stdout="{}"))
    common = types.ModuleType("common")
    common.select_host_secrets = lambda document, _host: document
    monkeypatch.setitem(sys.modules, "common", common)
    monkeypatch.setattr(loaded_module, "synchronize", lambda *_args, **_kwargs:
                        pytest.fail("invalid settings must not synchronize"))
    with pytest.raises(SystemExit) as exc:
        loaded_module.main()
    assert exc.value.code == 2
    assert "docker.linkwarden is missing" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_cli_entrypoint_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(SPEC.origin), "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(SPEC.origin, run_name="__main__")
    assert exc.value.code == 0
    assert "--list-links" in capsys.readouterr().out
