"""Deploy the synthetic CI inventory to a disposable GitHub-hosted VM only."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys

from conftest import ROOT
from test_real_deployment import assert_no_changes

INVENTORY = ".github/ci/inventory.py"


def require_disposable_vm():
    """Refuse to change a developer machine or a self-hosted runner."""
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("RUNNER_ENVIRONMENT")) != ("true", "github-hosted"):
        raise RuntimeError("This test changes the whole system and runs only on disposable GitHub-hosted VMs")


def run(*command, timeout=60):
    """Run a command and return its output, or fail with it."""
    result = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=timeout,
        env={**os.environ, "NO_COLOR": "1"},
    )
    assert result.returncode == 0, f"{command[0]} failed:\n{result.stdout}\n{result.stderr}"
    return result.stdout + result.stderr


def deploy(label, *options):
    """Run the complete deploy.py with the synthetic inventory."""
    output = run(
        str(Path(sys.executable).parent / "pyinfra"), INVENTORY, "deploy.py",
        "--group-data", ".github/ci/group_data", "--limit", "@local", *options, timeout=1500,
    )
    print(f"::group::{label}\n{output}\n::endgroup::")
    return output


def managed_state():
    """List files, modes and times below the managed paths, and all containers."""
    home = Path.home()
    # The runner image keeps many large SDKs in the rest of /usr/local.
    paths = ["/etc", "/usr/local/bin", "/usr/local/sbin", "/var/spool/cron", "/var/lib/pyinfra-toolkit",
             *(str(home / name) for name in (".ssh", ".docker", ".config", ".tmux", ".tmux.conf", ".local"))]
    # The Docker client keeps its own state in buildx, which also updates the time of its parent.
    docker = home / ".docker"
    script = (
        'docker=$1; shift; for path; do [ ! -e "$path" ] || find "$path" ! -path "$docker" '
        '! -path "$docker/buildx" ! -path "$docker/buildx/*" -printf "%p %m %u %g %s %T@\\n"; done'
    )
    listing = run("sudo", "sh", "-c", script, "sh", str(docker), *paths)
    return set(listing.splitlines()) | set(run("docker", "ps", "--all", "--no-trunc", "--quiet").splitlines())


def assert_unchanged(before, action):
    """Report only the differing files and containers."""
    difference = sorted(before ^ managed_state())
    assert not difference, f"{action} changed the system:\n" + "\n".join(difference)


def smoke_container():
    """Return the identity and start time of the running smoke container."""
    compose = Path.home() / ".docker/ci-smoke/docker-compose.yml"
    container = run("docker", "compose", "-f", str(compose), "ps", "--quiet", "smoke").strip()
    state = json.loads(run("docker", "inspect", container))[0]
    assert state["State"]["Running"]
    return state["Id"], state["State"]["StartedAt"]


def assert_ssh_listens(port):
    """Require systemd to own the port and a real sshd to answer on it."""
    assert "pid=1," in run("sudo", "ss", "-Hltnp", f"sport = :{port}")
    with socket.create_connection(("127.0.0.1", port), timeout=30) as connection:
        assert connection.recv(64).startswith(b"SSH-2.0-")


def test_full_deployment_is_idempotent_and_previews_without_changes():
    require_disposable_vm()
    before = managed_state()
    deploy("Dry run", "--dry")
    assert_unchanged(before, "The dry run")

    deploy("First deployment", "--yes")
    assert "pyinfra-name=pyinfra-ci-test" in run("crontab", "-l")
    assert run("sysctl", "-n", "vm.swappiness").strip() == "60"
    assert_ssh_listens(2222)
    assert not run("sudo", "ss", "-Hltn", "sport = :22").strip()
    container = smoke_container()

    deployed = managed_state()
    assert_no_changes(deploy("Second deployment", "--yes"))
    assert_unchanged(deployed, "The second deployment")
    assert smoke_container() == container
