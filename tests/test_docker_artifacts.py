"""Compare exact trusted Docker templates and opt-in private dotenv data."""

from pathlib import Path

import pytest

from helpers import docker_drift, docker_service_config

ROOT = Path(__file__).resolve().parents[1]


def write(directory, name, content, mode):
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)
    return path


def render_service(name, options, home, credentials=None):
    template = (ROOT / f"templates/docker/{name}/docker-compose.yml.j2").read_text(encoding="utf-8")
    variables = docker_service_config.compose_options(name, options, credentials=credentials)
    return docker_service_config.render_compose(template, {**variables, "homedir": str(home)})


@pytest.mark.parametrize("name", sorted(docker_service_config.DEFAULTS))
def test_all_templates_have_shared_inputs_and_static_services(name):
    config = {"domain": "service.example.test", "postgres_version": 16}
    credentials = {"admin_username": "fixture-user"}
    raw = render_service(name, config, Path("/home/tester"), credentials)
    assert raw and "{{ " not in raw
    template = (ROOT / f"templates/docker/{name}/docker-compose.yml.j2").read_text(encoding="utf-8")
    assert docker_service_config.service_names(template) == docker_service_config.service_names(raw)


def test_compose_exact_policy_and_override(tmp_path):
    directory = tmp_path / ".docker/forgejo"
    options = {"port": 8027}
    compose = write(directory, "docker-compose.yml", render_service("forgejo", options, tmp_path), 0o640)
    source = (ROOT / "templates/docker/sablier-override.yml.j2").read_text(encoding="utf-8")
    override = write(directory, "docker-compose.sablier.yml", docker_service_config.render_compose(
        source, {"sablier_services": ["forgejo"], "sablier_group": "forgejo"}), 0o640)
    before = compose.read_bytes(), override.read_bytes(), compose.stat().st_mtime_ns
    assert docker_drift.service_artifacts_current("forgejo", options, tmp_path, ROOT, "UTC", None, True, "forgejo", None) is True
    assert docker_drift.service_artifacts_current("forgejo", {"port": 8028}, tmp_path, ROOT, "UTC", None, True, "forgejo", None) is False
    assert (compose.read_bytes(), override.read_bytes(), compose.stat().st_mtime_ns) == before
    override.write_text("changed", encoding="utf-8")
    assert docker_drift.service_artifacts_current("forgejo", options, tmp_path, ROOT, "UTC", None, True, "forgejo", None) is False


def test_private_env_opt_in_and_drift(tmp_path, monkeypatch):
    directory = tmp_path / ".docker/timetagger"
    credentials = {"credentials": "synthetic-private-time-fixture"}
    write(directory, "docker-compose.yml", render_service("timetagger", {}, tmp_path), 0o640)
    env = write(directory, ".env", docker_service_config.env_text("timetagger",
                docker_service_config.private_environment("timetagger", {}, credentials)), 0o600)
    original = docker_drift.regular_bytes
    def read(path):
        assert path != env
        return original(path)
    monkeypatch.setattr(docker_drift, "regular_bytes", read)
    assert docker_drift.service_artifacts_current("timetagger", {}, tmp_path, ROOT, "UTC", None, False, None, None) is None
    monkeypatch.setattr(docker_drift, "regular_bytes", original)
    assert docker_drift.service_artifacts_current("timetagger", {}, tmp_path, ROOT, "UTC", credentials, False, None, None) is True
    env.write_text("TIMETAGGER_CREDENTIALS='different-fixture'\n", encoding="utf-8")
    assert docker_drift.service_artifacts_current("timetagger", {}, tmp_path, ROOT, "UTC", credentials, False, None, None) is False


def test_appflowy_private_template(tmp_path):
    directory = tmp_path / ".docker/appflowy"
    write(directory, "docker-compose.yml", render_service("appflowy", {}, tmp_path), 0o640)
    credentials = {"postgres_password": "a" * 32, "admin_password": "b" * 16,
                   "jwt_secret": "c" * 32, "minio_access_key": "d" * 20, "minio_secret_key": "e" * 32}
    source = (ROOT / "templates/docker/appflowy/.env.j2").read_text(encoding="utf-8")
    env = write(directory, ".env", docker_service_config.appflowy_env(source, {}, credentials), 0o600)
    assert docker_drift.service_artifacts_current("appflowy", {}, tmp_path, ROOT, "UTC", credentials, False, None, None) is True
    env.write_text(env.read_text(encoding="utf-8").replace("a" * 32, "f" * 32), encoding="utf-8")
    assert docker_drift.service_artifacts_current("appflowy", {}, tmp_path, ROOT, "UTC", credentials, False, None, None) is False
