"""Read-only Docker ownership and lifecycle evidence on isolated fixtures."""

import json
from pathlib import Path

import pytest

from helpers import config_drift, docker_drift, docker_service_config

CID = "a" * 64
IMAGE = "sha256:" + "b" * 64
OTHER_IMAGE = "sha256:" + "c" * 64


def project(home, name="forgejo", enabled=True):
    """Create the same ownership signature and file modes as deployment."""
    unit = home / ".config/systemd/user" / (name + ".service")
    unit.parent.mkdir(parents=True, exist_ok=True)
    directory = home / ".docker" / name
    directory.mkdir(parents=True, exist_ok=True)
    prefix = "/usr/bin/docker compose -f docker-compose.yml"
    if enabled:
        prefix += " -f docker-compose.sablier.yml"
        override = directory / "docker-compose.sablier.yml"
        override.write_text("fixture", encoding="utf-8")
        override.chmod(0o640)
    unit.write_text(f"[Service]\nWorkingDirectory={directory}\nType=oneshot\nRemainAfterExit=yes\n"
                    f"ExecStart={prefix} up {'--no-start' if enabled else '-d'}\nExecStop={prefix} down\n",
                    encoding="utf-8")
    unit.chmod(0o644)
    compose = directory / "docker-compose.yml"
    compose.write_text("SYNTHETIC_PRIVATE_COMPOSE", encoding="utf-8")
    compose.chmod(0o640)
    return directory


@pytest.mark.parametrize("state", ["running", "paused", "exited", "created"])
def test_docker_lifecycle_is_not_changed(tmp_path, monkeypatch, state):
    directory = project(tmp_path)
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(tmp_path)!r}\n"
                         "docker = {'forgejo': {}}\ndocker_sablier = {'enabled': True}\n", encoding="utf-8")
    def read(*args):
        responses = {
            (*docker_drift.DOCKER, "ps", "--all", "--no-trunc", "--filter",
             "label=com.docker.compose.project.working_dir", "--format", docker_drift.LIST_FORMAT):
                "\t".join(map(json.dumps, (str(directory), "forgejo", "true", "forgejo", state, CID))),
            (*docker_drift.DOCKER, "inspect", "--type", "container", "--format", docker_drift.IMAGE_FORMAT, "--", CID):
                "\t".join(map(json.dumps, (CID, "forgejo:17", IMAGE))),
            (*docker_drift.DOCKER, "image", "inspect", "--format", "{{.Id}}", "--", "forgejo:17"): IMAGE,
        }
        return responses[args]
    monkeypatch.setattr(config_drift, "query", read)
    compose = directory / "docker-compose.yml"
    original = compose.read_bytes(), compose.stat().st_mtime_ns
    rows = config_drift.audit([inventory], root=tmp_path, home=tmp_path, username="tester")
    assert {row["setting"]: row["status"] for row in rows}["docker"] == "unknown"
    assert "SYNTHETIC_PRIVATE_COMPOSE" not in json.dumps(rows)
    assert (compose.read_bytes(), compose.stat().st_mtime_ns) == original


@pytest.mark.parametrize("label,group", [("", ""), ("true", "other")])
def test_docker_label_drift(tmp_path, label, group):
    directory = project(tmp_path)
    def read(*args):
        assert args[0:4] == ("docker", "--host=unix:///var/run/docker.sock", "ps", "--all")
        return "\t".join(map(json.dumps, (str(directory), "forgejo", label, group, "paused", CID)))
    assert docker_drift.projects_current({"forgejo": {}}, {"enabled": True}, tmp_path, read) is False


def test_docker_absent_and_foreign_units(tmp_path):
    def unexpected(*_args):
        pytest.fail("No daemon access needed for ownership evidence")
    assert docker_drift.projects_current({"forgejo": {}}, {}, tmp_path, unexpected) is False
    unit = tmp_path / ".config/systemd/user/forgejo.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nExecStart=/bin/true\n", encoding="utf-8")
    assert docker_drift.projects_current({"forgejo": {}}, {}, tmp_path, unexpected) is None
    assert docker_drift.projects_current({}, {}, tmp_path, unexpected) is None


def test_docker_stale_generated_unit_and_data_preserved(tmp_path):
    directory = project(tmp_path, enabled=False)
    def unexpected(*_args):
        pytest.fail("Stale generated unit can be detected without Docker")
    data = directory / "data"
    data.mkdir()
    assert docker_drift.projects_current({}, {}, tmp_path, unexpected) is False
    assert data.is_dir()


def test_docker_no_owned_containers_is_drift(tmp_path):
    project(tmp_path, enabled=False)
    def read(*args):
        assert args[0:4] == ("docker", "--host=unix:///var/run/docker.sock", "ps", "--all")
        return ""
    assert docker_drift.projects_current({"forgejo": {}}, {}, tmp_path, read) is False


def test_image_evidence_detects_local_image_drift():
    responses = {
        (*docker_drift.DOCKER, "inspect", "--type", "container", "--format", docker_drift.IMAGE_FORMAT, "--", CID):
            "\t".join(map(json.dumps, (CID, "forgejo:17", IMAGE))),
        (*docker_drift.DOCKER, "image", "inspect", "--format", "{{.Id}}", "--", "forgejo:17"): IMAGE,
    }
    def query(*args):
        return responses[args]
    desired = {"forgejo": {"image": "docker.io/library/forgejo:17"}}
    assert docker_drift.images_current({CID: ("forgejo", "forgejo")}, desired, query) is True
    responses[(*docker_drift.DOCKER, "image", "inspect", "--format", "{{.Id}}", "--", "forgejo:17")] = OTHER_IMAGE
    assert docker_drift.images_current({CID: ("forgejo", "forgejo")}, desired, query) is False
    desired["forgejo"]["image"] = "forgejo:18"
    assert docker_drift.images_current({CID: ("forgejo", "forgejo")}, desired, query) is False


def test_sablier_provider_saved_config(tmp_path):
    repository = Path(__file__).resolve().parents[1]
    provider_dir = tmp_path / ".docker/sablier"
    provider_dir.mkdir(parents=True)
    for name, template, variables in (
        ("sablier.yaml", "templates/sablier/sablier.yaml.j2", {"provider_strategy": "pause", "default_duration": "15m"}),
        ("docker-compose.yml", "templates/docker/sablier/docker-compose.yml.j2", {"sablier_version": "latest", "homedir": str(tmp_path)}),
    ):
        target = provider_dir / name
        target.write_text(docker_drift.simple_template(repository, template, variables), encoding="utf-8")
        target.chmod(0o640)
    def read(*args):
        assert args == (*docker_drift.DOCKER, "ps", "--all", "--filter",
                        "label=com.docker.compose.project.working_dir=" + str(provider_dir),
                        "--filter", "label=com.docker.compose.service=sablier", "--format", "{{.State}}")
        return "running\n"
    assert docker_drift.provider_current({"enabled": True}, tmp_path, repository, read) is True
    assert docker_drift.provider_current({"enabled": True}, tmp_path, None, read) is None
    assert docker_drift.provider_current({"enabled": True, "provider_strategy": "stop"}, tmp_path, repository, read) is False
    assert docker_drift.provider_current({"enabled": False}, tmp_path, repository, read) is None


def test_battery_policy_and_disabled_gate(tmp_path):
    repository = Path(__file__).resolve().parents[1]
    config = {"docker": {"forgejo": {}}, "docker_power_save": ["forgejo"]}
    folder = tmp_path / "etc/docker"
    folder.mkdir(parents=True)
    target = folder / "battery-containers.conf"
    target.write_text("BATTERY_CONTAINERS=(\n    forgejo\n)\n", encoding="utf-8")
    for name, relative in (
        ("docker-power-manager", "usr/local/sbin/docker-power-manager"),
        ("docker-power-monitor", "usr/local/sbin/docker-power-monitor"),
        ("docker-power-monitor.service", "etc/systemd/system/docker-power-monitor.service"),
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((repository / "files/docker-battery-saver" / name).read_bytes())
    def forbidden(*args):
        pytest.fail(f"Unexpected query: {args}")
    assert docker_drift.power_policy_current(config, tmp_path, repository, forbidden) is None
    target.write_text("BATTERY_CONTAINERS=(\n)\n", encoding="utf-8")
    assert docker_drift.power_policy_current(config, tmp_path, repository, forbidden) is False
    assert docker_drift.power_policy_current({**config, "docker_power_monitor": False}, tmp_path, repository, forbidden) is None


@pytest.mark.parametrize("state", ["running", "paused", "exited", "created"])
def test_complete_project_evidence_verifies_selected_configuration(tmp_path, monkeypatch, state):
    repository = Path(__file__).resolve().parents[1]
    directory = project(tmp_path)
    desired = {"forgejo": {"port": 8027}}
    sablier = {"enabled": True}
    source = (repository / "templates/docker/forgejo/docker-compose.yml.j2").read_text(encoding="utf-8")
    values = docker_service_config.compose_options("forgejo", desired["forgejo"], "UTC")
    compose = directory / "docker-compose.yml"
    compose.write_text(docker_service_config.render_compose(source, {**values, "homedir": str(tmp_path)}), encoding="utf-8")
    override_source = (repository / "templates/docker/sablier-override.yml.j2").read_text(encoding="utf-8")
    override = directory / "docker-compose.sablier.yml"
    override.write_text(docker_service_config.render_compose(
        override_source, {"sablier_services": ["forgejo"], "sablier_group": "forgejo"}), encoding="utf-8")
    replies = {
        (*docker_drift.DOCKER, "ps", "--all", "--no-trunc", "--filter",
         "label=com.docker.compose.project.working_dir", "--format", docker_drift.LIST_FORMAT):
            "\t".join(map(json.dumps, (str(directory), "forgejo", "true", "forgejo", state, CID))),
        (*docker_drift.DOCKER, "inspect", "--type", "container", "--format", docker_drift.IMAGE_FORMAT, "--", CID):
            "\t".join(map(json.dumps, (CID, "forgejo:17", IMAGE))),
        (*docker_drift.DOCKER, "image", "inspect", "--format", "{{.Id}}", "--", "forgejo:17"): IMAGE,
    }

    def query(*args):
        return replies[args]

    evidence = [True]

    def runtime(identities, policies, selected_query, credentials):
        assert identities == {CID: ("forgejo", "forgejo")} and selected_query is query
        assert set(policies["forgejo"][0]) == {"forgejo"} and credentials is False
        return evidence[0]

    monkeypatch.setattr(docker_drift.docker_runtime_drift, "container_policies", runtime)
    before = compose.read_bytes(), override.read_bytes(), compose.stat().st_mtime_ns
    assert docker_drift.projects_current(desired, sablier, tmp_path, query, repository=repository) is True
    evidence[0] = None
    assert docker_drift.projects_current(desired, sablier, tmp_path, query, repository=repository) is None
    evidence[0] = False
    assert docker_drift.projects_current(desired, sablier, tmp_path, query, repository=repository) is False
    assert (compose.read_bytes(), override.read_bytes(), compose.stat().st_mtime_ns) == before
