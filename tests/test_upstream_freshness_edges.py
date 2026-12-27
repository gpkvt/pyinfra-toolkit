"""Upstream freshness parser and trust-boundary edge cases."""

import io
import json
from types import SimpleNamespace
from urllib import error

import pytest

from helpers import caddy_config, upstream_freshness as upstream

REPO = "example/plugin"
COMMIT = "a" * 40


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_redirect_handler_rejects_cross_origin_redirects():
    handler = upstream.NoRedirect()
    request = SimpleNamespace(full_url="https://api.github.com/private")
    with pytest.raises(error.HTTPError, match="Unexpected metadata redirect"):
        handler.redirect_request(request, io.BytesIO(), 302, "Found", {})


def test_read_small_handles_missing_symlink_nonfile_and_size_limit(tmp_path):
    missing = tmp_path / "missing"
    assert upstream.read_small(missing) is None
    target = write(tmp_path / "target", "private")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="Invalid"):
        upstream.read_small(link)
    with pytest.raises(ValueError, match="Invalid"):
        upstream.read_small(tmp_path)
    oversized = tmp_path / "oversized"
    oversized.write_bytes(b"x" * (upstream.MAX_METADATA + 1))
    with pytest.raises(ValueError, match="Invalid"):
        upstream.read_small(oversized)


def test_read_small_detects_opened_file_replacement(tmp_path, monkeypatch):
    path = write(tmp_path / "metadata", "original")
    real_open = upstream.os.open
    backup = path.with_name("original")
    def replace_before_open(filename, flags):
        path.rename(backup)
        path.write_text("replacement", encoding="utf-8")
        return real_open(filename, flags)
    monkeypatch.setattr(upstream.os, "open", replace_before_open)
    with pytest.raises(ValueError, match="changed concurrently"):
        upstream.read_small(path)


@pytest.mark.parametrize("url", [
    "http://api.github.com/repos/a/b", "https://evil.example/repos/a/b",
    "https://api.github.com.evil.example/repos/a/b", "https://user@api.github.com/repos/a/b",
])
def test_public_get_rejects_unapproved_hosts_and_schemes(url):
    with pytest.raises(ValueError, match="Unsupported"):
        upstream.public_get(url)


def test_public_get_disables_proxy_and_bounds_response(monkeypatch):
    captured = {}
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return None
        def read(self, size):
            captured["read_size"] = size
            return b"metadata"
    class Opener:
        def open(self, req, timeout):
            captured.update(url=req.full_url, headers=dict(req.header_items()), timeout=timeout)
            return Response()
    def build_opener(*handlers):
        captured["handlers"] = handlers
        return Opener()
    monkeypatch.setattr(upstream.request, "build_opener", build_opener)
    assert upstream.public_get("https://api.github.com/repos/example/plugin") == "metadata"
    assert captured["timeout"] == 10 and captured["read_size"] == upstream.MAX_METADATA + 1
    assert captured["headers"]["User-agent"] == "pyinfra-upstream-audit"
    assert any(isinstance(item, upstream.NoRedirect) for item in captured["handlers"])
    assert captured["handlers"][0].proxies == {}


def test_public_get_rejects_oversized_response(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return None
        def read(self, size):
            return b"x" * size
    monkeypatch.setattr(upstream.request, "build_opener", lambda *_: SimpleNamespace(open=lambda *_a, **_k: Response()))
    with pytest.raises(ValueError, match="Oversized"):
        upstream.public_get("https://proton.me/download/drive/cli/index.html")


@pytest.mark.parametrize("value", [None, "", "owner", "a/b/c", "bad name/repo", "a/../b", "x/" + "a" * 101])
def test_github_repository_rejects_noncanonical_names(value):
    with pytest.raises(ValueError):
        upstream.github_repository(value)


@pytest.mark.parametrize("document,expected", [
    ({"draft": False, "prerelease": False, "tag_name": "v1.2.3"}, "v1.2.3"),
    ({"draft": True, "prerelease": False, "tag_name": "v1.2.3"}, None),
    ({"draft": False, "prerelease": True, "tag_name": "v1.2.3"}, None),
    ({"draft": False, "prerelease": False, "tag_name": "../private"}, None),
])
def test_release_tag_uses_only_stable_safe_release_metadata(document, expected):
    assert upstream.release_tag(REPO, lambda _url: json.dumps(document)) == expected


def test_marker_and_proton_release_handle_pinned_invalid_and_ambiguous_values(tmp_path):
    marker = write(tmp_path / "marker", "v1.2.3\n")
    def get(_url):
        return json.dumps({"draft": False, "prerelease": False, "tag_name": "v1.2.3"})
    assert upstream.marker_release(marker, REPO, get) == "current"
    assert upstream.marker_release(write(tmp_path / "bad", "../secret"), REPO, get) == "unknown"
    assert upstream.proton_release(tmp_path, {"drive_cli_version": "1.2.3"}, get) == "pinned"
    assert upstream.proton_release(tmp_path, {"drive_cli_version": "latest"}, get) == "unknown"
    write(tmp_path / "usr/local/share/pyinfra/proton-drive-version", "1.2.3")
    page = "/drive/cli/1.2.4/linux-x64/proton-drive /drive/cli/1.2.5/linux-x64/proton-drive"
    assert upstream.proton_release(tmp_path, {}, lambda _url: page) == "unknown"
    assert upstream.proton_release(tmp_path, {}, lambda _url: "/drive/cli/1.2.4/linux-x64/proton-drive") == "different"


def test_caddy_release_pinned_and_invalid_dockerfile_metadata(tmp_path):
    key = next(iter(caddy_config.RELEASE_SOURCES))
    assert upstream.caddy_release(tmp_path, {key: "1.2.3"}, key, lambda *_: pytest.fail("No network")) == "pinned"
    assert upstream.caddy_release(tmp_path, {key: "bad"}, key, lambda *_: pytest.fail("No network")) == "unknown"
    assert upstream.caddy_release(tmp_path, {}, key, lambda *_: pytest.fail("No network")) == "unknown"


def test_git_origin_branch_and_packed_reference_validation(tmp_path):
    git = tmp_path / "clone/.git"
    write(git / "config", '[remote "origin"]\nurl = https://github.com/example/plugin.git\n')
    write(git / "HEAD", "ref: refs/heads/main\n")
    write(git / "packed-refs", COMMIT + " refs/heads/main\n")
    assert upstream.local_git_revision(git.parent, REPO) == ("main", COMMIT)
    (git / "refs/heads").mkdir(parents=True)
    write(git / "refs/heads/main", "bad-revision\n")
    assert upstream.local_git_revision(git.parent, REPO) is None
    (git / "refs/heads/main").unlink()
    write(git / "packed-refs", COMMIT + " refs/heads/main\n" + COMMIT + " refs/heads/main\n")
    assert upstream.local_git_revision(git.parent, REPO) is None


@pytest.mark.parametrize("head", [
    "detached-head\n", "ref: refs/heads/../private\n", "ref: refs/heads/a//b\n",
    "ref: refs/tags/v1.2.3\n",
])
def test_git_head_rejects_detached_or_unsafe_refs(tmp_path, head):
    git = tmp_path / ".git"
    write(git / "config", '[remote "origin"]\nurl = https://github.com/example/plugin.git\n')
    write(git / "HEAD", head)
    assert upstream.local_git_revision(tmp_path, REPO) is None


def test_git_origin_rejects_includes_and_mismatched_remote(tmp_path):
    git = tmp_path / ".git"
    write(git / "config", '[include "extra"]\npath = ../private\n[remote "origin"]\nurl = https://github.com/example/plugin.git\n')
    write(git / "HEAD", "ref: refs/heads/main\n")
    write(git / "refs/heads/main", COMMIT)
    assert upstream.local_git_revision(tmp_path, REPO) is None
    write(git / "config", '[remote "origin"]\nurl = https://github.com/other/project.git\n')
    assert upstream.local_git_revision(tmp_path, REPO) is None


def test_plugin_current_rejects_private_or_unexpected_api_evidence(tmp_path):
    git = tmp_path / ".git"
    write(git / "config", '[remote "origin"]\nurl = git@github.com:example/plugin.git\n')
    write(git / "HEAD", "ref: refs/heads/main\n")
    write(git / "refs/heads/main", COMMIT)
    prefix = "https://api.github.com/repos/example/plugin"
    private = {prefix: json.dumps({"private": True, "full_name": REPO, "default_branch": "main"})}
    assert upstream.plugin_current(tmp_path, REPO, private.__getitem__) == "unknown"
    bad_branch = {prefix: json.dumps({"private": False, "full_name": REPO, "default_branch": "main"}),
                  prefix + "/git/refs/heads/main": json.dumps({"ref": "refs/heads/other", "object": {"type": "commit", "sha": COMMIT}})}
    assert upstream.plugin_current(tmp_path, REPO, bad_branch.__getitem__) == "unknown"


def test_selected_plugins_respects_external_manager_and_filters_declarations(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    write(repo / "files/tmux/tmux.conf", "set -g @plugin 'example/tmux-plugin'\nset -g @plugin 'bad name/repo'\n")
    monkeypatch.delenv("ZPLUG_HOME", raising=False)
    monkeypatch.delenv("ZPLUG_REPOS", raising=False)
    monkeypatch.delenv("TMUX_PLUGIN_MANAGER_PATH", raising=False)
    result = upstream.selected_plugins({
        "zsh": True, "zplug_plugins": ["'example/zsh-plugin'", "not valid", "example/../bad"],
        "tmux": True,
    }, tmp_path / "home", repo)
    assert set(result) == {"example/zsh-plugin", "example/tmux-plugin"}
    monkeypatch.setenv("ZPLUG_HOME", "/external/zplug")
    monkeypatch.setenv("TMUX_PLUGIN_MANAGER_PATH", "/external/tpm")
    assert not upstream.selected_plugins({"zsh": True, "zplug_plugins": ["example/zsh-plugin"], "tmux": True},
                                          tmp_path / "home", repo)


@pytest.mark.parametrize("values,expected", [
    ([], "unknown"), (["current"], "current"), (["current", "unknown"], "unknown"),
    (["different", "unknown"], "different"), (["current", "current"], "current"),
])
def test_combined_preserves_uncertainty_and_confirmed_differences(values, expected):
    assert upstream.combined(values) == expected


def test_sablier_selection_requires_exact_managed_generated_files(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repository = tmp_path / "repo"
    settings = {"docker_sablier": {"enabled": False}}
    assert not upstream.sablier_selected(settings, home, repository)
    monkeypatch.setattr(upstream.docker_discovery, "simple_template", lambda *_: "expected\n")
    monkeypatch.setattr(upstream.docker_discovery, "file_metadata", lambda *_: True)
    project = home / ".docker/sablier"
    write(project / "sablier.yaml", "expected\n")
    write(project / "docker-compose.yml", "expected\n")
    settings["docker_sablier"]["enabled"] = True
    assert upstream.sablier_selected(settings, home, repository)
    write(project / "docker-compose.yml", "changed\n")
    assert not upstream.sablier_selected(settings, home, repository)


def test_project_image_rows_rejects_unexpected_and_incomplete_inspection(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(upstream.docker_discovery, "managed_units", lambda *_: {"project": None})
    monkeypatch.setattr(upstream.docker_config, "managed_service_names", lambda: {"project"})
    monkeypatch.setattr(upstream.docker_discovery, "container_rows",
                        lambda *_: {str(home / ".docker/project"): [("web", "id1")]})
    monkeypatch.setattr(upstream, "sablier_selected", lambda *_: False)
    configured = {"docker": {"project": {}}}

    unexpected = "\t".join(json.dumps(value) for value in ("other", "postgres:16", "sha256:" + "a" * 64))
    with pytest.raises(ValueError, match="Unexpected"):
        upstream.project_images(configured, home, tmp_path, lambda *_: unexpected)
    with pytest.raises(ValueError, match="Incomplete"):
        upstream.project_images(configured, home, tmp_path, lambda *_: "")
    invalid_reference = "\t".join(json.dumps(value) for value in ("id1", "localhost/private:latest", "sha256:" + "a" * 64))
    assert not upstream.project_images(configured, home, tmp_path, lambda *_: invalid_reference)
