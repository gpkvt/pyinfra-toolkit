"""Run the ssh.socket script against simulated systemd, sshd and ss commands."""

import os
from pathlib import Path
import signal
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from helpers.ssh_socket import SCRIPT, socket_needs_update

GENERATOR = "/usr/lib/systemd/system-generators/sshd-socket-generator"
# Every fake reads its state from files; restarting applies what was generated.
FAKES = {
    "sshd": 'cat "$STATE/sshd"',
    "ss": 'for last; do :; done; cat "$STATE/listen-${last##*:}" 2>/dev/null || true',
    "systemctl": r"""
echo "$*" >> "$STATE/calls"
case "$1" in
    is-active) [ -e "$STATE/active" ] ;;
    show) case "$*" in
        *ControlGroup*) echo /ssh.service ;;
        *MainPID*) echo 812 ;;
        *) cat "$STATE/unit" ;;
        esac ;;
    daemon-reload) [ -e "$STATE/override" ] || echo "Listen=[::]:2222 (Stream)" > "$STATE/unit" ;;
    restart) [ -e "$STATE/override" ] || { rm -f "$STATE/listen-22"
        echo 'LISTEN 0 4096 [::]:2222 [::]:* users:(("systemd",pid=1,fd=9))' > "$STATE/listen-2222"; } ;;
esac
""",
}
SYSTEMD = 'LISTEN 0 4096 [::]:{} [::]:* users:(("sshd",pid=812,fd=3),("systemd",pid=1,fd=9))\n'


@pytest.fixture(name="system")
def fixture_system(tmp_path):
    """Simulate Ubuntu 24.04 with port 2222 configured but 22 still open."""
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name, body in FAKES.items():
        (binaries / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (binaries / name).chmod(0o755)
    generator = tmp_path / "generator"
    generator.write_text("#!/bin/sh\n", encoding="utf-8")
    generator.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    (state / "active").touch()
    (state / "sshd").write_text("port 2222\nlistenaddress [::]:2222\nlistenaddress 0.0.0.0:2222\n", encoding="utf-8")
    (state / "unit").write_text("Listen=0.0.0.0:22 (Stream)\nListen=[::]:22 (Stream)\n", encoding="utf-8")
    (state / "listen-22").write_text(SYSTEMD.format(22), encoding="utf-8")

    def run(action):
        assert GENERATOR in SCRIPT
        return subprocess.run(
            ["/bin/sh", "-c", SCRIPT.replace(GENERATOR, str(generator)).replace("/sys/fs/cgroup", str(state)),
             "sh", action],
            env={**os.environ, "PATH": f"{binaries}:{os.environ['PATH']}", "STATE": str(state)},
            capture_output=True, text=True, check=False, timeout=10,
        )

    return SimpleNamespace(run=run, state=state, generator=generator)


def wait_for_exec(pid):
    """Wait until the helper shell has become the simulated process."""
    for _ in range(100):
        if b"exec" not in Path(f"/proc/{pid}/cmdline").read_bytes():
            return
        time.sleep(0.05)
    raise AssertionError("The simulated process did not start")


def mutations(system):
    """Return the calls that change systemd."""
    calls = system.state / "calls"
    lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return [line for line in lines if line.startswith(("daemon-reload", "restart"))]


def test_changed_port_is_applied_once(system):
    assert system.run("status").stdout == "needed\n"
    assert mutations(system) == []
    assert system.run("apply").returncode == 0
    assert mutations(system) == ["daemon-reload", "restart ssh.socket ssh.service"]
    assert system.run("status").stdout == "current\n"
    assert system.run("apply").returncode == 0
    assert len(mutations(system)) == 2


def test_reloaded_but_not_restarted_socket_still_needs_the_restart(system):
    (system.state / "unit").write_text("Listen=[::]:2222 (Stream)\n", encoding="utf-8")
    assert system.run("status").stdout == "needed\n"


@pytest.mark.parametrize("missing", ["socket", "generator"])
def test_systems_without_a_generated_socket_are_left_alone(system, missing):
    ((system.state / "active") if missing == "socket" else system.generator).unlink()
    assert system.run("status").stdout == "current\n"
    assert system.run("apply").returncode == 0
    assert mutations(system) == []


def test_port_of_another_program_is_refused_before_any_change(system):
    (system.state / "listen-2222").write_text(
        'LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:(("dropbear",pid=901,fd=4))\n', encoding="utf-8")
    assert system.run("status").stdout == "needed\n"
    result = system.run("apply")
    assert result.returncode == 1 and "used by another program" in result.stderr
    assert "dropbear" in result.stderr
    assert mutations(system) == []


def test_port_opened_by_the_ssh_service_itself_returns_to_the_socket(system):
    """systemd may drop the old socket on a reload; sshd then opens the port on its own."""
    (system.state / "unit").write_text("Listen=[::]:2222 (Stream)\n", encoding="utf-8")
    (system.state / "listen-2222").write_text(
        'LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:(("sshd",pid=812,fd=3))\n', encoding="utf-8")
    assert system.run("status").stdout == "needed\n"
    assert system.run("apply").returncode == 0
    assert system.run("status").stdout == "current\n"


def test_old_listener_is_stopped_but_sessions_survive(system):
    """An sshd left behind by an earlier start keeps port 22 open; sessions share its control group."""
    assert system.run("apply").returncode == 0
    processes = [
        subprocess.Popen(["bash", "-c", f'exec -a "{title}" sleep 60'])  # pylint: disable=consider-using-with
        for title in ("sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups", "sshd: tester@pts/0", "sleep")
    ]
    listener, *others = processes
    try:
        for process in processes:
            wait_for_exec(process.pid)
        (system.state / "ssh.service").mkdir()
        members = "".join(f"{process.pid}\n" for process in processes)
        (system.state / "ssh.service/cgroup.procs").write_text(f"812\n{members}", encoding="utf-8")
        assert system.run("status").stdout == "needed\n"
        assert listener.poll() is None
        # The test process must collect its child before the process disappears.
        reaper = threading.Thread(target=listener.wait, kwargs={"timeout": 10})
        reaper.start()
        result = system.run("apply")
        reaper.join()
        assert result.returncode == 0, result.stderr
        assert listener.returncode == -signal.SIGTERM
        assert all(process.poll() is None for process in others)
        assert system.run("status").stdout == "current\n"
    finally:
        for process in processes:
            process.kill()
            process.wait()


def test_local_override_of_the_socket_fails_instead_of_claiming_success(system):
    (system.state / "override").touch()
    result = system.run("apply")
    assert result.returncode == 1 and "ssh.socket.d" in result.stderr


def test_invalid_sshd_configuration_fails_without_changes(system):
    (system.state / "sshd").unlink()
    assert system.run("status").returncode != 0
    assert system.run("apply").returncode != 0
    assert mutations(system) == []


@pytest.mark.parametrize(("success", "stdout", "needed"), [
    (True, "current\n", False), (True, "needed\n", True), (False, "", True),
])
def test_task_applies_the_port_only_when_needed(pyinfra_task_harness, success, stdout, needed):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = lambda *_args, **_kwargs: (success, SimpleNamespace(stdout=stdout))
    harness.load("server/ssh.py")
    operation = next(call[2] for call in harness.calls if call[1] == "shell")
    assert operation["_if"]() is needed
    assert operation["_sudo"] is True
    assert socket_needs_update(harness.host) is needed


def test_script_is_valid_shell():
    assert subprocess.run(["/bin/sh", "-n", "-c", SCRIPT], check=False).returncode == 0
