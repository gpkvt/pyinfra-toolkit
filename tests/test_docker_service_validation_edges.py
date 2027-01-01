"""Verify Docker service validation and prohibit premature deployment side effects."""

import sys
import types

import pytest


VALID = {
    "appflowy": {
        "postgres_password": "P" * 32, "admin_password": "A" * 16,
        "jwt_secret": "J" * 32, "minio_access_key": "M" * 20, "minio_secret_key": "S" * 32,
    },
    "firefly-iii": {"database_password": "synthetic", "mysql_root_password": "synthetic", "app_key": "synthetic", "cron_token": "T" * 32},
    "miniflux": {"postgres_password": "synthetic", "admin_username": "tester", "admin_password": "synthetic"},
    "linkwarden": {"postgres_password": "synthetic", "nextauth_secret": "synthetic", "meili_master_key": "synthetic"},
    "paperless": {"postgres_password": "synthetic", "secret_key": "synthetic"},
    "snipe-it": {"database_password": "synthetic", "mysql_root_password": "synthetic", "app_key": "synthetic"},
    "timetagger": {"credentials": "tester:synthetic-hash"},
}


@pytest.fixture(name="service_harness")
def fixture_service_harness(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    deployment = []
    directories = []
    docker = types.ModuleType("tasks.docker")
    docker.deploy_docker_service = lambda **kwargs: deployment.append(kwargs)
    docker.ensure_numeric_directory = lambda *args: directories.append(args)
    monkeypatch.setitem(sys.modules, "tasks.docker", docker)
    return harness, deployment, directories


@pytest.mark.parametrize("case", [
    ("appflowy", "postgres_password", "short", "postgres_password must be at least"),
    ("appflowy", "admin_password", "short", "admin_password must be at least"),
    ("appflowy", "jwt_secret", "short", "jwt_secret must be at least"),
    ("appflowy", "minio_access_key", "short", "minio_access_key must be exactly"),
    ("appflowy", "minio_secret_key", "short", "minio_secret_key must be at least"),
    ("appflowy", "jwt_secret", "", "Missing required"),
    ("firefly-iii", "cron_token", "short", "cron_token must be exactly"),
    ("firefly-iii", "app_key", "", "requires these encrypted secrets"),
    ("miniflux", "postgres_password", "bad:synthetic", "PostgreSQL password must be URL-safe"),
    ("miniflux", "admin_password", "", "requires these encrypted secrets"),
    ("linkwarden", "postgres_password", "bad:synthetic", "PostgreSQL password must be URL-safe"),
    ("linkwarden", "nextauth_secret", "", "requires these encrypted secrets"),
    ("paperless", "postgres_password", "", "requires docker.paperless"),
    ("paperless", "secret_key", "", "requires docker.paperless"),
    ("snipe-it", "app_key", "", "requires these encrypted secrets"),
    ("timetagger", "credentials", "nocolon", "username:bcrypt-hash"),
    ("timetagger", "credentials", ":hash", "username:bcrypt-hash"),
    ("timetagger", "credentials", "tester:", "username:bcrypt-hash"),
    ("timetagger", "credentials", "tester:a\nb", "username:bcrypt-hash"),
], ids=["appflowy-postgres", "appflowy-admin", "appflowy-jwt", "appflowy-minio-access", "appflowy-minio-secret",
        "appflowy-missing", "firefly-cron", "firefly-missing", "miniflux-unsafe", "miniflux-missing",
        "linkwarden-unsafe", "linkwarden-missing", "paperless-postgres", "paperless-secret",
        "snipe-missing", "timetagger-colon", "timetagger-user", "timetagger-hash", "timetagger-newline"])
def test_invalid_service_credentials_fail_before_deployment(service_harness, monkeypatch, case):
    service, setting, value, message = case
    harness, deployment, directories = service_harness
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"docker": {service: {**VALID[service], setting: value}}})
    with pytest.raises(ValueError, match=message) as exc:
        harness.load(f"docker/{service}.py", {"docker": {service: {"postgres_version": 16}}})
    if value:
        assert value not in str(exc.value)
    assert not deployment
    assert not directories
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize(("service", "options", "message"), [
    ("miniflux", {"postgres_version": True}, "positive integer"),
    ("miniflux", {"postgres_version": "16"}, "positive integer"),
    ("miniflux", {"postgres_version": 0}, "positive integer"),
    ("firefly-iii", {"fints_bank_sync": "bad"}, "must be off, booked or effective"),
    ("timetagger", {"rfp_compatibility": "yes"}, "must be boolean"),
    ("adguard_home", {"web_port": True}, "web_port must be an integer"),
    ("adguard_home", {"web_port": "3000"}, "web_port must be an integer"),
    ("adguard_home", {"web_port": 0}, "web_port must be an integer"),
    ("adguard_home", {"web_port": 65536}, "web_port must be an integer"),
], ids=["postgres-bool", "postgres-string", "postgres-zero", "fints-mode", "timetagger-rfp",
        "adguard-bool", "adguard-string", "adguard-low", "adguard-high"])
def test_invalid_service_options_fail_before_deployment(service_harness, monkeypatch, service, options, message):
    harness, deployment, directories = service_harness
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"docker": {service: VALID.get(service, {})}})
    with pytest.raises(ValueError, match=message):
        harness.load(f"docker/{service}.py", {"docker": {service: options}})
    assert not deployment
    assert not directories
    assert not harness.calls
    assert not harness.fact_requests


def test_adguard_cannot_start_without_valid_user_id(service_harness):
    harness, deployment, _ = service_harness
    harness.explicit_facts[("Command", "id -u tester")] = "invalid"
    with pytest.raises(RuntimeError, match="Unable to determine UID"):
        harness.load("docker/adguard_home.py", {"username": "tester", "docker": {"adguard_home": {}}})
    assert not deployment
    assert not any(entry[0] == "server" for entry in harness.calls)


@pytest.mark.parametrize("version", ["", " ", 1])
def test_sablier_rejects_empty_or_nonstring_version(pyinfra_task_harness, version):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="version must be a non-empty string"):
        harness.load("docker_sablier.py", {"docker_sablier": {"enabled": True, "version": version}})
    assert not harness.calls
    assert not harness.fact_requests


def test_firefly_without_optional_patches_only_schedules_core_service(service_harness, monkeypatch):
    harness, deployment, directories = service_harness
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"docker": {"firefly-iii": VALID["firefly-iii"]}})
    harness.load("docker/firefly-iii.py", {"docker": {"firefly-iii": {"fints_patch_tan": False, "fints_bank_sync": "off"}}})
    assert len(deployment) == 1
    assert deployment[0]["service"] == "firefly-iii"
    assert deployment[0]["fints_bank_sync"] == "off"
    assert {directory[0] for directory in directories} == {
        "/home/tester/.docker/firefly-iii/database", "/home/tester/.docker/firefly-iii/upload",
    }
    assert not any(entry[:2] in {("server", "shell"), ("files", "put")} for entry in harness.calls)
    assert not harness.fact_requests


def test_firefly_optional_bank_patch_respects_existing_state(service_harness, monkeypatch):
    harness, deployment, _ = service_harness
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"docker": {"firefly-iii": VALID["firefly-iii"]}})
    harness.load("docker/firefly-iii.py", {"docker": {"firefly-iii": {"fints_patch_tan": False, "fints_bank_sync": "effective"}}})
    assert deployment[0]["fints_bank_sync"] == "effective"
    operation = next(entry[2] for entry in harness.calls if entry[:2] == ("server", "shell"))
    command = operation["commands"][0].removesuffix(" --apply")
    harness.explicit_facts[("Command", command)] = "unchanged"
    assert not operation["_if"]()
    harness.explicit_facts[("Command", command)] = "needed"
    assert operation["_if"]()
    assert {entry[2]["mode"] for entry in harness.calls if entry[:2] == ("files", "put")} == {"600", "700"}
