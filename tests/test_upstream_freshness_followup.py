"""Cover upstream freshness image evidence and report orchestration branches."""

import json

import pytest

from helpers import upstream_freshness as upstream


IMAGE = "docker.io/library/postgres:16"
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64


def test_image_platform_accepts_json_tuple_and_uses_immutable_id_separator():
    calls = []
    output = '"linux"\t"amd64"\t"v1"\n'
    assert upstream.image_platform(DIGEST_A, lambda *args: calls.append(args) or output) == ("linux", "amd64", "v1")
    assert "--" in calls[0] and calls[0][-1] == DIGEST_A


@pytest.mark.parametrize("output", ["", '"linux"\t"amd64"', '"linux"\t1\t"v1"', "not-json\t" ])
def test_image_platform_rejects_malformed_or_nonstring_metadata(output):
    with pytest.raises((ValueError, TypeError)):
        upstream.image_platform(DIGEST_A, lambda *_: output)


def test_image_verdict_handles_classic_config_digest_and_bad_config_metadata():
    manifest = {"schemaVersion": 2, "config": {"digest": DIGEST_A}}
    raw = json.dumps(manifest).encode()
    digest = "sha256:" + __import__("hashlib").sha256(raw).hexdigest()
    assert upstream.image_verdict(digest, (manifest, digest), IMAGE, lambda *_: pytest.fail("No platform query")) == "current"
    assert upstream.image_verdict(DIGEST_A, (manifest, digest), IMAGE, lambda *_: pytest.fail("No platform query")) == "current"
    assert upstream.image_verdict(DIGEST_B, (manifest, digest), IMAGE, lambda *_: pytest.fail("No platform query")) == "different"
    assert upstream.image_verdict(DIGEST_B, ({"schemaVersion": 2, "config": {}}, digest),
                                  IMAGE, lambda *_: pytest.fail("No platform query")) == "unknown"


@pytest.mark.parametrize("index", [
    {"schemaVersion": 2, "manifests": []},
    {"schemaVersion": 2, "manifests": [{"digest": DIGEST_A, "platform": {"os": "linux", "architecture": "amd64"}},
                                       {"digest": DIGEST_B, "platform": {"os": "linux", "architecture": "amd64"}}]},
    {"schemaVersion": 2, "manifests": [{"digest": "invalid", "platform": {"os": "linux", "architecture": "amd64"}}]},
])
def test_image_verdict_rejects_missing_ambiguous_or_invalid_platform_descriptors(index):
    assert upstream.image_verdict(DIGEST_A, (index, DIGEST_B), IMAGE,
                                  lambda *_: '"linux"\t"amd64"\t""') == "unknown"


def test_image_verdict_selects_matching_variant_and_checks_child_manifest_digest():
    child = {"schemaVersion": 2, "config": {"digest": DIGEST_A}}
    raw_child = json.dumps(child).encode()
    child_digest = "sha256:" + __import__("hashlib").sha256(raw_child).hexdigest()
    index = {"schemaVersion": 2, "manifests": [
        {"digest": DIGEST_B, "platform": {"os": "linux", "architecture": "amd64", "variant": "v2"}},
        {"digest": child_digest, "platform": {"os": "linux", "architecture": "amd64", "variant": "v1"}},
    ]}
    calls = []
    def query(*args):
        calls.append(args)
        if args[0] == "/usr/bin/skopeo":
            return raw_child
        return '"linux"\t"amd64"\t"v1"'
    assert upstream.image_verdict(DIGEST_A, (index, DIGEST_B), IMAGE, query) == "current"
    assert any("docker://" + IMAGE.rsplit(":", 1)[0] + "@" + child_digest in call for call in calls)


def test_image_current_combines_multiple_local_image_evidence_and_pinned_shortcuts():
    raw = json.dumps({"schemaVersion": 2, "config": {"digest": DIGEST_A}}).encode()
    remote = "sha256:" + __import__("hashlib").sha256(raw).hexdigest()
    assert upstream.image_current(IMAGE, {DIGEST_A, DIGEST_B}, lambda *_: raw) == "different"
    assert upstream.image_current(IMAGE, {remote}, lambda *_: raw) == "current"
    assert upstream.image_current(IMAGE + "@sha256:" + "a" * 64, {DIGEST_A},
                                  lambda *_: pytest.fail("Pinned image should not query")) == "pinned"


def test_freshness_empty_selection_is_read_only_and_returns_no_rows(tmp_path):
    options = upstream.FreshnessOptions("fixture", tmp_path, [], [], lambda *_: pytest.fail("No query"))
    assert upstream.freshness({"username": "fixture", "homedir": str(tmp_path)}, tmp_path, options) == []


def test_freshness_caps_explicit_public_selection_before_any_query(tmp_path):
    images = [f"example/image-{index}:latest" for index in range(33)]
    options = upstream.FreshnessOptions("fixture", tmp_path, images, [], lambda *_: pytest.fail("No query"))
    with pytest.raises(ValueError, match="at most 32"):
        upstream.freshness({"username": "fixture", "homedir": str(tmp_path)}, tmp_path, options)


def test_application_rows_include_only_explicitly_enabled_release_checks(monkeypatch, tmp_path):
    monkeypatch.setattr(upstream, "marker_release", lambda *_: "current")
    monkeypatch.setattr(upstream, "proton_release", lambda *_: "pinned")
    monkeypatch.setattr(upstream, "caddy_release", lambda *_: "different")
    monkeypatch.setattr(upstream, "rclone_release", lambda *_: "unknown")
    configured = {
        "limusic": {"enabled": True},
        "proton": {"drive_cli": True},
        "caddy_enabled": True,
        "caddy_versions": {"caddy": "latest"},
        "backup": {"enabled": True, "backend": "restic", "target": "rclone", "install_rclone": True},
    }
    rows = upstream.application_rows(configured, tmp_path, tmp_path, lambda *_: "", lambda *_: "")
    assert ("limusic", "current") in rows
    assert ("proton-drive", "pinned") in rows
    assert ("caddy-version", "different") in rows
    assert ("rclone", "unknown") in rows
    assert not upstream.application_rows({"limusic": {"enabled": False}, "caddy_enabled": False}, tmp_path,
                                         tmp_path, lambda *_: pytest.fail("No query"), lambda *_: pytest.fail("No get"))
