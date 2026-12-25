"""Regression tests for MinIO's non-secret options and vault-backed environment."""

import pytest

from helpers.docker_service_config import minio_options, private_environment, env_text


def test_minio_options_use_loopback_api_and_console_defaults():
    assert minio_options({}) == {
        "image": "quay.io/minio/minio:RELEASE.2025-09-06T17-38-46Z",
        "api_port": 9000,
        "console_port": 9001,
    }


def test_minio_options_allow_image_and_port_overrides():
    assert minio_options({"image": "example/minio:test", "api_port": 19000, "console_port": 19001}) == {
        "image": "example/minio:test",
        "api_port": 19000,
        "console_port": 19001,
    }


@pytest.mark.parametrize(
    "options",
    [
        {"api_port": 0},
        {"console_port": 65536},
        {"api_port": True},
        {"api_port": 9001, "console_port": 9001},
        {"image": "example/minio:test; touch /tmp/pwned"},
    ],
)
def test_minio_options_reject_invalid_ports_and_image_references(options):
    with pytest.raises(ValueError):
        minio_options(options)


def test_minio_private_environment_maps_encrypted_credentials():
    credentials = {"root_user": "minio-admin", "root_password": "synthetic-password-value"}
    assert private_environment("minio", {}, credentials) == {
        "MINIO_ROOT_USER": "minio-admin",
        "MINIO_ROOT_PASSWORD": "synthetic-password-value",
    }
    assert "synthetic-password-value" not in env_text(
        "minio", private_environment("minio", {}, credentials)
    ).replace("MINIO_ROOT_PASSWORD='synthetic-password-value'", "")


def test_minio_private_environment_rejects_missing_credentials():
    with pytest.raises(ValueError, match="Missing or invalid Docker vault credential"):
        private_environment("minio", {}, {"root_user": "minio-admin"})
