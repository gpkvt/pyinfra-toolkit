"""MDMesh must validate configuration before downloading or seeding anything."""
import builtins
import shlex
import sys
import types

import pytest


@pytest.fixture(name="mdmesh_harness")
def fixture_mdmesh_harness(pyinfra_task_harness, monkeypatch):
    """Use only the operation recorder and synthetic credentials."""
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    deployments, directories = [], []
    docker = types.ModuleType("tasks.docker")
    docker.deploy_docker_service = lambda **kwargs: deployments.append(kwargs)
    docker.ensure_numeric_directory = lambda *args: directories.append(args)
    monkeypatch.setitem(sys.modules, "tasks.docker", docker)
    monkeypatch.setattr(builtins, "secrets", {"docker": {"mdmesh": {
        "database_password": "db-test-" + "x" * 32,
        "hash_secret": "hash-test-" + "x" * 32,
        "admin_password": "admin-test-" + "x" * 32,
    }}})
    return harness, deployments, directories


@pytest.mark.parametrize("overrides, message", [
    ({"version": "v1.2.3"}, "pinned semantic version"),
    ({"version": 123}, "pinned semantic version"),
    ({"domain": "not a domain"}, "valid public DNS hostname"),
    ({"domain": True}, "valid public DNS hostname"),
    ({"port": True}, "integer between"),
    ({"port": 65536}, "integer between"),
    ({"admin_email": "invalid"}, "valid email address"),
    ({"admin_email": 123}, "valid email address"),
    ({"image_owner": "INVALID"}, "lowercase container registry owner"),
    ({"github_repo": "no-owner"}, "owner/repository format"),
    ({"trusted_proxies": "127.0.0.1"}, "non-empty proxy CIDRs"),
    ({"trusted_proxies": [""]}, "non-empty proxy CIDRs"),
])
def test_invalid_mdmesh_configuration_has_no_side_effects(mdmesh_harness, overrides, message):
    harness, deployments, directories = mdmesh_harness
    settings = {"version": "0.5.0", "domain": "mdm.example.test", **overrides}
    with pytest.raises(ValueError, match=message):
        harness.load("docker/mdmesh.py", {"docker": {"mdmesh": settings}})
    assert not harness.calls
    assert not harness.fact_requests
    assert not deployments
    assert not directories


@pytest.mark.parametrize("value, message", [
    (None, "requires encrypted secrets"),
    (123, "at least 32 characters"),
    ("short", "at least 32 characters"),
    ("x" * 32 + "\n", "line breaks"),
    ("x" * 32 + "'", "quotes"),
], ids=["missing", "not-string", "short", "newline", "quote"])
def test_invalid_mdmesh_secret_is_rejected_without_side_effects(mdmesh_harness, value, message):
    harness, deployments, directories = mdmesh_harness
    getattr(builtins, "secrets")["docker"]["mdmesh"]["database_password"] = value
    with pytest.raises(ValueError, match=message):
        harness.load("docker/mdmesh.py", {"docker": {"mdmesh": {"version": "0.5.0", "domain": "mdm.example.test"}}})
    assert not harness.calls
    assert not harness.fact_requests
    assert not deployments
    assert not directories


@pytest.mark.parametrize("previous", ["CURRENT_VERSION='0.5.0'", ""])
def test_mdmesh_release_failure_uses_only_valid_existing_release(mdmesh_harness, previous):
    harness, deployments, directories = mdmesh_harness
    url = "https://api.github.com/repos/MDMesh-app/MDMesh/releases/latest"
    request = ("python3 -c " + shlex.quote(
        "import json, urllib.request; "
        f"request = urllib.request.Request({url!r}, "
        "headers={'User-Agent': 'pyinfra-mdmesh-task'}); "
        "print(json.load(urllib.request.urlopen(request, timeout=15))['tag_name'])"
    ) + " 2>/dev/null || true")
    fallback = "grep '^CURRENT_VERSION=' /home/tester/.docker/mdmesh/.env 2>/dev/null || true"
    harness.explicit_facts.update({("Command", request): "", ("Command", fallback): previous})
    data = {"username": "tester", "homedir": "/home/tester",
            "docker": {"mdmesh": {"domain": "mdm.example.test"}}}
    if not previous:
        with pytest.raises(ValueError, match="Unable to resolve"):
            harness.load("docker/mdmesh.py", data)
        assert not harness.calls
        assert not deployments
        assert not directories
    else:
        harness.load("docker/mdmesh.py", data)
        assert len(deployments) == 1
        assert deployments[0]["version"] == "0.5.0"
        assert deployments[0]["private_env"]["CURRENT_VERSION"] == "0.5.0"
        assert directories == [("/home/tester/.docker/mdmesh/postgres", 999, 999, "700")]
        downloads = [kwargs for namespace, name, kwargs in harness.calls
                     if (namespace, name) == ("files", "download")]
        assert len(downloads) == 3
        assert all("/refs/tags/v0.5.0/" in item["src"] for item in downloads)
    assert harness.fact_requests == [("Command", request), ("Command", fallback)]
