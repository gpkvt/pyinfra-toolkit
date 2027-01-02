"""Regression tests for safe CI workflows and documentation coverage."""

import ast
from pathlib import Path

import pytest
import yaml

import integration_deployment


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
FEATURE_REFERENCE = ROOT / "docs" / "feature-reference.md"
MKDOCS = ROOT / "mkdocs.yml"
DEPLOY = ROOT / "deploy.py"


INTEGRATION_WORKFLOWS = {"crypttab.yml", "rclone-crypt.yml", "systemd-boot.yml", "editor-profiles.yml", "zfs.yml",
                         "deployment.yml"}


CHECK_COMMANDS = {
    "pytest.yml": "ulimit -n 1024\nmake test",
    "pre-commit.yml": "make lint",
    "docs-check.yml": "make docs",
}


def test_actions_workflows_run_validation_on_prs_and_main():
    """Checks run on PRs and main without deploying or publishing."""
    found = {path.name for path in WORKFLOWS.glob("*.yml")}
    found.update(path.name for path in WORKFLOWS.glob("*.yaml"))
    assert found == set(CHECK_COMMANDS) | INTEGRATION_WORKFLOWS | {"manager-check.yml", "manager-full-validation.yml",
                                           "fints-integration.yml", "gpg-vault.yml", "docker-services.yml"}

    for filename, command in CHECK_COMMANDS.items():
        workflow = yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))
        assert "main" in workflow["on"]["push"]["branches"], filename
        assert {"pull_request", "workflow_dispatch"} <= workflow["on"].keys(), filename
        assert workflow["permissions"] == {"contents": "read"}, filename
        assert workflow["concurrency"]["cancel-in-progress"] is True, filename
        steps = [step for job in workflow["jobs"].values() for step in job["steps"]]
        assert any(step.get("uses", "").startswith("actions/checkout@") for step in steps), filename
        assert any(step.get("uses", "").startswith("actions/setup-python@")
                   and step.get("with", {}).get("python-version") == "3.12" for step in steps), filename
        assert any(step.get("run") == "uv sync --extra dev" for step in steps), filename
        required = [step for step in steps if step.get("run") == command]
        assert required and all(not step.get("continue-on-error", False) for step in required), filename
        assert all(not job.get("continue-on-error", False) for job in workflow["jobs"].values()), filename
        assert all(job.get("permissions", {"contents": "read"}) == {"contents": "read"}
                   for job in workflow["jobs"].values()), filename
        assert all("peaceiris/actions-gh-pages" not in step.get("uses", "")
                   and "pyinfra inventory.py deploy.py" not in step.get("run", "")
                   and "make deploy" not in step.get("run", "")
                   and "actions/deploy-pages" not in step.get("uses", "")
                   and "actions/upload-pages-artifact" not in step.get("uses", "") for step in steps), filename


def test_documentation_and_syntax_are_checked_without_publishing():
    """Both checks always report, and the generated site leaves no artifact."""
    workflow = yaml.safe_load((WORKFLOWS / "docs-check.yml").read_text(encoding="utf-8"))
    assert workflow["on"]["pull_request"] is None
    steps = [step for job in workflow["jobs"].values() for step in job["steps"]]
    assert [step["run"] for step in steps if step.get("run", "").startswith("make ")] == ["make compile", "make docs"]
    assert {step["uses"].split("@")[0] for step in steps if "uses" in step} == {
        "actions/checkout", "actions/setup-python", "actions/cache",
    }


def test_only_complexity_is_an_advisory_ci_check():
    """Functional validation cannot be masked by continue-on-error."""
    for filename in (*CHECK_COMMANDS, *INTEGRATION_WORKFLOWS, "manager-check.yml", "manager-full-validation.yml",
                     "fints-integration.yml", "gpg-vault.yml", "docker-services.yml"):
        workflow = yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))
        advisory = [step.get("run") for job in workflow["jobs"].values()
                    for step in job["steps"] if step.get("continue-on-error", False)]
        assert advisory == (["make lint-advisory"] if filename == "pre-commit.yml" else [])


def test_pytest_uploads_only_sanitized_results():
    """Keep raw failure messages out of retained artifacts."""
    workflow = yaml.safe_load((WORKFLOWS / "pytest.yml").read_text(encoding="utf-8"))
    steps = [step for job in workflow["jobs"].values() for step in job["steps"]]
    uploads = [step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")]
    assert uploads
    assert {step["with"]["path"] for step in uploads} == {
        "reports/pytest-summary.xml", "reports/coverage.xml",
    }
    assert any("pytest_report.py" in step.get("run", "") for step in steps)


def test_readme_badges_link_to_main_branch_check_results():
    """Automatic validation workflows have live main-branch status badges."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for filename in (*CHECK_COMMANDS, "manager-check.yml"):
        url = f"https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/{filename}"
        assert f"{url}/badge.svg?branch=main" in readme
        assert f"]({url})" in readme
    for filename in ("docs.yml", "publish-pages.yml"):
        assert f"actions/workflows/{filename}/badge.svg" not in readme


def test_feature_reference_covers_every_task_python_module():
    """The feature reference indexes every Python module below tasks/."""
    reference = FEATURE_REFERENCE.read_text(encoding="utf-8")
    modules = sorted((ROOT / "tasks").rglob("*.py"))

    missing = [
        path.relative_to(ROOT).as_posix()
        for path in modules
        if path.relative_to(ROOT).as_posix() not in reference
    ]

    assert not missing, f"Undocumented task modules: {missing}"


def test_feature_reference_documents_static_deploy_includes():
    """Every literal task include in deploy.py appears in the feature index."""
    tree = ast.parse(DEPLOY.read_text(encoding="utf-8"))
    includes = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    reference = FEATURE_REFERENCE.read_text(encoding="utf-8")

    missing = sorted(path for path in includes if path not in reference)
    assert not missing, f"Undocumented deploy includes: {missing}"


def test_feature_reference_is_in_mkdocs_navigation():
    """The complete feature index is reachable from the local documentation site."""
    navigation = MKDOCS.read_text(encoding="utf-8")
    assert "Feature reference: feature-reference.md" in navigation


def test_manager_workflow_runs_lint_and_tests_without_publishing_or_building_release():
    workflow = yaml.safe_load((WORKFLOWS / "manager-check.yml").read_text(encoding="utf-8"))
    triggers = workflow["on"]
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["push"]["paths"] == triggers["pull_request"]["paths"]
    assert set(triggers["push"]["paths"]) == {
        "apps/pyinfra-manager/**", ".github/workflows/manager-check.yml",
    }
    assert "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is True
    job = workflow["jobs"]["check"]
    assert job["defaults"]["run"]["working-directory"] == "apps/pyinfra-manager"
    assert not job.get("continue-on-error", False)
    assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}
    steps = job["steps"]
    commands = {step.get("run", "") for step in steps}
    assert {"make fmt-check", "make lint", "make test"} <= commands
    assert all(not step.get("continue-on-error", False) for step in steps)
    assert not any("cargo build" in command or "make build" in command
                   or "make deploy" in command or "make docs" in command for command in commands)
    assert not any("upload-artifact" in step.get("uses", "")
                   or "gh-pages" in step.get("uses", "") for step in steps)
    cache = next(step for step in steps if step.get("uses", "").startswith("Swatinem/rust-cache@"))
    assert cache["with"]["workspaces"] == "apps/pyinfra-manager -> target"


def test_full_manager_validation_is_explicit_and_never_publishes():
    """Run expensive checks on demand or changes to their dedicated workflow only."""
    filename = "manager-full-validation.yml"
    workflow = yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))
    triggers = workflow["on"]
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["push"]["paths"] == triggers["pull_request"]["paths"] == [f".github/workflows/{filename}"]
    assert "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is True
    for job in workflow["jobs"].values():
        assert not job.get("continue-on-error", False)
        assert job["defaults"]["run"]["working-directory"] == "apps/pyinfra-manager"
        assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}
        steps = job["steps"]
        commands = {step.get("run", "") for step in steps}
        assert {"make fmt-check", "make lint", "make test"} <= commands
        assert any("make build" in command and "test -x target/release/pyinfra-manager" in command
                   for command in commands)
        assert all(not step.get("continue-on-error", False) for step in steps)
        assert not any("upload-artifact" in step.get("uses", "") or "gh-pages" in step.get("uses", "")
                       or "make deploy" in step.get("run", "") for step in steps)


def test_fints_integration_is_isolated_and_required():
    """Run disposable API tests on relevant PRs without deployment privileges."""
    workflow = yaml.safe_load((WORKFLOWS / "fints-integration.yml").read_text(encoding="utf-8"))
    assert set(workflow["on"]) == {"pull_request", "workflow_dispatch"}
    assert "files/docker/firefly-iii/**" in workflow["on"]["pull_request"]["paths"]
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is True
    job = workflow["jobs"]["integration"]
    assert not job.get("continue-on-error", False)
    assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}
    assert any(step.get("run") == "bash .github/ci/fints-integration.sh" for step in job["steps"])
    assert all(not step.get("continue-on-error", False) for step in job["steps"])


def test_gpg_vault_workflow_checks_extension_without_publishing():
    """Compile and test the extension on relevant changes with read-only permissions."""
    filename = "gpg-vault.yml"
    workflow = yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))
    triggers = workflow["on"]
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["push"]["paths"] == triggers["pull_request"]["paths"]
    assert set(triggers["push"]["paths"]) == {
        "vscode/gpg-vault/**", f".github/workflows/{filename}",
    }
    assert "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is True
    job = workflow["jobs"]["test"]
    assert job["defaults"]["run"]["working-directory"] == "vscode/gpg-vault"
    assert not job.get("continue-on-error", False)
    assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}
    steps = job["steps"]
    commands = {step["run"] for step in steps if "run" in step}
    assert commands == {"npm ci", "npm test"}
    assert all(not step.get("continue-on-error", False) for step in steps)
    assert all(step.get("uses", "").startswith(("actions/checkout@", "actions/setup-node@"))
               for step in steps if "uses" in step)


def test_workstation_integration_workflows_are_isolated_and_required():
    """Require explicit, read-only CI test workflows without deployment."""
    for filename in INTEGRATION_WORKFLOWS:
        workflow = yaml.safe_load((WORKFLOWS / filename).read_text(encoding="utf-8"))
        triggers = workflow["on"]
        assert triggers["push"]["branches"] == ["main"]
        assert triggers["push"]["paths"] == triggers["pull_request"]["paths"]
        assert "workflow_dispatch" in triggers
        assert workflow["permissions"] == {"contents": "read"}
        assert workflow["concurrency"]["cancel-in-progress"] is True
        for job in workflow["jobs"].values():
            assert not job.get("continue-on-error", False)
            assert all(not step.get("continue-on-error", False) for step in job["steps"])
            assert any("tests/integration_" in step.get("run", "") or "bash .github/ci/systemd-boot-integration.sh" in step.get("run", "") for step in job["steps"])
            assert all("make deploy" not in step.get("run", "") for step in job["steps"])


@pytest.mark.parametrize("environment", [
    {}, {"GITHUB_ACTIONS": "true"}, {"RUNNER_ENVIRONMENT": "github-hosted"},
    {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "self-hosted"},
])
def test_full_deployment_refuses_persistent_systems(monkeypatch, environment):
    """Only a disposable VM with the synthetic inventory may be deployed to."""
    for name in ("GITHUB_ACTIONS", "RUNNER_ENVIRONMENT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(integration_deployment.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("command executed"))
    with pytest.raises(RuntimeError, match="disposable"):
        integration_deployment.test_full_deployment_is_idempotent_and_previews_without_changes()
    assert integration_deployment.INVENTORY == ".github/ci/inventory.py"
    workflow = yaml.safe_load((WORKFLOWS / "deployment.yml").read_text(encoding="utf-8"))
    assert [job["runs-on"] for job in workflow["jobs"].values()] == ["ubuntu-24.04"]
