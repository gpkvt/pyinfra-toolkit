"""Regression tests for independent MPD roles and listener reconciliation."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2 import Environment, StrictUndefined


ROOT = Path(__file__).resolve().parents[1]


def operations(harness, namespace, operation):
    """Return captured arguments for the requested native operation."""
    return [kwargs for module, name, kwargs in harness.calls
            if (module, name) == (namespace, operation)]


def render_template(operation):
    """Render the real template using the deployment's supplied arguments."""
    template = (ROOT / operation["src"]).read_text(encoding="utf-8")
    return Environment(undefined=StrictUndefined, keep_trailing_newline=True).from_string(template).render(**operation)


@pytest.mark.parametrize("config", [{}, {"server": {"enabled": False}, "client": {"enabled": False}}])
def test_mpd_disabled_is_noop(pyinfra_task_harness, config):
    pyinfra_task_harness.enable_strict_facts()
    pyinfra_task_harness.load("mpd.py", {"mpd": config})
    assert not pyinfra_task_harness.calls
    assert not pyinfra_task_harness.fact_requests


def test_mpd_client_only_installs_clients(pyinfra_task_harness):
    pyinfra_task_harness.enable_strict_facts()
    pyinfra_task_harness.load("mpd.py", {"mpd": {"client": {"enabled": True}}})
    packages = operations(pyinfra_task_harness, "apt", "packages")
    assert [item["packages"] for item in packages] == [["mpc", "ncmpcpp"]]
    assert packages[0]["no_recommends"]
    assert all(module == "apt" for module, _, _ in pyinfra_task_harness.calls)
    assert not pyinfra_task_harness.fact_requests


@pytest.mark.parametrize("settings, address, socket, path, device", [
    ({}, "127.0.0.1", "127.0.0.1:6600", "/var/lib/mpd/music", "default"),
    ({"bind_address": "fd00::42", "port": 6601, "music_directory": "/srv/My Music",
      "alsa_device": "hw:1,0"}, "fd00::42", "[fd00::42]:6601", "/srv/My Music", "hw:1,0"),
])
def test_mpd_server_templates_agree(pyinfra_task_harness, settings, address, socket, path, device):
    pyinfra_task_harness.enable_strict_facts()
    pyinfra_task_harness.load("mpd.py", {"mpd": {"server": {"enabled": True, **settings}}})
    harness = pyinfra_task_harness
    templates = operations(harness, "files", "template")
    listener, config, environment, service_override = templates
    assert listener["dest"] == "/etc/systemd/system/mpd.socket.d/99-pyinfra.conf"
    assert config["dest"] == "/etc/pyinfra-mpd.conf"
    assert render_template(environment).strip() == "MPDCONF=/etc/pyinfra-mpd.conf"
    assert "EnvironmentFile=/etc/default/pyinfra-mpd" in render_template(service_override)
    assert not any(item["dest"] in {"/etc/mpd.conf", "/etc/default/mpd"} for item in templates)
    assert render_template(listener).splitlines()[2:] == ["ListenStream=", f"ListenStream={socket}", "FreeBind=yes"]
    rendered = render_template(config)
    assert f'bind_to_address "{address}"' in rendered
    assert f'port "{settings.get("port", 6600)}"' in rendered
    assert f'music_directory "{path}"' in rendered
    assert f'device "{device}"' in rendered
    assert 'user "mpd"' in rendered
    assert 'zeroconf_enabled "no"' in rendered
    assert 'playlist_directory "/var/lib/mpd/playlists"' in rendered
    assert 'state_file "/var/lib/mpd/state"' in rendered
    assert [item["packages"] for item in operations(harness, "apt", "packages")] == [["mpd", "mpc"]]
    # The listener restriction must be installed before APT can start MPD.
    assert harness.calls.index(("files", "template", listener)) < next(
        index for index, (module, _, _) in enumerate(harness.calls) if module == "apt"
    )
    services = operations(harness, "systemd", "service")
    assert {item["service"] for item in services if item.get("enabled") and item.get("running")} == {
        "mpd.socket", "mpd.service",
    }
    assert not harness.fact_requests


@pytest.mark.parametrize("changed, drift, expected", [
    (set(), "", (False, False, False, False)),
    ({"/etc/pyinfra-mpd.conf"}, "", (False, False, False, True)),
    ({"/etc/default/pyinfra-mpd"}, "", (False, False, False, True)),
    ({"/etc/systemd/system/mpd.service.d/99-pyinfra.conf"}, "", (True, False, False, True)),
    ({"/etc/systemd/system/mpd.socket.d/99-pyinfra.conf"}, None, (True, True, True, False)),
    ({"/etc/systemd/system/mpd.socket.d/99-pyinfra.conf", "/etc/pyinfra-mpd.conf"},
     None, (True, True, True, False)),
    (set(), "yes", (False, False, True, False)),
])
def test_mpd_restart_only_for_changes_or_listener_drift(pyinfra_task_harness, changed, drift, expected):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    task = harness.load("mpd.py", {"mpd": {"server": {"enabled": True}, "client": {"enabled": True}}})
    if drift is not None:
        harness.explicit_facts["Command", task.SOCKET_DRIFT] = drift
    for module, name, kwargs, result in harness.operation_results:
        if (module, name) == ("files", "template"):
            result.changed = kwargs["dest"] in changed
    reload_units, stop_socket, stop_service, restart_service = expected
    reload_operation = next(item for item in operations(harness, "server", "shell")
                            if item["commands"] == ["systemctl daemon-reload"])
    services = operations(harness, "systemd", "service")
    socket_stop = next(item for item in services if item["service"] == "mpd.socket" and not item["running"])
    service_stop = next(item for item in services if item["service"] == "mpd.service"
                        and item.get("running") is False)
    restart = next(item for item in services if item.get("restarted"))
    assert reload_operation["_if"]() is reload_units
    assert socket_stop["_if"]() is stop_socket
    assert service_stop["_if"]() is stop_service
    assert restart["_if"]() is restart_service
    # Stop activation before stopping the daemon to prevent a client reconnect race.
    assert services.index(socket_stop) < services.index(service_stop)
    assert harness.fact_requests == ([] if drift is None else [("Command", task.SOCKET_DRIFT)])
    packages = [item["packages"] for item in operations(harness, "apt", "packages")]
    assert ["mpd", "mpc"] in packages and ["ncmpcpp"] in packages


@pytest.mark.parametrize("settings, key", [
    ({"music_directory": "relative"}, "music_directory"),
    ({"music_directory": '/srv/"invalid'}, "music_directory"),
    ({"music_directory": None}, "music_directory"),
    ({"music_directory": "/", "manage_acl": True}, "music_directory"),
    ({"music_directory": "/srv/../music", "manage_acl": True}, "music_directory"),
    ({"manage_acl": "yes"}, "manage_acl"),
    ({"bind_address": "0.0.0.0"}, "bind_address"),
    ({"bind_address": "::"}, "bind_address"),
    ({"bind_address": "ff02::1"}, "bind_address"),
    ({"bind_address": "fe80::1%eth0"}, "bind_address"),
    ({"bind_address": "bad\nListenStream=6600"}, "bind_address"),
    ({"bind_address": 123}, "bind_address"),
    ({"port": True}, "port"),
    ({"port": 0}, "port"),
    ({"port": 65536}, "port"),
    ({"port": "6600"}, "port"),
    ({"alsa_device": "bad\n"}, "alsa_device"),
    ({"alsa_device": "bad\\value"}, "alsa_device"),
    ({"alsa_device": ""}, "alsa_device"),
])
def test_invalid_mpd_server_configuration_prepares_no_operations(pyinfra_task_harness, settings, key):
    pyinfra_task_harness.enable_strict_facts()
    with pytest.raises(ValueError, match=rf"mpd\.server\.{key}"):
        pyinfra_task_harness.load("mpd.py", {"mpd": {"server": {"enabled": True, **settings},
                                                   "client": {"enabled": True}}})
    assert not pyinfra_task_harness.calls
    assert not pyinfra_task_harness.fact_requests


@pytest.mark.parametrize("config", [None, {"server": []}, {"client": {"enabled": "true"}}])
def test_invalid_mpd_role_prepares_no_operations(pyinfra_task_harness, config):
    with pytest.raises(ValueError, match="mpd"):
        pyinfra_task_harness.load("mpd.py", {"mpd": config})
    assert not pyinfra_task_harness.calls


@pytest.mark.parametrize("acl_status, scan_status, restart_needed, rescan_needed", [
    ("current", "current", False, False),
    ("needed", "needed", True, True),
    ("current", "needed", True, True),
])
def test_mpd_acl_and_rescan_conditions(pyinfra_task_harness, acl_status, scan_status, restart_needed, rescan_needed):
    """Read-only checks gate mutations and only a successful scan writes its marker."""
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("mpd.py", {"mpd": {"server": {
        "enabled": True, "manage_acl": True, "music_directory": "/srv/My Music",
        "bind_address": "fd00::42", "port": 6601,
    }}})
    assert not harness.fact_requests
    commands = operations(harness, "server", "shell")
    acl_op = next(item for item in commands if item["name"] == "Reconcile MPD library permissions")
    scan = next(item for item in commands if item["name"] == "Rescan MPD music library")
    restart = next(item for item in operations(harness, "systemd", "service") if item.get("restarted"))
    reads = []

    def inspect(command, **kwargs):
        assert kwargs["_sudo"] is True
        reads.append(command)
        if "library-acl.py check '/srv/My Music'" in command:
            return True, SimpleNamespace(stdout=acl_status, stderr="")
        if "runuser -u mpd" in command:
            assert "'/srv/My Music'" in command
            return True, SimpleNamespace(stdout=scan_status, stderr="")
        raise AssertionError(f"Unexpected command: {command}")

    harness.host.run_shell_command = inspect
    assert acl_op["_if"]() is (acl_status == "needed")
    for _, _, kwargs, result in harness.operation_results:
        if kwargs is acl_op:
            result.changed = acl_status == "needed"
    assert restart["_if"]() is restart_needed
    assert scan["_if"]() is rescan_needed
    assert len(reads) == 2  # one ACL walk and one scan/access decision
    assert not harness.fact_requests
    assert "rm -f -- /var/lib/pyinfra-mpd/library.scan && python3" in acl_op["commands"][0]
    assert "mpc --host fd00::42 --port 6601 rescan --wait && printf" in scan["commands"][0]
    assert harness.calls.index(("server", "shell", acl_op)) < harness.calls.index(("systemd", "service", restart))
    assert harness.calls.index(("systemd", "service", restart)) < harness.calls.index(("server", "shell", scan))


@pytest.mark.parametrize("status, success, expected", [
    ("current", True, False), ("needed", True, True), ("", False, None), ("unexpected", True, None),
])
def test_mpd_scan_without_acl_management(pyinfra_task_harness, status, success, expected):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("mpd.py", {"mpd": {"server": {"enabled": True}}})
    commands = operations(harness, "server", "shell")
    assert not any(item["name"] == "Reconcile MPD library permissions" for item in commands)
    scan = next(item for item in commands if item["name"] == "Rescan MPD music library")

    def inspect(command, **kwargs):
        assert "runuser -u mpd" in command
        assert kwargs["_sudo"]
        return success, SimpleNamespace(stdout=status, stderr="permission denied")

    harness.host.run_shell_command = inspect
    if expected is None:
        with pytest.raises(ValueError, match="Cannot access MPD music directory"):
            scan["_if"]()
    else:
        assert scan["_if"]() is expected


@pytest.mark.parametrize("exit_code", [0, 1])
def test_mpd_scan_marker_written_only_after_success(pyinfra_task_harness, monkeypatch, tmp_path, exit_code):
    """Run the actual generated rescan command against a fake client and marker."""
    harness = pyinfra_task_harness
    task = harness.load("mpd.py", {"mpd": {}})
    marker = tmp_path / "library.scan"
    marker.write_text("old", encoding="utf-8")
    monkeypatch.setattr(task, "SCAN_MARKER", str(marker))
    client = tmp_path / "mpc"
    client.write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
    client.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + ":/usr/bin:/bin")
    settings = task.server_settings({"music_directory": "/srv/music"})
    _, schedule = task.prepare_library(settings)
    schedule()
    scan = next(item for item in operations(harness, "server", "shell")
                if item["name"] == "Rescan MPD music library")
    result = subprocess.run(["sh", "-c", scan["commands"][0]], check=False)
    assert result.returncode == exit_code
    if exit_code:
        assert not marker.exists()
    else:
        assert marker.read_text(encoding="utf-8").strip() == task.hashlib.sha256(b"/srv/music").hexdigest()
