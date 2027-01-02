"""Docker images follow the newest supported version without breaking existing databases."""

import importlib.util
import json
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

from helpers import docker_service_config, forgejo_release, postgres_major

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("docker_version_wizard", ROOT / "scripts/docker/_common.py")
wizard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wizard)

# Each exception is the newest version supported by the application using it.
FIXED = {
    "appflowyinc/minio": "AppFlowy publishes one MinIO release",
    "docker.io/apache/tika": "Paperless-ngx needs Tika 3, which has no moving tag",
    "getmeili/meilisearch": "Linkwarden ships with this Meilisearch release",
    "quay.io/minio/minio": "MinIO publishes no newer image",
}


def probe(path):
    """Run the real database check against a local directory."""
    result = subprocess.run(
        ["sh", "-c", postgres_major.postgres_major_command(str(path))],
        capture_output=True, text=True, check=False, timeout=10,
    )
    return result.stdout.strip()


def answering(monkeypatch, module, *answers):
    """Return fixed command output and record the commands."""
    commands, pending = [], iter(answers)

    def command_output(_host, command, **_kwargs):
        commands.append(command)
        return next(pending)
    monkeypatch.setattr(module, "command_output", command_output)
    return commands


def test_only_documented_images_use_an_exact_release():
    """An exact release stays behind unless the application requires it."""
    sources = [*ROOT.glob("templates/docker/*/docker-compose.yml.j2"), ROOT / "helpers/docker_service_config.py"]
    exact = set()
    for source in sources:
        for image, tag in re.findall(r"([\w./-]+/[\w.-]+|\b[a-z-]+):(v?\d+\.\d+[\w.-]*|RELEASE[\w.-]+)",
                                     "\n".join(line for line in source.read_text(encoding="utf-8").splitlines()
                                               if "image" in line)):
            assert tag
            exact.add(image)
        assert "@sha256:" not in source.read_text(encoding="utf-8")
    assert exact == set(FIXED)


def test_probe_distinguishes_new_existing_and_unknown_databases(tmp_path):
    assert probe(tmp_path / "absent") == "new"
    directory = tmp_path / "it's here"
    directory.mkdir()
    assert probe(directory) == "new"
    (directory / "PG_VERSION").write_text("16\n", encoding="utf-8")
    assert probe(directory) == "16"
    (directory / "PG_VERSION").unlink()
    (directory / "base").mkdir()
    assert probe(directory) == "unknown"


@pytest.mark.parametrize(("found", "requested", "expected"), [
    ("new", None, docker_service_config.POSTGRES_MAJOR), ("new", 17, 17),
    ("16\n", None, 16), ("16", 16, 16), ("19", None, 19),
])
def test_existing_databases_keep_their_major_version(monkeypatch, found, requested, expected):
    answering(monkeypatch, postgres_major, found)
    assert postgres_major.deployed_postgres_major(object(), "nextcloud", "/data", requested) == expected


@pytest.mark.parametrize(("found", "requested", "message"), [
    ("16", 18, "uses PostgreSQL 16, but PostgreSQL 18 is configured"),
    ("unknown", None, "Cannot determine"), ("", None, "Cannot determine"), ("", 18, "Cannot determine"),
])
def test_mismatched_or_unreadable_databases_stop_the_deployment(monkeypatch, found, requested, message):
    answering(monkeypatch, postgres_major, found)
    with pytest.raises(ValueError, match=message):
        postgres_major.deployed_postgres_major(object(), "nextcloud", "/data", requested)


@pytest.mark.parametrize(("image", "major"), [
    ("postgres:16-alpine", 16), ("postgres:17.2", 17), ("docker.io/library/postgres:18", 18),
    ("registry.test:5000/postgres:16-alpine@sha256:" + "a" * 64, 16),
    ("postgres:alpine", None), ("postgres", None), ("registry.test:5000/postgres", None), (None, None),
])
def test_major_version_is_read_from_the_image_tag(image, major):
    assert postgres_major.image_major(image) == major


@pytest.mark.parametrize(("service", "options"), [
    ("huginn", {"domain": "huginn.example.test"}), ("nextcloud", {}), ("paperless", {}), ("miniflux", {}),
])
def test_services_deploy_the_version_of_their_database(pyinfra_task_harness, monkeypatch, service, options):
    """The task reads the database version and passes it to the Compose template."""
    harness = pyinfra_task_harness
    deployed = []
    monkeypatch.setitem(sys.modules, "tasks.docker", types.SimpleNamespace(
        ensure_numeric_directory=lambda *_args, **_kwargs: None,
        deploy_docker_service=lambda **kwargs: deployed.append(kwargs),
    ))
    secret = "synthetic-" + "x" * 40
    names = ("postgres_password", "admin_user", "admin_username", "admin_password", "onlyoffice_jwt_secret",
             "secret_key", "app_secret_token", "seed_password", "invitation_code")
    monkeypatch.setattr(harness.host, "toolkit_secrets",
                        {"docker": {service: dict.fromkeys(names, secret)}}, raising=False)
    original = harness.host.get_fact
    monkeypatch.setattr(harness.host, "get_fact", lambda fact, *args, **kwargs: (
        "16" if args and "PG_VERSION" in args[0] else original(fact, *args, **kwargs)))
    harness.load(f"docker/{service}.py", {"docker": {service: options}})
    assert deployed[0].get("postgres_version", deployed[0].get("postgres_image")) in (16, "postgres:16-alpine")


def test_forgejo_follows_the_highest_stable_major(monkeypatch):
    """Later patches of an older line and release candidates do not count."""
    commands = answering(monkeypatch, forgejo_release, "v15.0.9\nv18.0.1\nv17.0.3\nnightly\n", "")
    assert forgejo_release.newest_forgejo_image(object(), "/home/o'x/compose.yml").endswith("/forgejo:18")
    assert len(commands) == 2


@pytest.mark.parametrize(("tags", "deployed", "major"), [
    ("", "", forgejo_release.FALLBACK_MAJOR),
    ("", "    image: codeberg.org/forgejo/forgejo:18", 18),
    ("v17.0.3", "    image: codeberg.org/forgejo/forgejo:18", 18),
    ("v18.0.0", "    image: codeberg.org/forgejo/forgejo:17", 18),
])
def test_forgejo_never_goes_below_the_deployed_version(monkeypatch, tags, deployed, major):
    answering(monkeypatch, forgejo_release, tags, deployed)
    assert forgejo_release.newest_forgejo_image(object(), "/c.yml") == f"codeberg.org/forgejo/forgejo:{major}"


def test_forgejo_release_query_skips_prereleases(tmp_path):
    """Run the generated query against a local release list."""
    releases = tmp_path / "releases.json"
    releases.write_text(json.dumps([
        {"tag_name": "v18.0.0-rc0", "prerelease": True, "draft": False},
        {"tag_name": "v19.0.0", "prerelease": False, "draft": True},
        {"tag_name": "v17.0.3", "prerelease": False, "draft": False},
    ]), encoding="utf-8")

    def run(url):
        return subprocess.run(["sh", "-c", forgejo_release.release_query(url)],
                              capture_output=True, text=True, check=True, timeout=30).stdout
    assert run(releases.as_uri()).split() == ["v17.0.3"]
    assert run((tmp_path / "absent.json").as_uri()) == ""


def test_configured_forgejo_image_needs_no_release_lookup(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.load("docker/forgejo.py", {"docker": {"forgejo": {"image": "example.test/forgejo:1"}}})
    assert not any("codeberg.org/api" in (command or "") for _name, command in harness.fact_requests)


def test_wizard_leaves_default_versions_out_but_keeps_chosen_ones(monkeypatch):
    """Accepting a default must not freeze the version in the host data."""
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    accepted = wizard.prompt_config("nextcloud", {})
    assert accepted["port"] == 8029
    assert not any(wizard.is_version_option(key) for key in accepted)
    kept = wizard.prompt_config("nextcloud", {"postgres_image": "postgres:16-alpine"})
    assert kept["postgres_image"] == "postgres:16-alpine"
