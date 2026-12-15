"""Compare exact trusted Docker templates and opt-in private dotenv data."""

import json
from pathlib import Path

import pytest

from helpers import docker_drift, docker_runtime_drift, docker_service_config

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


@pytest.mark.parametrize("name", sorted(docker_service_config.OPTION_READERS))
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


def test_runtime_bind_port_policy_and_opt_in_environment(tmp_path):
    policy = {"volumes": [f"{tmp_path}/data:/data"], "ports": ["127.0.0.1:8080:80"],
              "restart": "unless-stopped", "environment": {"TOKEN": "${TOKEN:?}"}}
    identity = "a" * 64
    row = [identity, [{"Type": "bind", "Source": str(tmp_path / "data"), "Destination": "/data", "RW": True}],
           {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]},
           {"Name": "unless-stopped", "MaximumRetryCount": 0}, "forgejo_default", False, False, None, None]
    variables = {"TOKEN": "synthetic-private-docker-token"}
    def query(*args):
        assert args == (*docker_runtime_drift.DOCKER, "inspect", "--type", "container", "--format",
                        docker_runtime_drift.PUBLIC_FORMAT, "--", identity)
        return "\t".join(map(json.dumps, row))
    identities = {identity: ("forgejo", "forgejo")}
    policies = {"forgejo": ({"forgejo": policy}, variables)}
    assert docker_runtime_drift.container_policies(identities, policies, query) is True
    row[1][0]["RW"] = False
    assert docker_runtime_drift.container_policies(identities, policies, query) is False
    row[1][0]["RW"] = True
    row[2]["80/tcp"][0]["HostIp"] = "0.0.0.0"
    assert docker_runtime_drift.container_policies(identities, policies, query) is False
    row[2]["80/tcp"][0]["HostIp"] = "127.0.0.1"
    image = "sha256:" + "b" * 64
    def private_query(*args):
        if args == (*docker_runtime_drift.DOCKER, "image", "inspect", "--format", docker_runtime_drift.IMAGE_POLICY_FORMAT, "--", image):
            return "\t".join(map(json.dumps, [image, ["default"], None, None]))
        assert args == (*docker_runtime_drift.DOCKER, "inspect", "--type", "container", "--format",
                        docker_runtime_drift.PRIVATE_FORMAT, "--", identity)
        return "\t".join(map(json.dumps, [*row, ["TOKEN=" + variables["TOKEN"], "OTHER=image-default"], ["default"], None, None, image]))
    assert docker_runtime_drift.container_policies(identities, policies, private_query, True) is True
    assert docker_runtime_drift.container_policies(
        identities, {"forgejo": ({"forgejo": policy}, {"TOKEN": "different"})}, private_query, True) is False


@pytest.mark.parametrize("expression,expected", [
    ("${MISSING:-${VALUE:-fallback}}", "literal$VALUE"),
    ("${EMPTY-default}", ""),
    ("${EMPTY:-default}", "default"),
    ("${VALUE:+selected}", "selected"),
    ("${MISSING+selected}", ""),
    ("${MISSING:?private message}", None),
    ("$VALUE/$${VALUE}/$$status", "literal$VALUE/${VALUE}/$status"),
])
def test_compose_interpolation(expression, expected):
    assert docker_runtime_drift.expand(expression, {"VALUE": "literal$VALUE", "EMPTY": ""}) == expected


def test_process_policy_matches_explicit_and_inherited_values():
    inherited = (["image-command"], ["/entrypoint"], {"Test": ["CMD", "true"], "Interval": 1000000000})
    policy = {"command": 'server --port "$PORT"', "healthcheck": {
        "test": "test $$status = 200", "interval": "1m30s", "retries": 3}}
    health = {"Test": ["CMD-SHELL", "test $status = 200"], "Interval": 90000000000, "Retries": 3}
    actual = (["server", "--port", "8080"], ["/entrypoint"], health)
    assert docker_runtime_drift.process_policy_current(policy, actual, inherited, {"PORT": "8080"}) is True
    assert docker_runtime_drift.process_policy_current(policy, actual, inherited, {"PORT": "8081"}) is False
    health["Retries"] = 4
    assert docker_runtime_drift.process_policy_current(policy, actual, inherited, {"PORT": "8080"}) is False
    assert docker_runtime_drift.process_policy_current({}, inherited, inherited, {}) is True
    assert docker_runtime_drift.process_policy_current({"entrypoint": []}, ([], [], inherited[2]), inherited, {}) is True
    assert docker_runtime_drift.duration_ns("1.5s") == 1500000000
    assert docker_runtime_drift.duration_ns("1d") is None


def test_appflowy_generated_dotenv_resolves_chained_values():
    template = (ROOT / "templates/docker/appflowy/.env.j2").read_text(encoding="utf-8")
    credentials = {"postgres_password": "a" * 32, "admin_password": "b" * 16,
                   "jwt_secret": "c" * 32, "minio_access_key": "d" * 20, "minio_secret_key": "e" * 32}
    values = docker_runtime_drift.generated_dotenv(docker_service_config.appflowy_env(
        template, {"domain": "fixture.example"}, credentials))
    assert values["APPFLOWY_DATABASE_URL"] == "postgres://postgres:" + "a" * 32 + "@postgres:5432/postgres"
    assert values["GOTRUE_EXTERNAL_GOOGLE_REDIRECT_URI"] == "https://fixture.example/gotrue/callback"
    assert values["APPFLOWY_MAILER_SMTP_TLS_KIND"] == "wrapper"
    assert values["AI_OPENAI_API_KEY"] == ""
