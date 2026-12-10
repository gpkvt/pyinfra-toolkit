"""Docker systemd and Sablier reconciliation task tests."""

from types import SimpleNamespace

import pytest

from common import compose_configuration_matches, compose_container_images_match, deployment_uid


def test_docker_uid_reads_are_scoped_to_host_and_deployment():
    requests = []

    def fake_host(source):
        def get_fact(_fact, command, **kwargs):
            assert kwargs == {"_sudo": False}
            requests.append((source, command))
            return values[source, command]

        return SimpleNamespace(state=object(), get_fact=get_fact)

    values = {
        ("primary", "id -u tester"): "1000",
        ("primary", "id -u"): "0",
        ("secondary", "id -u tester"): "2000",
    }
    primary = fake_host("primary")
    secondary = fake_host("secondary")
    for _ in range(2):
        assert deployment_uid(primary, "tester") == "1000"
        assert deployment_uid(primary) == "0"
    assert deployment_uid(secondary, "tester") == "2000"
    assert len(requests) == 3

    values["primary", "id -u tester"] = "3000"
    primary.state = object()
    assert deployment_uid(primary, "tester") == "3000"


def test_docker_systemd_commands_run_as_configured_user_when_root(pyinfra_task_harness):
    """Root-driven deployments must execute user-systemd commands as the owner."""
    module = pyinfra_task_harness.load("docker.py", {
        "username": "tester",
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": False},
    })
    sudo_flags = []
    status_sudo_flags = []
    def get_fact(_fact, command="", **kwargs):
        sudo_flags.append(kwargs.get("_sudo"))
        if "show --property=ActiveState --value custom" in command:
            status_sudo_flags.append(kwargs.get("_sudo"))
        if command == "id -u":
            return "0"
        if command == "id -u tester":
            return "1000"
        if "--dry-run up --no-deps -d" in command:
            return "Container custom Running"
        if "show --property=ActiveState --value custom" in command:
            return "active"
        return ""

    pyinfra_task_harness.host.get_fact = get_fact
    module.deploy_docker_service("custom", "Custom", "/home/tester", username="tester")
    service_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    )
    assert service_call["_if"]() is False
    assert service_call["commands"][0].startswith("runuser -u tester -- env ")
    assert False in sudo_flags
    assert status_sudo_flags == [False]


def test_docker_systemd_commands_use_current_configured_user(pyinfra_task_harness):
    """Deployments already running as the configured user avoid runuser."""
    module = pyinfra_task_harness.load("docker.py", {
        "username": "tester",
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": False},
    })
    sudo_flags = []
    status_sudo_flags = []
    def get_fact(_fact, command="", **kwargs):
        sudo_flags.append(kwargs.get("_sudo"))
        if "show --property=ActiveState --value custom" in command:
            status_sudo_flags.append(kwargs.get("_sudo"))
        if command in {"id -u", "id -u tester"}:
            return "1000"
        if "--dry-run up --no-deps -d" in command:
            return "Container custom Running"
        if "show --property=ActiveState --value custom" in command:
            return "active"
        return ""

    pyinfra_task_harness.host.get_fact = get_fact
    module.deploy_docker_service("custom", "Custom", "/home/tester", username="tester")
    service_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    )
    assert service_call["_if"]() is False
    assert service_call["commands"][0].startswith("env XDG_RUNTIME_DIR=/run/user/1000")
    assert False in sudo_flags
    assert status_sudo_flags == [False]


def test_docker_service_restarts_when_sablier_labels_drift(pyinfra_task_harness):
    """Existing containers with missing Sablier labels trigger service preparation."""
    module = pyinfra_task_harness.load("docker.py", {
        "username": "tester",
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": True},
    })
    def get_fact(_fact, command="", **_kwargs):
        if command.startswith("id -u"):
            return "1000"
        if "show --property=ActiveState --value custom" in command:
            return "active"
        if "container_ids=" in command:
            return "drift"
        return ""

    pyinfra_task_harness.host.get_fact = get_fact
    module.deploy_docker_service(
        "custom", "Custom", "/home/tester", compose_services=["web", "db"]
    )
    reconcile_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Recreate custom containers with Sablier labels"
    )
    restart_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    )
    assert reconcile_call["_if"]() is True
    reconciliation = next(result for _, _, kwargs, result in pyinfra_task_harness.operation_results
                          if kwargs is reconcile_call)
    reconciliation.changed = True
    assert restart_call["_if"]() is True


@pytest.mark.parametrize("state", ["running", "paused", "exited", "created"])
@pytest.mark.parametrize("labels_changed", [False, True])
def test_sablier_reconciliation_respects_container_state(
    pyinfra_task_harness, state, labels_changed,
):
    """Existing Sablier containers must not be started solely due to lifecycle state."""
    module = pyinfra_task_harness.load("docker.py", {
        "username": "tester",
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": True},
    })
    queries = []

    def get_fact(_fact, command="", **_kwargs):
        queries.append(command)
        if command.startswith("id -u"):
            return "1000"
        if "show --property=ActiveState --value custom" in command:
            return "active"
        if "container_ids=" in command:
            return "match"
        if "--dry-run up --no-deps -d" in command:
            raise AssertionError("Sablier must not plan to start paused containers")
        if "containers=$(docker compose" in command:
            assert "ps -a -q" in command
            return "match"
        raise AssertionError(f"Unexpected fact for {state}: {command}")

    pyinfra_task_harness.host.get_fact = get_fact
    module.deploy_docker_service(
        "custom", "Custom", "/home/tester", compose_services=["web", "db"],
        username="tester",
    )
    restart_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    )
    labels = next(
        result for _namespace, _name, kwargs, result in pyinfra_task_harness.operation_results
        if kwargs.get("name") == "Recreate custom containers with Sablier labels"
    )
    labels.changed = labels_changed
    assert restart_call["_if"]() is labels_changed
    assert any("containers=$(docker compose" in query for query in queries) is not labels_changed
    assert not any("--dry-run up --no-deps -d" in query for query in queries)


def test_docker_service_starts_when_systemd_unit_is_inactive(pyinfra_task_harness):
    """Inactive systemd units are detected without a failing is-active fact."""
    module = pyinfra_task_harness.load("docker.py", {
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": False},
    })
    commands = []
    def get_fact(_fact, command="", **_kwargs):
        commands.append(command)
        if command.startswith("id -u"):
            return "1000"
        if "show --property=ActiveState --value custom" in command:
            return "inactive"
        raise AssertionError("Unexpected fact: " + command)

    pyinfra_task_harness.host.get_fact = get_fact
    module.deploy_docker_service("custom", "Custom", "/home/tester")
    assert any(
        "show --property=ActiveState --value custom" in command
        for command in commands
    )
    assert not any("is-active custom" in command for command in commands)
    service_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    )
    assert service_call["commands"][-1].endswith("start custom")
    assert service_call["_if"]() is True


def test_docker_service_uses_configured_compose_services_on_first_deployment(
    pyinfra_task_harness,
):
    """Static Compose services avoid querying a file not yet deployed."""
    module = pyinfra_task_harness.load("docker.py", {
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": True},
    })
    commands = []
    def get_fact(_fact, command="", **_kwargs):
        commands.append(command)
        if command.startswith("id -u"):
            return "1000"
        if "show --property=ActiveState --value custom" in command:
            return "active"
        if "docker inspect" in command:
            return "match"
        raise AssertionError("Unexpected fact during first deployment: " + command)
    pyinfra_task_harness.host.get_fact = get_fact
    module.deploy_docker_service(
        "custom",
        "Custom",
        "/home/tester",
        compose_services=["worker", "web", "database"],
    )
    assert not any("config --services" in command for command in commands)
    override_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "template"
        and kwargs.get("src") == "templates/docker/sablier-override.yml.j2"
    )
    assert override_call["sablier_services"] == ["database", "web", "worker"]


def test_sablier_shell_arguments_quote_user_and_compose_paths(pyinfra_task_harness):
    """Configured usernames and home paths are passed as single shell arguments."""
    pyinfra_task_harness.load("docker_sablier.py", {
        "username": "tester",
        "homedir": "/home/test user",
        "docker_sablier": {"enabled": True, "version": "1.20.0"},
    })

    linger = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Enable lingering for Docker service user"
    )
    pull = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Pull Sablier image"
    )
    start = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Ensure Sablier container is running"
    )

    assert linger["commands"] == ["loginctl enable-linger tester"]
    assert pull["commands"] == [
        "docker compose -f '/home/test user/.docker/sablier/docker-compose.yml' pull"
    ]
    assert start["commands"] == [
        "docker compose -f '/home/test user/.docker/sablier/docker-compose.yml' up -d"
    ]


def test_docker_image_pull_quotes_compose_path_with_spaces(pyinfra_task_harness):
    """The image-pull command must treat the Compose path as one argument."""
    module = pyinfra_task_harness.load("docker.py", {
        "username": "tester",
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": False},
    })
    module.deploy_docker_service(
        "custom", "Custom", "/home/test user", username="tester"
    )

    pull = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Pull custom Docker images"
    )
    assert pull["commands"] == [
        "docker compose -f '/home/test user/.docker/custom/docker-compose.yml' pull"
    ]




def test_compose_configuration_matches_when_dry_run_is_a_noop():
    """Compose reports Running for containers that already match."""

    class FakeHost:
        def get_fact(self, _fact, command, **_kwargs):
            assert "--dry-run up --no-deps -d" in command
            return "Container web-1 Running"

    assert compose_configuration_matches(FakeHost(), "docker compose -f compose.yml")


def test_compose_configuration_ignores_non_container_dry_run_actions():
    """Network setup output must not restart already converged services."""

    class FakeHost:
        def get_fact(self, _fact, command, **_kwargs):
            assert "--dry-run up --no-deps -d" in command
            return (
                "DRY-RUN MODE - Network app_default Created\n"
                "DRY-RUN MODE - Container app-web-1 Running\n"
                "DRY-RUN MODE - Container app-db-1 Healthy"
            )

    assert compose_configuration_matches(
        FakeHost(), "docker compose -f docker-compose.yml"
    )


def test_compose_configuration_requires_container_status_evidence():
    """Unrelated successful planner output cannot hide a missing container."""

    class FakeHost:
        def get_fact(self, _fact, _command, **_kwargs):
            return "DRY-RUN MODE - Network app_default Created"

    assert not compose_configuration_matches(
        FakeHost(), "docker compose -f docker-compose.yml"
    )


def test_compose_configuration_recognizes_started_and_recreating_containers():
    """Genuine container lifecycle changes still require reconciliation."""

    for action in ("Creating", "Recreating", "Starting", "Removing"):
        class FakeHost:
            def get_fact(self, _fact, _command, expected=action, **_kwargs):
                return (
                    "DRY-RUN MODE - Network app_default Created\n"
                    f"DRY-RUN MODE - Container app-web-1 {expected}"
                )

        assert not compose_configuration_matches(
            FakeHost(), "docker compose -f docker-compose.yml"
        )


def test_compose_configuration_detects_recreation_in_dry_run():
    """Compose's own planner identifies stale service configuration."""

    class FakeHost:
        def get_fact(self, _fact, command, **_kwargs):
            assert "--dry-run up --no-deps -d" in command
            return "Container web-1 Recreated"

    assert not compose_configuration_matches(FakeHost(), "docker compose -f compose.yml")


def test_compose_configuration_detects_missing_or_stopped_services():
    """A planned create or start is a required deployment change."""

    for action in ("Container web-1 Created", "Container web-1 Started"):
        class FakeHost:
            def get_fact(self, _fact, command, expected=action, **_kwargs):
                assert "--dry-run up --no-deps -d" in command
                return expected

        assert not compose_configuration_matches(
            FakeHost(), "docker compose -f compose.yml"
        )



def test_compose_configuration_ignores_dependency_health_during_dry_run():
    """The planner must not wait for dependency health to inspect this service."""

    class FakeHost:
        def get_fact(self, _fact, command, **_kwargs):
            assert "--dry-run up --no-deps -d" in command
            assert "|| true" in command
            return "Container app-1 Running"

    assert compose_configuration_matches(FakeHost(), "docker compose -f compose.yml")


def test_compose_configuration_treats_dry_run_errors_as_drift():
    """A failed planner check must request reconciliation, not abort pyinfra."""

    class FakeHost:
        def get_fact(self, _fact, command, **_kwargs):
            assert "--dry-run up --no-deps -d" in command
            return "dependency db failed to start"

    assert not compose_configuration_matches(FakeHost(), "docker compose -f compose.yml")


def test_compose_configuration_treats_empty_dry_run_as_drift():
    """Missing planner output is inconclusive and must not be considered current."""

    class FakeHost:
        def get_fact(self, _fact, _command, **_kwargs):
            return ""

    assert not compose_configuration_matches(FakeHost(), "docker compose -f compose.yml")


@pytest.mark.parametrize("output,expected", [
    ("match", True), (["match"], True), ("drift", False),
    ("", False), (None, False), ("unexpected", False),
])
def test_compose_image_check_requires_positive_evidence(output, expected):
    """Missing or failed inspection output must never be treated as a match."""
    class FakeHost:
        def get_fact(self, _fact, command, **kwargs):
            assert "ps -a -q" in command
            assert kwargs == {"_sudo": False}
            return output

    assert compose_container_images_match(FakeHost(), "docker compose -f compose.yml") is expected
