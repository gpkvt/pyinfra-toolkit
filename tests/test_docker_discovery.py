"""Exercise Docker discovery using temporary files and strict synthetic daemon replies."""

import json
import os

import pytest

from helpers import docker_discovery as discovery


def unit(home, name="example"):
    project = home / ".docker" / name
    return (
        f"[Service]\nWorkingDirectory={project}\nType=oneshot\nRemainAfterExit=yes\n"
        "ExecStart=/usr/bin/docker compose -f docker-compose.yml up -d\n"
        "ExecStop=/usr/bin/docker compose -f docker-compose.yml down\n"
    ).encode()


def test_managed_unit_requires_exact_generated_ownership_signature(tmp_path):
    raw = unit(tmp_path)
    assert discovery.managed_unit(raw, tmp_path / ".docker/example") == (
        "ExecStart=/usr/bin/docker compose -f docker-compose.yml up -d",
        "ExecStop=/usr/bin/docker compose -f docker-compose.yml down",
    )
    assert discovery.managed_unit(None, tmp_path / ".docker/example") is None
    assert discovery.managed_unit(raw.replace(b"RemainAfterExit=yes", b"RemainAfterExit=no"),
                                  tmp_path / ".docker/example") is None
    assert discovery.managed_unit(raw + b"ExecStart=/usr/bin/true\n",
                                  tmp_path / ".docker/example") is None
    assert discovery.managed_unit(raw.replace(b" up -d", b" up --build -d"),
                                  tmp_path / ".docker/example") is None


def test_managed_units_select_only_regular_verified_units(tmp_path):
    directory = tmp_path / ".config/systemd/user"
    directory.mkdir(parents=True)
    (directory / "example.service").write_bytes(unit(tmp_path))
    (directory / "unmanaged.service").write_text("[Service]\nExecStart=/bin/true\n", encoding="utf-8")
    (directory / "InvalidName.service").write_bytes(unit(tmp_path))
    target = tmp_path / "target.service"
    target.write_bytes(unit(tmp_path))
    (directory / "linked.service").symlink_to(target)
    assert set(discovery.managed_units(tmp_path)) == {"example"}
    assert discovery.managed_units(tmp_path / "missing") == {}


def test_managed_units_reject_symlinked_directory(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    (home / ".config").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Unsafe Docker unit directory"):
        discovery.managed_units(home)


def test_file_metadata_checks_regular_owned_file_and_exact_mode(tmp_path):
    path = tmp_path / "compose.yml"
    path.write_text("services: {}\n", encoding="utf-8")
    path.chmod(0o600)
    assert discovery.file_metadata(path, 0o600)
    assert not discovery.file_metadata(path, 0o640)
    path.chmod(0o644)
    assert discovery.file_metadata(path, 0o644)
    assert not discovery.file_metadata(tmp_path / "missing", 0o600)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(ValueError, match="Unsafe Docker project path"):
        discovery.file_metadata(link, 0o644)
    with pytest.raises(ValueError, match="Nonregular"):
        discovery.file_metadata(tmp_path, 0o700)


def test_file_metadata_rejects_symlinked_parent(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    link = tmp_path / "linked"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="Unsafe Docker project path"):
        discovery.file_metadata(link / "compose.yml", 0o644)


def test_container_rows_groups_multiple_services_and_rejects_malformed_json():
    project = "/home/fixture/.docker/example"
    rows = [
        (project, "web", "a" * 64),
        (project, "db", "b" * 64),
        ("/home/fixture/.docker/other", "worker", "c" * 64),
    ]
    output = "\n".join("\t".join(json.dumps(value) for value in row) for row in rows)
    assert discovery.container_rows(lambda *args: output) == {
        project: [("web", "a" * 64), ("db", "b" * 64)],
        "/home/fixture/.docker/other": [("worker", "c" * 64)],
    }
    with pytest.raises(json.JSONDecodeError):
        discovery.container_rows(lambda *args: '"unterminated')


@pytest.mark.parametrize(("value", "expected"), [
    ("postgres", "docker.io/library/postgres:latest"),
    ("postgres:16", "docker.io/library/postgres:16"),
    ("library/postgres", "docker.io/library/postgres:latest"),
    ("index.docker.io/library/postgres:16", "docker.io/library/postgres:16"),
    ("registry-1.docker.io/library/postgres:16", "docker.io/library/postgres:16"),
    ("ghcr.io/example/app", "ghcr.io/example/app:latest"),
    ("localhost:5000/example/app", "localhost:5000/example/app:latest"),
    ("ghcr.io/example/app@sha256:abc", "ghcr.io/example/app@sha256:abc"),
])
def test_image_reference_normalization(value, expected):
    assert discovery.image_reference(value) == expected


@pytest.mark.parametrize("value", [None, "", "-v", "postgres;touch", "postgres image", "bad\nimage"])
def test_image_reference_rejects_non_reference_values(value):
    with pytest.raises(ValueError, match="Invalid image reference"):
        discovery.image_reference(value)


def test_simple_template_substitutes_only_known_single_line_values(tmp_path):
    repository = tmp_path / "repo"
    (repository / "templates").mkdir(parents=True)
    (repository / "templates/compose.yml").write_text(
        "image: {{ image }}\nport: {{ port }}\n", encoding="utf-8")
    assert discovery.simple_template(repository, "templates/compose.yml",
                                     {"image": "example/app:1", "port": "8080"}) == (
        "image: example/app:1\nport: 8080\n")
    assert discovery.simple_template(None, "templates/compose.yml", {}) is None
    assert discovery.simple_template(repository, "missing.yml", {}) is None
    (repository / "templates/unknown.yml").write_text("value: {{ unknown }}\n", encoding="utf-8")
    assert discovery.simple_template(repository, "templates/unknown.yml", {}) is None


@pytest.mark.parametrize("value", ["", " ", "two\nlines", "bad\x00value", "bad\x1bvalue", None])
def test_simple_template_rejects_unsafe_substitution_values(tmp_path, value):
    repository = tmp_path / "repo"
    repository.mkdir()
    (repository / "template.yml").write_text("value: {{ value }}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid infrastructure template value"):
        discovery.simple_template(repository, "template.yml", {"value": value})
