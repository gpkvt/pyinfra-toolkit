"""Keep the weekly Docker service checks complete and their findings fixed."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import integration_docker_services as checks

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/docker-services.yml"
SERVICES = {path.stem for path in (ROOT / "tasks/docker").glob("*.py")}


def load(harness, monkeypatch, service, options=None):
    """Load one service task with the credentials used by the weekly check."""
    monkeypatch.delitem(sys.modules, "tasks.docker", raising=False)
    monkeypatch.setattr(
        harness.host, "toolkit_secrets",
        {"docker": {service: checks.synthetic_secrets(service)}}, raising=False,
    )
    harness.load(f"docker/{service}.py", {"homedir": "/home/tester", "docker": {service: options or {}}})
    return harness.calls


def named(calls, text):
    """Return the arguments of the only operation whose name contains the text."""
    matches = [call for call in calls if text in str(call[-1].get("name", ""))]
    assert len(matches) == 1, [call[-1].get("name") for call in calls]
    return matches[0][-1]


def test_every_service_has_a_check():
    assert set(checks.CHECKS) == SERVICES
    assert all(checks.CHECKS.values())


def test_workflow_runs_weekly_and_selects_every_service(tmp_path):
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d+ \d+ \* \* [0-6]", workflow["on"]["schedule"][0]["cron"])
    assert workflow["permissions"] == {"contents": "read"}
    service = workflow["jobs"]["service"]
    assert service["strategy"]["fail-fast"] is False
    assert service["runs-on"].startswith("ubuntu-")

    script = next(step["run"] for step in workflow["jobs"]["select"]["steps"] if step.get("id") == "select")

    def select(requested):
        output = tmp_path / "output"
        output.unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", "-e", "-c", script], cwd=ROOT, check=False, capture_output=True, text=True, timeout=30,
            env={"PATH": "/usr/bin:/bin", "SERVICE": requested, "GITHUB_OUTPUT": str(output)},
        )
        return result.returncode, output.read_text(encoding="utf-8")

    code, output = select("")
    assert code == 0 and set(json.loads(output.removeprefix("services="))) == SERVICES
    assert select("paperless") == (0, 'services=["paperless"]\n')
    code, output = select("unknown; true")
    assert code != 0 and not output


def test_checks_refuse_to_change_other_machines(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "self-hosted")
    with pytest.raises(RuntimeError, match="disposable"):
        checks.require_disposable_vm()


def test_failure_report_hides_generated_credentials(monkeypatch, capsys):
    monkeypatch.setattr(checks.subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess(
        [], 0, stdout="login failed for synthetic-value-51", stderr="synthetic-value-51",
    ))
    checks.Service("redis", {}).report({"password": "synthetic-value-51"})
    output = capsys.readouterr().out
    assert "synthetic-value-51" not in output
    assert "login failed for [redacted]" in output


def test_grafana_receives_its_password_and_a_writable_directory(pyinfra_task_harness, monkeypatch):
    calls = load(pyinfra_task_harness, monkeypatch, "grafana")
    environment = named(calls, "Configure private grafana environment")["src"].getvalue()
    assert "GF_SECURITY_ADMIN_PASSWORD=" in environment
    assert "-o 472 -g 0 " in named(calls, "grafana/data")["commands"][0]


def test_prometheus_can_read_its_configuration_and_write_its_database(pyinfra_task_harness, monkeypatch):
    calls = load(pyinfra_task_harness, monkeypatch, "prometheus")
    assert named(calls, "Create Prometheus configuration directory")["mode"] == "755"
    assert named(calls, "Deploy Prometheus scrape configuration")["mode"] == "644"
    assert "-o 65534 -g 65534 " in named(calls, "prometheus/data")["commands"][0]


@pytest.mark.parametrize(("result", "expected"), [("Success", True), ("No changes", False)])
def test_an_image_update_between_deployments_is_recognized(result, expected):
    output = (
        "Starting operation: tasks/docker/grav.py | Configure grav \n    @local Success\n\n"
        f"Starting operation: tasks/docker/grav.py | Pull grav Docker images \n    @local {result}\n"
    )
    assert checks.pulled_new_image(output) is expected


@pytest.mark.parametrize("existing", [None, {"user": "33", "group": "33", "mode": 755}])
@pytest.mark.parametrize(("service", "name"), [("tasmoadmin", "TasmoAdmin"), ("grav", "Grav")])
def test_data_directory_metadata_is_left_to_the_container(pyinfra_task_harness, monkeypatch, service, name, existing):
    harness = pyinfra_task_harness
    operation = named(load(harness, monkeypatch, service), f"Create {name} data directory")
    monkeypatch.setattr(harness.host, "get_fact", lambda _fact, path: existing)
    assert operation["_if"]() is (existing is None)


@pytest.mark.parametrize(("state", "copies"), [("missing", True), ("present", False)])
def test_icinga_defaults_are_copied_only_without_a_configuration(pyinfra_task_harness, monkeypatch, state, copies):
    harness = pyinfra_task_harness
    calls = load(harness, monkeypatch, "icinga")
    operation = named(calls, "default Icinga 2 configuration")
    requests = []

    def get_fact(_fact, command, **_kwargs):
        requests.append(command)
        return [state]

    monkeypatch.setattr(harness.host, "get_fact", get_fact)
    assert operation["_if"]() is copies
    assert "/home/tester/.docker/icinga/icinga2/etc/icinga2/icinga2.conf" in requests[0]
    assert "--no-clobber" in operation["commands"][0]


def test_mosquitto_replaces_the_password_file_of_an_earlier_start(tmp_path):
    """Run the real start command twice with a mosquitto_passwd that refuses existing files."""
    template = (ROOT / "templates/docker/mosquitto/docker-compose.yml.j2").read_text(encoding="utf-8")
    compose = yaml.safe_load(re.sub(r"\{\{.*?\}\}", "x", template))
    script = compose["services"]["mosquitto"]["command"][-1].replace("$$", "$").replace("/mosquitto/", f"{tmp_path}/")
    (tmp_path / "data").mkdir()
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name, body in {
        "mosquitto_passwd": '[ ! -e "$2" ] || exit 1\ncat > "$2"',
        "mosquitto": "exit 0",
        "chown": "exit 0",
    }.items():
        (binaries / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (binaries / name).chmod(0o755)
    for password in ("synthetic-first", "synthetic-second"):
        result = subprocess.run(
            ["/bin/sh", "-ec", script], check=False, capture_output=True, text=True, timeout=10,
            env={"PATH": f"{binaries}:/usr/bin:/bin", "MQTT_USERNAME": "ci", "MQTT_PASSWORD": password},
        )
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "data/passwordfile").read_text(encoding="utf-8") == f"{password}\n{password}\n"


@pytest.mark.parametrize(("marker", "seeded"), [("OK", True), ("ERROR migration failed", False)])
def test_mdmesh_is_seeded_only_after_all_migrations(pyinfra_task_harness, monkeypatch, tmp_path, marker, seeded):
    """The server reports its result on the third request, long after the first tables exist."""
    harness = pyinfra_task_harness
    monkeypatch.delitem(sys.modules, "tasks.docker", raising=False)
    monkeypatch.setattr(harness.host, "toolkit_secrets",
                        {"docker": {"mdmesh": checks.synthetic_secrets("mdmesh")}}, raising=False)
    harness.load("docker/mdmesh.py", {
        "homedir": str(tmp_path), "docker": {"mdmesh": {**checks.service_options("mdmesh"), "version": "1.0.0"}},
    })
    command = named(harness.calls, "Initialize MDMesh database")["commands"][0]

    root = tmp_path / ".docker/mdmesh"
    (root / "bootstrap").mkdir(parents=True)
    (root / ".env").write_text("ADMIN_PASSWORD=synthetic\n", encoding="utf-8")
    (root / "bootstrap/db.sh").write_text(
        "mdm_db_state() { echo fresh; }\n"
        "mdm_seed() { wc -l < requests > seeded; }\n"
        "mdm_post_seed() { :; }\n", encoding="utf-8",
    )
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name, body in {
        "sleep": "exit 0",
        "docker": 'case "$*" in *initialized.txt) echo x >> requests; '
                  f'[ "$(wc -l < requests)" -lt 3 ] || echo "{marker}";; esac',
    }.items():
        (binaries / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (binaries / name).chmod(0o755)
    result = subprocess.run(
        ["/bin/sh", "-c", command], check=False, capture_output=True, text=True, timeout=20,
        env={"PATH": f"{binaries}:/usr/bin:/bin"},
    )
    assert (result.returncode == 0) is seeded, result.stderr
    assert (root / "seeded").exists() is seeded
    if seeded:
        assert (root / "seeded").read_text(encoding="utf-8").strip() == "3"


@pytest.mark.parametrize(("host_id", "container_id"), [("1000", "1000"), ("1001", "1001"), ("0", "1000")])
def test_forgejo_uses_the_ids_of_the_host_user(pyinfra_task_harness, monkeypatch, host_id, container_id):
    harness = pyinfra_task_harness
    harness.explicit_facts.update({
        ("Command", "id -u"): host_id,
        ("Command", "id -u YOUR_USERNAME"): host_id, ("Command", "id -g YOUR_USERNAME"): host_id,
    })
    calls = load(harness, monkeypatch, "forgejo", {"image": "codeberg.org/forgejo/forgejo:17"})
    assert f"-o {container_id} -g {container_id} " in named(calls, "forgejo/data")["commands"][0]
    compose = named(calls, "Configure forgejo")
    assert (compose["uid"], compose["gid"]) == (container_id, container_id)
