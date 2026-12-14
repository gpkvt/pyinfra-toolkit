"""Regression tests for independent MPD roles and listener reconciliation."""

from pathlib import Path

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
    assert [item["packages"] for item in operations(harness, "apt", "packages")] == [["mpd"]]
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
    assert ["mpd"] in packages and ["mpc", "ncmpcpp"] in packages


@pytest.mark.parametrize("settings, key", [
    ({"music_directory": "relative"}, "music_directory"),
    ({"music_directory": '/srv/"invalid'}, "music_directory"),
    ({"music_directory": None}, "music_directory"),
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
