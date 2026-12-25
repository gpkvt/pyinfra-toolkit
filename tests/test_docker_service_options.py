"""Regression tests for monitoring and messaging Compose option helpers."""

import pytest

from helpers.docker_service_config import (
    grafana_options, prometheus_options, redis_options, rabbitmq_options,
    private_environment,
)


def test_grafana_defaults_and_overrides():
    assert grafana_options({}) == {"image": "grafana/grafana:latest", "port": 8031, "admin_user": "admin"}
    assert grafana_options({"image": "grafana/grafana:11", "port": 13031, "admin_user": "viewer"}) == {
        "image": "grafana/grafana:11", "port": 13031, "admin_user": "viewer"
    }


def test_prometheus_defaults_and_retention_override():
    assert prometheus_options({}) == {"image": "prom/prometheus:latest", "port": 9090, "retention": "15d"}
    assert prometheus_options({"retention": "30d", "port": 19090}) == {
        "image": "prom/prometheus:latest", "port": 19090, "retention": "30d"
    }


def test_redis_password_setting_is_boolean():
    assert redis_options({}) == {"image": "redis:7-alpine", "port": 6379, "password_enabled": True}
    assert redis_options({"password_enabled": False})["password_enabled"] is False
    with pytest.raises(ValueError, match="must be boolean"):
        redis_options({"password_enabled": "false"})


def test_rabbitmq_ports_and_image_overrides():
    assert rabbitmq_options({}) == {
        "image": "rabbitmq:4-management", "amqp_port": 5672, "management_port": 15672
    }
    assert rabbitmq_options({"amqp_port": 15673, "management_port": 15674}) == {
        "image": "rabbitmq:4-management", "amqp_port": 15673, "management_port": 15674
    }


def test_private_environment_requires_configured_credentials():
    assert private_environment("grafana", {}, {"admin_password": "synthetic-strong-password"}) == {
        "GF_SECURITY_ADMIN_PASSWORD": "synthetic-strong-password"
    }
    assert private_environment("redis", {}, {"password": "synthetic-strong-password"}) == {
        "REDIS_PASSWORD": "synthetic-strong-password"
    }
    assert private_environment("rabbitmq", {}, {"username": "worker", "password": "synthetic-strong-password"}) == {
        "RABBITMQ_DEFAULT_USER": "worker", "RABBITMQ_DEFAULT_PASS": "synthetic-strong-password"
    }
    with pytest.raises(ValueError, match="Missing or invalid Docker vault credential"):
        private_environment("grafana", {}, {})
    with pytest.raises(ValueError, match="at least 16 characters"):
        private_environment("redis", {}, {"password": "short"})
    with pytest.raises(ValueError, match="URL-safe"):
        private_environment("redis", {}, {"password": "synthetic-password-with-quote\\"})
    with pytest.raises(ValueError, match="alphanumeric"):
        private_environment("rabbitmq", {}, {"username": "bad-user", "password": "synthetic-strong-password"})
