"""Regression tests for the technical project website and its key distinctions."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOMEPAGE = ROOT / "docs" / "index.md"
UPSTREAM = ROOT / "docs" / "upstream.md"
TASKS = ROOT / "docs" / "tasks-overview.md"
DOCKER = ROOT / "docs" / "docker.md"
DOCKER_SERVICES = ROOT / "docs" / "docker-services.md"
DOCKER_TASKS = ROOT / "tasks" / "docker"
MKDOCS = ROOT / "mkdocs.yml"


def test_homepage_explains_repository_scope_and_execution():
    homepage = HOMEPAGE.read_text(encoding="utf-8")

    for phrase in (
        "deployment configuration for Debian and Ubuntu systems",
        "upstream pyinfra automation tool",
        "## Repository contents",
        "## Requirements",
        "## Deployment",
        "pyinfra inventory.py deploy.py --dry --diff",
        "Docker-managed named volumes are not used",
    ):
        assert phrase in homepage


def test_upstream_page_distinguishes_engine_from_deployment_repository():
    upstream = UPSTREAM.read_text(encoding="utf-8")

    assert "pyinfra-dev/pyinfra" in upstream
    assert "This repository, `gpkvt/pyinfra-toolkit`" in upstream
    assert "Inventory" in upstream
    assert "Operations" in upstream
    assert "Connectors" in upstream


def test_task_overview_covers_all_major_task_families():
    tasks = TASKS.read_text(encoding="utf-8")

    for phrase in (
        "System foundations",
        "Docker applications",
        "Network and services",
        "Workstation",
        "Sablier on-demand startup",
    ):
        assert phrase in tasks


def test_docker_guide_keeps_storage_and_lifecycle_guarantees_visible():
    docker = DOCKER.read_text(encoding="utf-8")

    for phrase in (
        "~/.docker/",
        "Host bind mounts only",
        "systemd",
        "Docker-managed named volumes are not used",
    ):
        assert phrase in docker


def test_navigation_includes_project_references():
    navigation = MKDOCS.read_text(encoding="utf-8")

    for entry in (
        "Overview: index.md",
        "Tasks: tasks-overview.md",
        "Docker: docker.md",
        "Configuration: configuration.md",
        "Upstream pyinfra: upstream.md",
        "Changelog: changelog.md",
    ):
        assert entry in navigation


def test_every_dispatched_docker_service_has_an_operator_guide():
    """Every service module has a complete, individually linkable documentation section."""
    guide = DOCKER_SERVICES.read_text(encoding="utf-8")
    service_modules = sorted(
        path.stem for path in DOCKER_TASKS.glob("*.py") if path.name != "__init__.py"
    )

    assert service_modules
    for service in service_modules:
        anchor = guide.find(f"{{#{service}}}")
        assert anchor >= 0, f"Missing Docker service guide for {service}"
        section_start = guide.rfind("\\n### ", 0, anchor) + 1
        section_end = guide.find("\\n### ", anchor)
        section = guide[section_start:section_end if section_end >= 0 else None]
        for heading in (
            "Purpose:",
            "Enable and configure:",
            "Optional configuration and integrations:",
            "Persistent data:",
            "Maintenance:",
        ):
            assert heading in section, f"{service} guide is missing {heading}"
        assert "secret" in section.lower(), f"{service} guide does not describe secret handling"


def test_docker_overview_links_to_service_operator_guide():
    """The main Docker page and site navigation expose the per-service reference."""
    docker = DOCKER.read_text(encoding="utf-8")
    navigation = MKDOCS.read_text(encoding="utf-8")

    assert "[Docker service reference](docker-services.md)" in docker
    assert "Docker services: docker-services.md" in navigation
