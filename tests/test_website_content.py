"""Regression tests for the technical project website and its key distinctions."""

import ast
import json
import re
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
        "      - Overview: configuration.md",
        "Upstream pyinfra: upstream.md",
        "Changelog: changelog.md",
        "Docker config wizards: docker-config-wizards.md",
    ):
        assert entry in navigation


def test_every_dispatched_docker_service_has_an_individual_site():
    """Every dispatched Docker service has a dedicated, navigable operator page."""
    navigation = MKDOCS.read_text(encoding="utf-8")
    for path in sorted(DOCKER_TASKS.glob("*.py")):
        if path.name == "__init__.py":
            continue
        service = path.stem
        page = ROOT / "docs" / "docker" / f"{service}.md"
        assert page.is_file(), f"Missing dedicated Docker site for {service}"
        content = page.read_text(encoding="utf-8")
        for heading in ("## Complete host configuration", "## Operations and maintenance"):
            assert heading in content, f"{service} site is missing {heading}"

        config_match = re.search(r"```python\n(.*?)\n```", content, re.DOTALL)
        assert config_match, f"{service} site has no @local.py example"
        config_tree = ast.parse(config_match.group(1))
        service_config = config_tree.body[0].value.values[0]
        config_lines = config_match.group(1).splitlines()
        for key in service_config.keys:
            assert "#" in config_lines[key.lineno - 1], (
                f"{service} option {key.value!r} has no inline explanation"
            )
        assert f"docker/{service}.md" in navigation, f"{service} site is missing from MkDocs navigation"
        if (ROOT / "scripts" / "docker" / f"{service}.py").is_file():
            assert f"./scripts/docker/{service}.py" in content, f"{service} site does not link to its wizard"


def test_homepage_example_uses_real_dashboard_structures_and_secret_injection():
    """Homepage docs show useful config with correct list/map types and vault-backed credentials."""
    page = (ROOT / "docs" / "docker" / "homepage.md").read_text(encoding="utf-8")
    match = re.search(r"```python\n(.*?)\n```", page, re.DOTALL)
    assert match, "Homepage page has no Python configuration example"
    tree = ast.parse(match.group(1))
    homepage = ast.literal_eval(tree.body[0].value)["homepage"]

    assert homepage["settings"]["title"] == "{{HOMEPAGE_VAR_SITE_NAME}}"
    assert isinstance(homepage["services"], list) and homepage["services"]
    assert isinstance(homepage["bookmarks"], list) and homepage["bookmarks"]
    assert isinstance(homepage["widgets"], list) and homepage["widgets"]
    assert homepage["glances"] == {"bind_address": "172.17.0.1", "port": 61208}
    assert homepage["docker"] == {"my-docker": {"host": "host.docker.internal", "port": 2375}}
    assert homepage["kubernetes"] == {"mode": "disabled"}
    assert homepage["proxmox"]["pve"]["token"] == "{{HOMEPAGE_VAR_PROXMOX_TOKEN_ID}}"
    assert homepage["proxmox"]["pve"]["secret"] == "{{HOMEPAGE_VAR_PROXMOX_TOKEN_SECRET}}"
    forgejo = homepage["services"][1]["Applications"][0]["Forgejo"]
    assert forgejo["widget"]["type"] == "gitea"  # Homepage documents Forgejo compatibility through its Gitea widget.
    assert forgejo["widget"]["key"] == "{{HOMEPAGE_VAR_FORGEJO_API_KEY}}"
    assert "encrypted" in page and "read-only socket proxy" in page and "kubeconfig" in page

    example = (ROOT / "group_data" / "@local.py.example").read_text(encoding="utf-8")
    assert '"services": [  # services.yaml' in example
    assert '"bookmarks": [  # bookmarks.yaml' in example
    assert '"widgets": [  # widgets.yaml' in example
    assert '"proxmox": {  # proxmox.yaml' in example
    assert "HOMEPAGE_VAR_PROXMOX_TOKEN_SECRET" in example


def test_docker_overview_links_to_service_operator_guide():
    """The main Docker page and site navigation expose the per-service reference."""
    docker = DOCKER.read_text(encoding="utf-8")
    navigation = MKDOCS.read_text(encoding="utf-8")

    assert "[Docker service reference](docker-services.md)" in docker
    assert "Service catalog: docker-services.md" in navigation


def test_docker_secret_example_matches_consumed_service_schemas():
    """The tracked vault template contains real Docker secret namespaces only."""
    example = json.loads((ROOT / "secrets.json.gpg.example").read_text(encoding="utf-8"))
    docker = example["hosts"]["@local"]["docker"]

    assert {"database_password", "hash_secret", "admin_password"} <= docker["mdmesh"].keys()
    assert "wallabag" not in docker
    assert "wg-easy" not in docker


def test_docker_wizard_guide_documents_preview_and_explicit_writes():
    """Operators can discover safe preview-first setup and host-scoped vault writes."""
    guide = (ROOT / "docs" / "docker-config-wizards.md").read_text(encoding="utf-8")

    for phrase in ("--write", "--dry-run", "hosts.<inventory-host>.docker.<service>",
                   "AES-256 symmetric GPG", "never printed"):
        assert phrase in guide


def test_docker_service_catalog_matches_dispatcher_and_has_one_lifecycle_section():
    """The catalog follows the actual dispatcher and keeps shared guidance centralized."""
    dispatcher = (ROOT / "tasks" / "docker_container.py").read_text(encoding="utf-8")
    catalog = DOCKER_SERVICES.read_text(encoding="utf-8")
    dispatched = set(re.findall(r'local\.include\("tasks/docker/([^"]+)\.py"\)', dispatcher))
    documented = set(re.findall(r'\]\(docker/([^/)]+)\.md\)', catalog))

    assert dispatched == documented
    assert catalog.count("## Shared lifecycle and maintenance") == 1


def test_configuration_guide_is_split_into_navigable_subpages():
    """The configuration landing page stays concise and exposes its topic pages."""
    navigation = MKDOCS.read_text(encoding="utf-8")
    overview = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
    for page in ("workstation", "system", "services", "preferences"):
        assert f"configuration/{page}.md" in navigation
        assert (ROOT / "docs" / "configuration" / f"{page}.md").is_file()
    assert "[Workstation](configuration/workstation.md)" in overview
    assert "[Portable preferences](configuration/preferences.md)" in overview
    assert len(overview.splitlines()) < 150
