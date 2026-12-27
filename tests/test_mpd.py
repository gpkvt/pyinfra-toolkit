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


def _assert_mpd_server_templates(harness, case):
    """Check all generated MPD socket, environment, service and config templates."""
    settings, address, socket, path, device = case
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
    assert harness.calls.index(("files", "template", listener)) < next(
        index for index, (module, _, _) in enumerate(harness.calls) if module == "apt"
    )
    services = operations(harness, "systemd", "service")
    assert {item["service"] for item in services if item.get("enabled") and item.get("running")} == {
        "mpd.socket", "mpd.service",
    }
    assert not harness.fact_requests


@pytest.mark.parametrize("case", [
    ({}, "127.0.0.1", "127.0.0.1:6600", "/var/lib/mpd/music", "default"),
    ({"bind_address": "fd00::42", "port": 6601, "music_directory": "/srv/My Music",
      "alsa_device": "hw:1,0"}, "fd00::42", "[fd00::42]:6601", "/srv/My Music", "hw:1,0"),
])
def test_mpd_server_templates_agree(pyinfra_task_harness, case):
    """Exercise exact MPD socket/config/service templates for default and custom settings."""
    pyinfra_task_harness.enable_strict_facts()
    pyinfra_task_harness.load("mpd.py", {"mpd": {"server": {"enabled": True, **case[0]}}})
    _assert_mpd_server_templates(pyinfra_task_harness, case)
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
    state = SimpleNamespace(harness=pyinfra_task_harness)
    state.harness.enable_strict_facts()
    state.task = state.harness.load(
        "mpd.py", {"mpd": {"server": {"enabled": True}, "client": {"enabled": True}}})
    if drift is not None:
        state.harness.explicit_facts["Command", state.task.SOCKET_DRIFT] = drift
    for operation in state.harness.operation_results:
        if operation[0:2] == ("files", "template"):
            operation[3].changed = operation[2]["dest"] in changed
    state.reload_units, state.stop_socket, state.stop_service, state.restart_service = expected
    state.reload_operation = next(item for item in operations(state.harness, "server", "shell")
                                  if item["commands"] == ["systemctl daemon-reload"])
    state.services = operations(state.harness, "systemd", "service")
    state.socket_stop = next(item for item in state.services
                             if item["service"] == "mpd.socket" and not item["running"])
    state.service_stop = next(item for item in state.services
                              if item["service"] == "mpd.service" and item.get("running") is False)
    state.restart = next(item for item in state.services if item.get("restarted"))
    assert state.reload_operation["_if"]() is state.reload_units
    assert state.socket_stop["_if"]() is state.stop_socket
    assert state.service_stop["_if"]() is state.stop_service
    assert state.restart["_if"]() is state.restart_service
    # Stop activation before stopping the daemon to prevent a client reconnect race.
    assert state.services.index(state.socket_stop) < state.services.index(state.service_stop)
    assert state.harness.fact_requests == (
        [] if drift is None else [("Command", state.task.SOCKET_DRIFT)])
    packages = [item["packages"] for item in operations(state.harness, "apt", "packages")]
    assert ["mpd", "mpc"] in packages and ["ncmpcpp"] in packages


@pytest.mark.parametrize("settings, key", [
    ({"music_directory": "relative"}, "music_directory"),
    ({"music_directory": '/srv/"invalid'}, "music_directory"),
    ({"music_directory": None}, "music_directory"),
    ({"music_directory": "/", "manage_acl": True}, "music_directory"),
    ({"music_directory": "/srv/../music", "manage_acl": True}, "music_directory"),
    ({"manage_acl": "yes"}, "manage_acl"),
    ({"mode": "unknown"}, "mode"),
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


def desktop_harness(harness, *, preflight_error=None):
    """Provide explicit read-only responses for desktop-session discovery."""
    harness.enable_strict_facts()
    harness.explicit_facts["Command", "id -u tester"] = "1000"
    harness.explicit_facts["Command", "id -g tester"] = "1001"
    reads = []

    def inspect(command, **kwargs):
        assert kwargs["_sudo"] is True
        reads.append(command)
        if preflight_error and preflight_error in command:
            return False, SimpleNamespace(stdout="", stderr="synthetic refusal")
        if ("test \"$HOME\" = \"$1\"" in command or "An independent user MPD" in command
                or "Refusing to stop unmanaged system MPD" in command or "for path do" in command):
            return True, SimpleNamespace(stdout="", stderr="")
        raise AssertionError(f"Unexpected command: {command}")

    harness.host.run_shell_command = inspect
    config = {"username": "tester", "homedir": "/home/tester", "mpd": {
        "server": {"enabled": True, "mode": "user", "manage_acl": True},
        "client": {"enabled": True},
    }}
    return config, reads


def test_desktop_mpd_uses_user_pipewire_and_preserves_system_state(pyinfra_task_harness):
    harness = pyinfra_task_harness
    config, reads = desktop_harness(harness)
    task = harness.load("mpd.py", config)
    assert len(reads) == 4
    templates = operations(harness, "files", "template")
    config_op = next(item for item in templates if item["src"].endswith("user-mpd.conf.j2"))
    unit = next(item for item in templates if item["src"].endswith("user.service.j2"))
    rendered = render_template(config_op)
    assert 'type "pipewire"' in rendered
    assert 'music_directory "/home/tester/Music"' in rendered
    assert 'db_file "/home/tester/.local/state/pyinfra-mpd/tag_cache"' in rendered
    assert 'bind_to_address "127.0.0.1"' in rendered
    assert 'user "mpd"' not in rendered and 'type "alsa"' not in rendered
    assert 'ExecStart=/usr/bin/mpd --systemd "%h/.config/pyinfra-mpd/mpd.conf"' in render_template(unit)
    assert config_op["_sudo_user"] == unit["_sudo_user"] == "tester"
    guards = [item for item in templates if item["src"].endswith("desktop-guard.conf.j2")]
    assert len(guards) == 2
    assert all(f"ConditionPathExists=!{task.USER_MODE_MARKER}" in render_template(item) for item in guards)
    package = operations(harness, "apt", "packages")[0]
    assert all(harness.calls.index(("files", "template", item)) <
               harness.calls.index(("apt", "packages", package)) for item in guards)
    services = operations(harness, "systemd", "service")
    assert [item["service"] for item in services] == ["mpd.socket", "mpd.service"]
    assert all(not item["running"] and not item["enabled"] for item in services)
    shells = operations(harness, "server", "shell")
    user_shells = [item for item in shells if "systemctl --user" in item["commands"][0]]
    assert all("setpriv --reuid=1000 --regid=1001 --init-groups --reset-env --no-new-privs env XDG_RUNTIME_DIR=/run/user/1000" in item["commands"][0]
               for item in user_shells)
    scan = next(item for item in shells if item["name"] == "Rescan desktop MPD music library")
    assert "setpriv --reuid=1000 --regid=1001" in scan["commands"][0]
    assert "rescan --wait" in scan["commands"][0]
    assert not any("library-acl.py" in str(item) for item in harness.calls)
    assert not any(item.get("dest") == "/etc/pyinfra-mpd.conf" for item in templates)


@pytest.mark.parametrize("error", ["test \"$HOME\" = \"$1\"", "An independent user MPD",
                                   "Refusing to stop unmanaged system MPD", "for path do"])
def test_desktop_mpd_refuses_unavailable_or_unmanaged_session(pyinfra_task_harness, error):
    harness = pyinfra_task_harness
    config, _ = desktop_harness(harness, preflight_error=error)
    with pytest.raises(ValueError, match="synthetic refusal"):
        harness.load("mpd.py", config)
    assert not harness.calls


@pytest.mark.parametrize("changed, active, enabled, pending", [
    (False, "active", "enabled", "current"),
    (True, "active", "enabled", "needed"),
    (False, "inactive", "disabled", "needed"),
])
def test_desktop_mpd_runtime_conditions(pyinfra_task_harness, changed, active, enabled, pending):
    harness = pyinfra_task_harness
    config, _ = desktop_harness(harness)
    harness.load("mpd.py", config)
    for _, _, kwargs, result in harness.operation_results:
        result.changed = changed and kwargs.get("src") == "templates/mpd/user-mpd.conf.j2"

    def inspect(command, **kwargs):
        assert kwargs["_sudo"]
        if "NeedDaemonReload" in command:
            value = "no"
        elif "FragmentPath" in command:
            value = "/home/tester/.config/systemd/user/pyinfra-mpd.service"
        elif "service.config.sha256" in command:
            value = "needed" if changed else "current"
        elif "UnitFileState" in command:
            value = enabled
        elif "ActiveState" in command:
            value = active
        elif "tag_cache" in command and "library.scan" in command:
            value = pending
        else:
            raise AssertionError(f"Unexpected command: {command}")
        return True, SimpleNamespace(stdout=value, stderr="")

    harness.host.run_shell_command = inspect
    shells = {item["name"]: item for item in operations(harness, "server", "shell")}
    assert not shells["Reload MPD system activation guards"]["_if"]()
    assert not shells["Reload desktop MPD user unit"]["_if"]()
    assert shells["Enable desktop MPD"]["_if"]() == (enabled != "enabled")
    assert shells["Restart desktop MPD after changes"]["_if"]() is changed
    assert shells["Start desktop MPD"]["_if"]() == (active != "active")
    assert shells["Rescan desktop MPD music library"]["_if"]() == (pending == "needed")


def test_system_mode_refuses_unfinished_desktop_rollback(pyinfra_task_harness):
    harness = pyinfra_task_harness

    def inspect(command, **kwargs):
        assert "/etc/pyinfra-mpd-user-mode" in command
        assert kwargs["_sudo"]
        return False, SimpleNamespace(stdout="", stderr="marker exists")

    harness.host.run_shell_command = inspect
    with pytest.raises(ValueError, match="Desktop MPD is configured"):
        harness.load("mpd.py", {"mpd": {"server": {"enabled": True}}})
    assert not harness.calls


@pytest.mark.parametrize("exit_code", [0, 1])
def test_desktop_activation_records_only_success(pyinfra_task_harness, monkeypatch, tmp_path, exit_code):
    """Exercise the actual generated user-side shell with an isolated fake systemctl."""
    harness = pyinfra_task_harness
    task = harness.load("mpd.py", {"mpd": {}})
    # Use the caller identity in the isolated test instead of real privilege changes.
    monkeypatch.setattr(task, "user_command", lambda _uid, _gid, *args: task.shlex.join(args))
    config = tmp_path / "mpd.conf"
    unit = tmp_path / "pyinfra-mpd.service"
    config.write_text("config", encoding="utf-8")
    unit.write_text("unit", encoding="utf-8")
    marker = tmp_path / "service.config.sha256"
    marker.write_text("old", encoding="utf-8")
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
    systemctl.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + ":/usr/bin:/bin")
    task.schedule_user_restart("1000", "1000", str(tmp_path), str(config), str(unit))
    shell = operations(harness, "server", "shell")[0]
    result = subprocess.run(["sh", "-c", shell["commands"][0]], check=False)
    assert result.returncode == exit_code
    if exit_code:
        assert marker.read_text(encoding="utf-8") == "old"
    else:
        expected = subprocess.check_output(["sha256sum", "--", str(config), str(unit)], text=True)
        assert marker.read_text(encoding="utf-8") == expected


@pytest.mark.parametrize("version_output, expected", [
    ("Output plugins:\n  alsa pulse pipewire\nEncoder plugins:\n  lame\n", 0),
    ("Decoder plugins:\n  pipewire\nOutput plugins:\n  alsa pulse\n", 1),
])
def test_desktop_mpd_plugin_check_rejects_missing_output(pyinfra_task_harness, version_output, expected):
    task = pyinfra_task_harness.load("mpd.py", {"mpd": {}})
    pipeline = task.PIPEWIRE_PLUGIN_CHECK.split("|", 1)[1]
    result = subprocess.run(["sh", "-c", pipeline], input=version_output, text=True, check=False)
    assert result.returncode == expected
