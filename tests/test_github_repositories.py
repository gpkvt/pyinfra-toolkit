"""Exercise GitHub checkout provisioning with disposable local repositories."""

import json
import os
from pathlib import Path
import pwd
import shlex
import subprocess
from types import SimpleNamespace

import pytest

from helpers import config_drift, github_repositories as gr


ROOT = Path(__file__).resolve().parents[1]
REPO = "example/project"
CONFIG = {REPO: {}}


def git(path, *args):
    """Run ordinary local Git commands with isolated configuration."""
    return subprocess.run([gr.GIT, "-C", str(path), *args], check=True, capture_output=True, text=True)


@pytest.fixture(name="isolated_git")
def fixture_isolated_git(monkeypatch, tmp_path):
    """Create a local origin without GitHub access or the user's Git settings."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "--initial-branch=main")
    git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "--allow-empty", "-m", "Initial")
    git(source, "branch", "topic")
    home = tmp_path / "home"
    home.mkdir()
    return source, home


def test_clone_only_and_audit_preserve_local_work(isolated_git, monkeypatch):
    source, home = isolated_git
    selected = {REPO: {"branch": "topic", "ssh": True}}
    entry = gr.entries(selected)[REPO]
    real_run = subprocess.run
    clones = []

    def local_clone(command, *, check, **kwargs):
        if command[:2] == [gr.GIT, "clone"]:
            assert command == [gr.GIT, "clone", "--no-recurse-submodules", "--branch", "topic",
                               "--", "git@github.com:example/project.git", str(home / "git/project")]
            assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
            clones.append(command)
            # Replace only the network endpoint with a disposable local repository.
            result = real_run([*command[:-2], str(source), command[-1]], check=check, **kwargs)
            git(Path(command[-1]), "remote", "set-url", "origin", entry["url"])
            return result
        return real_run(command, check=check, **kwargs)

    monkeypatch.setattr(gr.subprocess, "run", local_clone)
    path = home / "git/project"
    assert gr.checkout_state(home, REPO, entry) == "missing"
    assert not (home / "git").exists()
    assert gr.clone_checkout(home, REPO, entry) is True
    assert git(path, "branch", "--show-current").stdout.strip() == "topic"
    (path / "local-work").write_text("keep", encoding="utf-8")
    git(path, "add", "local-work")
    git(path, "switch", "-c", "my-local-branch")
    before = git(path, "status", "--porcelain").stdout, git(path, "rev-parse", "HEAD").stdout
    assert gr.clone_checkout(home, REPO, entry) is False
    assert len(clones) == 1
    assert git(path, "branch", "--show-current").stdout.strip() == "my-local-branch"
    assert (git(path, "status", "--porcelain").stdout, git(path, "rev-parse", "HEAD").stdout) == before
    assert (path / "local-work").read_text(encoding="utf-8") == "keep"
    assert gr.checkouts_current(CONFIG, home) is True
    inventory = home / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\ngithub_repositories = {CONFIG!r}\n", encoding="utf-8")

    def status():
        rows = config_drift.audit([inventory], root=home, home=home, username="tester")
        return next(row["status"] for row in rows if row["setting"] == "github_repositories")

    assert status() == "current"
    other_rows = config_drift.audit([inventory], root=home, home=home, username="other", reasons=True)
    assert next(row for row in other_rows if row["setting"] == "github_repositories") == {
        "setting": "github_repositories", "status": "unknown", "reason": "account-mismatch-or-unresolved",
    }
    git(path, "remote", "set-url", "origin", "https://github.com/other/project.git")
    assert status() == "drift"
    with pytest.raises(ValueError, match="conflicts"):
        gr.clone_checkout(home, REPO, entry)
    assert (path / "local-work").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("config", [
    [], {"https://github.com/example/project": {}}, {"example/..": {}},
    {REPO: {"path": "/tmp/outside"}}, {REPO: {"path": "../outside"}},
    {REPO: {"path": "git/.git/project"}}, {REPO: {"branch": "--upload-pack=bad"}},
    {REPO: {"branch": "a/../b"}}, {REPO: {"branch": "a.lock/b"}},
    {REPO: {"ssh": "yes"}}, {REPO: {"token": "synthetic-credential"}},
    {REPO: {}, "other/project": {}},
    {REPO: {"path": "git"}, "other/project": {}},
])
def test_invalid_checkout_configuration(config):
    with pytest.raises(ValueError):
        gr.entries(config)


def test_existing_nonrepository_and_symlinks_are_preserved(tmp_path):
    entry = gr.entries(CONFIG)[REPO]
    path = tmp_path / "git/project"
    path.mkdir(parents=True)
    data = path / "existing"
    data.write_text("keep", encoding="utf-8")
    assert gr.checkout_state(tmp_path, REPO, entry) == "conflict"
    with pytest.raises(ValueError, match="conflicts"):
        gr.clone_checkout(tmp_path, REPO, entry)
    assert data.read_text(encoding="utf-8") == "keep"
    destination = tmp_path / "linked"
    destination.symlink_to(tmp_path / "absent")
    other = gr.entries({REPO: {"path": "linked/project"}})[REPO]
    assert gr.checkout_state(tmp_path, REPO, other) == "conflict"
    with pytest.raises(ValueError):
        gr.clone_checkout(tmp_path, REPO, other)
    assert destination.is_symlink() and not (tmp_path / "absent").exists()


@pytest.mark.parametrize("partial", [False, True])
def test_failed_clone_preserves_existing_partial_data(tmp_path, monkeypatch, partial):
    entry = gr.entries(CONFIG)[REPO]
    path = tmp_path / "git/project"

    def failure(command, **_kwargs):
        assert command[:2] == [gr.GIT, "clone"]
        if partial:
            (path / "partial").write_text("keep", encoding="utf-8")
        raise subprocess.CalledProcessError(1, command, stderr="synthetic-private-output")

    monkeypatch.setattr(gr.subprocess, "run", failure)
    with pytest.raises(ValueError, match="GitHub clone failed") as error:
        gr.clone_checkout(tmp_path, REPO, entry)
    assert "synthetic-private-output" not in str(error.value)
    assert path.exists() is partial
    if partial:
        assert (path / "partial").read_text(encoding="utf-8") == "keep"


def test_origin_identity():
    for url in ("https://github.com/example/project.git", "git@github.com:example/project",
                "ssh://git@github.com/EXAMPLE/Project.git"):
        assert gr.origin_matches(url, REPO)
    for url in ("https://synthetic-token@github.com/example/project.git",
                "https://github.com/other/project.git", "https://github.com.example/example/project.git"):
        assert not gr.origin_matches(url, REPO)


@pytest.mark.parametrize("state", ["missing", "current", "conflict", "invalid", "unavailable"])
def test_deployment_only_schedules_missing_checkouts(pyinfra_task_harness, state):
    harness = pyinfra_task_harness
    source = (ROOT / "helpers/github_repositories.py").read_text(encoding="utf-8")
    config = {REPO: {}, "example/existing": {}}
    command = gr.target_command(source, "status", "/home/tester", "tester", config)
    harness.explicit_facts["Command", command] = json.dumps({REPO: state, "example/existing": "current"})
    harness.enable_strict_facts()
    data = {"github_repositories": config, "homedir": "/home/tester", "username": "tester"}
    if state in {"conflict", "invalid"}:
        with pytest.raises(ValueError):
            harness.load("github_repositories.py", data)
        assert not harness.calls
    else:
        harness.load("github_repositories.py", data)
        if state in {"missing", "unavailable"}:
            assert len(harness.calls) == 2
            apt, clone = harness.calls
            assert apt[:2] == ("apt", "packages") and apt[2]["packages"] == ["git"]
            assert clone[:2] == ("server", "shell") and clone[2]["_sudo"] is False
            args = shlex.split(clone[2]["commands"][0])
            assert args[4:7] == ["apply", "/home/tester", "tester"]
            assert json.loads(args[7]) == CONFIG
        else:
            assert not harness.calls
    assert harness.fact_requests == [("Command", command)]


def test_empty_configuration_does_not_inspect_or_install(pyinfra_task_harness):
    pyinfra_task_harness.enable_strict_facts()
    pyinfra_task_harness.load("github_repositories.py", {"github_repositories": {}})
    assert not pyinfra_task_harness.calls and not pyinfra_task_harness.fact_requests


def test_status_protocol_is_read_only(tmp_path, capsys):
    username = pwd.getpwuid(os.geteuid()).pw_name
    assert gr.main(["status", str(tmp_path), username, json.dumps(CONFIG)]) == 0
    assert json.loads(capsys.readouterr().out) == {REPO: "missing"}
    assert not list(tmp_path.iterdir())
    assert gr.main(["status", str(tmp_path), username + "-wrong", json.dumps(CONFIG)]) == 1
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("state,expected", [("missing", True), ("current", False), ("conflict", None), ("unavailable", None)])
def test_execution_guard_rechecks_live_checkout(pyinfra_task_harness, monkeypatch, state, expected):
    harness = pyinfra_task_harness
    source = (ROOT / "helpers/github_repositories.py").read_text(encoding="utf-8")
    command = gr.target_command(source, "status", "/home/tester", "tester", CONFIG)
    harness.explicit_facts["Command", command] = json.dumps({REPO: "missing"})
    harness.enable_strict_facts()
    harness.load("github_repositories.py", {"github_repositories": CONFIG, "homedir": "/home/tester", "username": "tester"})
    clone = harness.calls[-1][2]

    def read(actual, **kwargs):
        assert actual == command
        assert kwargs == {"_sudo": False, "print_input": False, "print_output": False}
        return True, SimpleNamespace(stdout=json.dumps({REPO: state}))

    monkeypatch.setattr(harness.host, "run_shell_command", read)
    if expected is None:
        with pytest.raises(ValueError, match="conflicts|unavailable"):
            clone["_if"]()
    else:
        assert clone["_if"]() is expected


def test_restored_checkout_without_git_is_unverified_not_missing(isolated_git, monkeypatch):
    source, home = isolated_git
    path = home / "git/project"
    path.parent.mkdir()
    git(source, "clone", "--", str(source), str(path))
    git(path, "remote", "set-url", "origin", "https://github.com/example/project.git")
    before = (path / ".git/config").read_bytes()
    entry = gr.entries(CONFIG)[REPO]
    monkeypatch.setattr(gr, "GIT", str(home / "unavailable-git"))
    assert gr.checkout_state(home, REPO, entry) == "unavailable"
    assert gr.checkouts_current(CONFIG, home) is None
    with pytest.raises(ValueError, match="unavailable"):
        gr.clone_checkout(home, REPO, entry)
    assert (path / ".git/config").read_bytes() == before
