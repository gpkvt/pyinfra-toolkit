"""Verify shared Compose template inputs and static service identities."""

from pathlib import Path

import pytest

from helpers import docker_service_config

ROOT = Path(__file__).resolve().parents[1]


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
