"""Exercise public metadata comparison without real network or daemon access."""

import hashlib
import json

import pytest

from helpers import docker_discovery, upstream_freshness as upstream

IMAGE = "docker.io/library/postgres:16"
LOCAL = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
COMMIT = "d" * 40


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def test_platform_manifest_comparison_no_pull():
    inspect = ("/usr/bin/skopeo", "--command-timeout", "10s", "inspect", "--no-creds", "--tls-verify=true", "--raw")
    child = json.dumps({"schemaVersion": 2, "config": {"digest": LOCAL}}).encode()
    child_id = digest(child)
    index = json.dumps({"schemaVersion": 2, "manifests": [
        {"digest": child_id, "platform": {"os": "linux", "architecture": "amd64"}},
        {"digest": OTHER, "platform": {"os": "linux", "architecture": "arm64"}}]}).encode()
    index_id = digest(index)
    fmt = "{{json .Os}}\t{{json .Architecture}}\t{{json .Variant}}"
    platform = (*docker_discovery.DOCKER, "image", "inspect", "--format", fmt, "--", LOCAL)
    tag = (*inspect, "docker://" + IMAGE)
    selected = (*inspect, "docker://docker.io/library/postgres@" + child_id)
    replies = {
        tag: index,
        platform: '"linux"\t"amd64"\t""\n',
        (*platform[:-1], child_id): '"linux"\t"amd64"\t""\n',
        selected: child,
    }
    def query(*args):
        return replies[args]
    assert upstream.image_current(IMAGE, {LOCAL, child_id, index_id}, query) == "current"
    # A tag matching the entire index needs no local platform or child lookup.
    assert upstream.image_current(IMAGE, {index_id}, lambda *args: {tag: index}[args]) == "current"
    changed = json.dumps({"schemaVersion": 2, "config": {"digest": OTHER}}).encode()
    changed_id = digest(changed)
    replies[tag] = index.replace(child_id.encode(), changed_id.encode())
    replies[(*inspect, "docker://docker.io/library/postgres@" + changed_id)] = changed
    assert upstream.image_current(IMAGE, {LOCAL}, query) == "different"
    # Never trust a child whose bytes disagree with the index descriptor.
    replies[(*inspect, "docker://docker.io/library/postgres@" + changed_id)] = child
    assert upstream.image_current(IMAGE, {LOCAL}, query) == "unknown"
    replies[platform] = '"linux"\t"s390x"\t""\n'
    assert upstream.image_current(IMAGE, {LOCAL}, query) == "unknown"
    assert upstream.image_current(IMAGE, set(), lambda *_: pytest.fail("No network")) == "unknown"


def test_single_manifest_ids_and_exact_raw_bytes():
    raw = b'{\r\n"schemaVersion": 2, "config": {"digest": "' + LOCAL.encode() + b'"}}\r\n'
    def query(*args):
        assert args[0] == "/usr/bin/skopeo"
        assert args[-1] == "docker://" + IMAGE
        return raw
    assert upstream.image_current(IMAGE, {LOCAL, digest(raw)}, query) == "current"
    assert upstream.image_current(IMAGE, {OTHER}, query) == "different"
    assert upstream.image_current(IMAGE.split(":", maxsplit=1)[0] + "@" + OTHER, {LOCAL},
                                  lambda *_: pytest.fail("No network")) == "pinned"


def test_public_reference_validation():
    assert upstream.canonical_image("postgres:16") == IMAGE
    for value in ("localhost:5000/private/test:latest", "registry.example.test/private/test:latest",
                  "ghcr.io/a/../b:latest", "--privileged"):
        with pytest.raises(ValueError):
            upstream.canonical_image(value)


def test_plugin_origin_head_and_packed_refs(tmp_path):
    git = tmp_path / "plugin/.git"
    config = write(git / "config", '[remote "origin"]\nurl = https://github.com/example/plugin.git\n')
    head = write(git / "HEAD", "ref: refs/heads/main\n")
    refs = write(git / "packed-refs", COMMIT + " refs/heads/main\n")
    prefix = "https://api.github.com/repos/example/plugin"
    replies = {prefix: json.dumps({"private": False, "full_name": "example/plugin", "default_branch": "main"}),
               prefix + "/git/refs/heads/main": json.dumps({"ref": "refs/heads/main", "object": {"type": "commit", "sha": COMMIT}})}
    before = [path.read_bytes() for path in (config, head, refs)]
    assert upstream.plugin_current(git.parent, "example/plugin", replies.__getitem__) == "current"
    replies[prefix + "/git/refs/heads/main"] = json.dumps({"ref": "refs/heads/main", "object": {"type": "commit", "sha": "e" * 40}})
    assert upstream.plugin_current(git.parent, "example/plugin", replies.__getitem__) == "different"
    assert [path.read_bytes() for path in (config, head, refs)] == before
    config.write_text('[remote "origin"]\nurl = https://github.com/private/other.git\n', encoding="utf-8")
    assert upstream.plugin_current(git.parent, "example/plugin", lambda *_: pytest.fail("No network")) == "unknown"


def test_fixed_release_sources_and_unselected_public_names(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    write(home / ".local/opt/limusic/.release", "v1.2.3\n")
    root = tmp_path / "root"
    write(root / "usr/local/share/pyinfra/proton-drive-version", "1.2.3\n")
    config = {"username": "fixture", "homedir": str(home), "limusic": {"enabled": True},
              "proton": {"drive_cli": True}, "zsh": True, "zplug_plugins": ["'private/not-approved'"]}
    replies = {
        "https://api.github.com/repos/SimoHypers/limusic/releases/latest": json.dumps(
            {"draft": False, "prerelease": False, "tag_name": "v1.2.3"}),
        "https://proton.me/download/drive/cli/index.html": "/drive/cli/1.2.4/linux-x64/proton-drive",
    }
    options = upstream.FreshnessOptions(
        "fixture", tmp_path, [], ["example/unselected"],
        lambda *_: pytest.fail("Unexpected daemon query"), replies.__getitem__, root)
    rows = upstream.freshness(config, home, options)
    assert rows == [{"setting": "limusic", "status": "current"}, {"setting": "proton-drive", "status": "different"},
                    {"setting": "plugin:example/unselected", "status": "unknown"}]
    assert "private" not in repr(rows)
    with pytest.raises(ValueError):
        upstream.freshness(config, home, upstream.FreshnessOptions(
            "other-account", tmp_path, [], [], lambda *_: pytest.fail("No daemon"),
            lambda *_: pytest.fail("No network"), root))


def test_public_release_unavailable_is_unknown(tmp_path):
    marker = write(tmp_path / ".release", "v1.2.3")
    def unavailable(_url):
        raise OSError("synthetic-private-error")
    assert upstream.safe_check(upstream.marker_release, marker, "example/public", unavailable) == "unknown"


def test_mdmesh_fixed_release_source_only():
    projects = {"mdmesh": {name: {("ghcr.io/mdmesh-app/mdmesh-" + asset + ":1.2.3", LOCAL)}
                           for name, asset in (("server", "server"), ("caddy", "web"), ("supervisor", "supervisor"))}}
    def get(url):
        assert url == "https://api.github.com/repos/MDMesh-app/MDMesh/releases/latest"
        return json.dumps({"draft": False, "prerelease": False, "tag_name": "v1.2.3"})
    assert upstream.mdmesh_release({}, projects, get) == "current"
    projects["mdmesh"]["server"] = {("ghcr.io/mdmesh-app/mdmesh-server:1.2.2", LOCAL)}
    assert upstream.mdmesh_release({}, projects, get) == "different"
    assert upstream.mdmesh_release({"github_repo": "private/repository"}, projects, lambda *_: pytest.fail("No network")) == "unknown"
    assert upstream.mdmesh_release({"version": "1.2.3"}, {}, lambda *_: pytest.fail("No network")) == "pinned"


def test_projects_only_inspect_selected_managed_containers(tmp_path, monkeypatch):
    home = tmp_path / "home"
    managed = "a" * 64
    unrelated = "b" * 64
    monkeypatch.setattr(docker_discovery, "managed_units", lambda selected: {"miniflux": None, "forgejo": None} if selected == home else {})
    # Exercise the actual discovery parser and enforce the minimal read-only query.
    fields = ('{{json (.Label "com.docker.compose.project.working_dir")}}',
              '{{json (.Label "com.docker.compose.service")}}', '{{json .ID}}')
    listing = "\n".join("\t".join(map(json.dumps, row)) for row in (
        (str(home / ".docker/miniflux"), "db", managed),
        (str(home / ".docker/forgejo"), "forgejo", unrelated),
    ))
    replies = {
        (*docker_discovery.DOCKER, "ps", "--all", "--no-trunc", "--filter",
         "label=com.docker.compose.project.working_dir", "--format", "\t".join(fields)): listing,
        (*docker_discovery.DOCKER, "inspect", "--type", "container", "--format",
         docker_discovery.IMAGE_FORMAT, "--", managed): "\t".join(map(json.dumps, (managed, "postgres:16", LOCAL))),
    }

    def query(*args):
        return replies[args]
    projects = upstream.project_images({"docker": {"miniflux": {}}}, home, tmp_path, query)
    assert projects == {"miniflux": {"db": {(IMAGE, LOCAL)}}}
    assert upstream.local_images(projects) == {IMAGE: {LOCAL}}


@pytest.mark.parametrize("row", [
    ("/home/fixture/.docker/miniflux", "db"),
    ("/home/fixture/.docker/miniflux", "db", "short-id"),
    ("", "db", "a" * 64),
    ("/home/fixture/.docker/miniflux", "", "a" * 64),
    ("/home/fixture/.docker/miniflux", "db", None),
])
def test_container_discovery_rejects_incomplete_identity(row):
    """Missing or invalid identity evidence must never be treated as a match."""
    with pytest.raises(ValueError):
        docker_discovery.container_rows(lambda *_: "\t".join(map(json.dumps, row)))


def test_container_discovery_empty_listing():
    """An empty daemon response contains no managed containers."""
    assert not docker_discovery.container_rows(lambda *_: "")
