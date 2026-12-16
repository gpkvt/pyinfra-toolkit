"""Verify the actual Compose option readers, templates and static service identities."""

from pathlib import Path
import re

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
import pytest

from helpers import docker_config, docker_service_config

ROOT = Path(__file__).resolve().parents[1]


def service_names(template):
    """Read static service declarations to compare the template and rendered project."""
    names = []
    services = False
    for line in template.splitlines():
        if line == "services:":
            services = True
            continue
        if not services or not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("{%"):
            continue
        if not line.startswith(" "):
            break
        match = re.fullmatch(r"  ([A-Za-z0-9_-]+):\s*", line)
        if match:
            names.append(match[1])
    assert names and len(names) == len(set(names))
    return names


@pytest.mark.parametrize("name", sorted(docker_config.managed_service_names()))
def test_all_templates_have_shared_inputs_and_static_services(name):
    config = {"domain": "service.example.test", "postgres_version": 16}
    reader = getattr(docker_service_config, name.replace("-", "_") + "_options")
    kwargs = {"credentials": {"admin_username": "fixture-user"}} if name in {"homepage", "miniflux"} else {}
    variables = reader(config, **kwargs)
    template = (ROOT / f"templates/docker/{name}/docker-compose.yml.j2").read_text(encoding="utf-8")
    environment = SandboxedEnvironment(undefined=StrictUndefined, keep_trailing_newline=True)
    raw = environment.from_string(template).render(**variables, homedir="/home/tester")
    assert raw and "{{ " not in raw
    assert service_names(template) == service_names(raw)
