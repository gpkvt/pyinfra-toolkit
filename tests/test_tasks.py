# pylint: disable=R0912, R0914, W0613, E1101, R0915, W0621, R0911
# pylint: disable=too-many-lines
"""Smoke and focused regression tests for top-level deployment tasks.

These tests deliberately mock pyinfra's host and operation APIs. They verify
that task modules can be evaluated and that selected helpers/facts preserve
important behavior without contacting or modifying a real machine.
"""

import json
import os
import runpy
import shlex
import subprocess
import sys
import types
import urllib.request
from io import StringIO
from threading import Barrier

import pytest

from conftest import ROOT, load_module
from helpers.homepage_config import homepage_api_exclusions


class OperationResult:
    """Small stand-in for pyinfra operation results."""
    changed = False
    def did_change(self):
        return False


ROOT_TASKS = sorted(
    path.name for path in (ROOT / "tasks").glob("*.py")
    if path.name != "__init__.py"
)


@pytest.mark.parametrize("task_name", ROOT_TASKS)
def test_top_level_task_module_loads_with_mocked_pyinfra(pyinfra_task_harness, task_name):
    """Every top-level task should be importable without a real pyinfra host."""
    if task_name == "system.py":
        def editor_status(command, **kwargs):
            assert shlex.split(command)[3:] == ["status", "/etc/environment"]
            assert json.loads(kwargs["_stdin"]) == {"EDITOR": "vi", "VISUAL": "vi"}
            assert kwargs["_sudo"] and not kwargs["print_input"] and not kwargs["print_output"]
            return True, types.SimpleNamespace(stdout="needed")

        pyinfra_task_harness.host.run_shell_command = editor_status
        pyinfra_task_harness.load(task_name, {"editor": "vi", "visual_editor": "vi"})
    else:
        pyinfra_task_harness.load(task_name)


def test_apt_update_helper_forces_update_when_repository_changed(pyinfra_task_harness):
    module = pyinfra_task_harness.load("apt.py")
    changed_operation = OperationResult()
    forced, cached = module.update_apt_sources([changed_operation])
    assert forced is not None
    assert cached is not None
    apt_updates = [
        call for call in pyinfra_task_harness.calls
        if call[0] == "apt" and call[1] == "update"
    ]
    assert any(call[2]["name"] == "Force APT update (repositories changed)"
               for call in apt_updates)
    assert any(call[2].get("cache_time") == 14400 for call in apt_updates)



def test_ci_inventory_runs_tmux_without_personal_workstation_features():
    """The CI inventory explicitly tests tmux while isolating personal settings."""
    inventory = runpy.run_path(str(ROOT / ".github/ci/inventory.py"))
    hosts = inventory["ci"]
    hostname, data = hosts[0]

    assert hostname == "@local"
    assert data["tmux"] is True
    assert data["zsh"] is False
    assert data["powerline"] is True
    assert data["docker_install"] is False
    assert data["docker"]["ci-smoke"] == {
        "image": "alpine:3.21",
        "app_services": ["smoke"],
    }
    assert data["ssh_authorized_keys"] == {
        data["username"]: [
            "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINLXd8InkqcQRvTK+HEKTMEkEWEYHyIcVpX+PcNzFwz2 pyinfra-ci-fixture",
        ],
    }
    assert data["ssh_authorized_keys_enabled"] is False
    expected = {
        "backup": {"enabled": False},
        "power": {"enabled": False},
        "hardware": {"enabled": True},
        "storage": {"enabled": True},
        "peripherals": {"enabled": False},
        "desktop": {
            "enabled": True,
            "packages": ["xdg-utils", "xdg-user-dirs"],
        },
        "maintenance": {"enabled": True},
        "cosmic": {"enabled": False},
    }
    assert {key: data[key] for key in expected} == expected
    assert "workstation" not in data



def test_system_timezone_is_skipped_when_already_configured(pyinfra_task_harness):
    """An already-correct timezone does not schedule a change."""
    pyinfra_task_harness.host.get_fact = lambda fact, **_kwargs: (
        "UTC" if fact.__name__ == "Timezone" else [] if fact.__name__ == "Locales" else None
    )
    pyinfra_task_harness.load("system.py", {"timezone": "UTC"})

    assert not any(
        namespace == "server" and name == "timezone"
        for namespace, name, _kwargs in pyinfra_task_harness.calls
    )



def test_system_timezone_treats_etc_utc_as_utc(pyinfra_task_harness):
    """Equivalent UTC zoneinfo names do not cause repeated timezone operations."""
    pyinfra_task_harness.host.get_fact = lambda fact, **_kwargs: (
        "Etc/UTC" if fact.__name__ == "Timezone" else [] if fact.__name__ == "Locales" else None
    )
    pyinfra_task_harness.load("system.py", {"timezone": "UTC"})

    assert not any(
        namespace == "server" and name == "timezone"
        for namespace, name, _kwargs in pyinfra_task_harness.calls
    )


def test_system_timezone_is_set_when_it_differs(pyinfra_task_harness):
    """A mismatched timezone still schedules the required correction with locale facts."""
    pyinfra_task_harness.host.get_fact = lambda fact, **_kwargs: (
        "Europe/Berlin" if fact.__name__ == "Timezone" else []
    )
    pyinfra_task_harness.load("system.py", {"timezone": "UTC"})

    assert any(
        namespace == "server" and name == "timezone"
        and kwargs["timezone"] == "UTC"
        for namespace, name, kwargs in pyinfra_task_harness.calls
    )


def test_tmux_plugin_commands_run_after_package_installation(pyinfra_task_harness):
    """Plugin scripts are invoked as operations after their package is installed."""
    pyinfra_task_harness.load("tmux.py", {
        "tmux": True,
        "username": "tester",
        "usergroup": "tester",
    })

    package_index = next(
        index for index, call in enumerate(pyinfra_task_harness.calls)
        if call[0] == "apt" and call[1] == "packages"
        and "tmux-plugin-manager" in call[2]["packages"]
    )
    plugin_index = next(
        index for index, call in enumerate(pyinfra_task_harness.calls)
        if call[0] == "server" and call[1] == "shell"
        and call[2].get("name") == "Install and update tmux plugins"
    )
    plugin_operation = pyinfra_task_harness.calls[plugin_index][2]

    assert package_index < plugin_index
    assert callable(plugin_operation["_if"])
    command = plugin_operation["commands"][0]
    assert "[ ! -x /usr/share/tmux-plugin-manager/bin/install_plugins" in command
    assert "[ ! -x /usr/share/tmux-plugin-manager/bin/update_plugins" in command
    assert "install_plugins all" in command
    assert "update_plugins all" in command


def test_mc_skin_and_preferences_use_private_execution_check(pyinfra_task_harness):
    """The skin and selected settings use one owner-scoped reconciliation."""
    harness = pyinfra_task_harness
    settings = {"Panels.show_dot_files": False}
    harness.load("mc.py", {"username": "tester", "usergroup": "tester",
                           "portable_preferences": {"mc": settings}})
    shell = next(kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell"))
    assert shell["_sudo"] and shell["_sudo_user"] == "tester"
    assert shell["commands"][0].endswith("apply mc /home/tester/.config/mc/ini")
    assert json.loads(shell["_stdin"]) == settings

    def read(command, **kwargs):
        assert command.endswith("status mc /home/tester/.config/mc/ini")
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, types.SimpleNamespace(stdout="current")
    harness.host.run_shell_command = read
    assert not shell["_if"]()


def test_hosts_task_schedules_list_based_hostname_mappings(pyinfra_task_harness):
    pyinfra_task_harness.load("hosts.py", {
        "hostnames": {
            "192.0.2.10": ["example.test", "alias.test"],
            "192.0.2.11": ["single.test"],
        },
    })
    calls = [call for call in pyinfra_task_harness.calls if call[1] == "etc_hosts"]
    assert len(calls) == 2
    assert calls[0][2]["ip"] == "192.0.2.10"
    assert calls[0][2]["hostnames"] == ["example.test", "alias.test"]
    assert calls[1][2]["ip"] == "192.0.2.11"
    assert calls[1][2]["hostnames"] == ["single.test"]


def test_hosts_task_removes_ip_when_hostname_list_is_empty(pyinfra_task_harness):
    pyinfra_task_harness.load("hosts.py", {
        "hostnames": {"192.0.2.10": []},
    })
    calls = [call for call in pyinfra_task_harness.calls if call[1] == "etc_hosts"]
    assert len(calls) == 1
    assert calls[0][2]["ip"] == "192.0.2.10"
    assert calls[0][2]["present"] is False
    assert "hostnames" not in calls[0][2]


@pytest.mark.parametrize(
    "hostnames",
    [
        {"192.0.2.10": "example.test alias.test"},
        {"192.0.2.10": ("example.test",)},
        {"192.0.2.10": ["example.test", ""]},
    ],
)
def test_hosts_task_rejects_non_list_or_empty_hostname_values(
    pyinfra_task_harness, hostnames,
):
    with pytest.raises(ValueError, match="list of non-empty strings"):
        pyinfra_task_harness.load("hosts.py", {"hostnames": hostnames})


def test_mdmesh_is_skipped_without_a_configured_domain(pyinfra_task_harness, monkeypatch):
    """An absent or empty MDMesh domain leaves the optional service untouched."""
    monkeypatch.setitem(sys.modules, "tasks.docker", load_module("tasks/docker.py", "tasks.docker"))
    pyinfra_task_harness.load("docker/mdmesh.py", {"docker": {"mdmesh": {}}})
    assert pyinfra_task_harness.calls == []


def test_importing_docker_helpers_does_not_repeat_bootstrap(pyinfra_task_harness):
    """Setup runs when the task is included, once per target."""
    pyinfra_task_harness.load("docker.py", {"docker_install": True})
    setup_calls = list(pyinfra_task_harness.calls)
    assert any(namespace == "apt" and name == "packages" for namespace, name, _ in setup_calls)
    assert callable(load_module("tasks/docker.py", "tasks.docker").deploy_docker_service)
    assert pyinfra_task_harness.calls == setup_calls


@pytest.mark.parametrize(
    ("database_state", "should_initialize"),
    [
        ("fresh", True),
        ("seeded", False),
        ("inconsistent", False),
        ("unavailable", False),
    ],
)
def test_mdmesh_deploys_pinned_android_mdm_with_private_secrets(
    pyinfra_task_harness, monkeypatch, database_state, should_initialize,
):
    """MDMesh uses the shared Compose helper and keeps all persistent data on host paths."""
    monkeypatch.delitem(sys.modules, "tasks.docker", raising=False)
    monkeypatch.setattr(
        pyinfra_task_harness.host, "toolkit_secrets",
        {"docker": {"mdmesh": {
            "database_password": "db-password-" + "x" * 32,
            "hash_secret": "hash-secret-" + "x" * 32,
            "admin_password": "admin-password-" + "x" * 32,
        }}},
        raising=False,
    )
    release_commands = []

    def get_fact(_fact, command="", **_kwargs):
        release_commands.append(command)
        if "api.github.com/repos/MDMesh-app/MDMesh/releases/latest" in command:
            return "v0.5.0"
        if command == "id -u":
            return "0"
        if command == "id -u tester":
            return "1000"
        if "mdm_db_state" in command:
            return database_state
        return ""

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("docker/mdmesh.py", {
        "docker": {"mdmesh": {
            "version": "latest",
            "domain": "mdm.example.com",
            "port": 8030,
            "sablier": {"enabled": True},
        }},
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
    })

    release_request = next(
        command for command in release_commands if "releases/latest" in command
    )
    assert "headers=" in release_request
    assert "pyinfra-mdmesh-task" in release_request

    compose = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "template"
        and kwargs["name"] == "Configure mdmesh"
    )
    assert compose["dest"] == "/home/tester/.docker/mdmesh/docker-compose.yml"
    assert compose["version"] == "0.5.0"
    assert compose["domain"] == "mdm.example.com"
    assert compose["port"] == 8030

    env_file = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "put"
        and kwargs["name"] == "Configure private mdmesh environment"
    )
    assert env_file["dest"] == "/home/tester/.docker/mdmesh/.env"
    assert env_file["mode"] == "600"

    downloads = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "download"
    ]
    assert len(downloads) == 3
    assert all("/refs/tags/v0.5.0/" in item["src"] for item in downloads)

    bootstrap = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs["name"] == "Initialize MDMesh database and enrollment defaults"
    )
    assert callable(bootstrap["_if"])
    bootstrap_command = bootstrap["commands"][0]
    bootstrap_arguments = shlex.split(bootstrap_command)
    assert bootstrap_arguments[:2] == ["bash", "-c"]
    assert "set -euo pipefail" in bootstrap_arguments[2]
    assert "mdm_seed" in bootstrap_arguments[2]
    assert "mdm_post_seed" in bootstrap_arguments[2]
    fresh_branch = bootstrap_arguments[2].split("fresh)", 1)[1].split(";;", 1)[0]
    assert "mdm_post_seed" in fresh_branch
    assert bootstrap_arguments[2].count("mdm_post_seed") == 1
    assert "inconsistent" in bootstrap_arguments[2]
    assert "mdm_pwhash" in bootstrap_arguments[2]
    assert "passwordreset=true" in bootstrap_arguments[2]
    assert "refusing to overwrite" in bootstrap_arguments[2]
    assert "passwordreset=false means an administrator has changed it" in bootstrap_arguments[2]
    assert "UPDATE users SET password='$admin_hash'" in bootstrap_arguments[2]
    # Existing databases with a healthy administrator skip initialization,
    # even if their enrollment defaults have since been changed.
    if database_state == "unavailable":
        with pytest.raises(RuntimeError, match="Unable to determine MDMesh database state"):
            bootstrap["_if"]()
    else:
        assert bootstrap["_if"]() is should_initialize
    assert not any("SELECT count(*) FROM settings" in command for command in release_commands)
    database_state_command = next(
        command for command in release_commands
        if "mdm_db_state" in command
    )
    assert "mdm_db_state" in database_state_command
    assert "pg_isready -U mdmesh -d mdmesh" in database_state_command
    assert "public.settings" in database_state_command
    assert "public.devices" in database_state_command
    assert "seq 1 120" in database_state_command
    assert not any("SELECT count(*) FROM users" in command for command in release_commands)

    mdmesh_config = pyinfra_task_harness.host.data.get("docker", {}).get("mdmesh", {})
    assert mdmesh_config["sablier"] == {"enabled": False}

    compose_template = (ROOT / "templates/docker/mdmesh/docker-compose.yml.j2").read_text()
    assert "/var/lib/postgresql/data" in compose_template
    assert "/opt/mdmesh" in compose_template
    assert "/var/run/docker.sock:/var/run/docker.sock" in compose_template
    assert "volumes:" not in compose_template.splitlines()
    assert "pgdata:" not in compose_template
    assert "mdmeshdata:" not in compose_template


def test_mdmesh_requires_encrypted_secrets(pyinfra_task_harness, monkeypatch):
    """An incomplete MDMesh secret set fails before any deployment operations are scheduled."""
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {"docker": {"mdmesh": {}}}, raising=False)
    with pytest.raises(ValueError, match="database_password, hash_secret, admin_password"):
        pyinfra_task_harness.load("docker/mdmesh.py", {
            "docker": {"mdmesh": {
                "version": "0.5.0",
                "domain": "mdm.example.com",
            }},
        })


def test_paperless_exposes_consume_directory_in_home(pyinfra_task_harness, monkeypatch):
    """Paperless imports files placed in the user's visible ~/Paperless folder."""
    monkeypatch.setattr(
        pyinfra_task_harness.host, "toolkit_secrets",
        {"docker": {"paperless": {
            "postgres_password": "ci-postgres",
            "secret_key": "ci-paperless-secret",
        }}},
        raising=False,
    )
    pyinfra_task_harness.load("docker/paperless.py", {
        "docker": {"paperless": {}},
        "username": "tester",
        "usergroup": "tester",
    })

    link = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "link"
        and kwargs["name"] == "Create Paperless host import folder"
    )
    assert link["path"] == "/home/tester/Paperless"
    assert link["target"] == "/home/tester/.docker/paperless/consume"
    assert link["symbolic"] is True
    assert link["user"] == "tester"
    assert link["group"] == "tester"
    assert link["_sudo"] is False

def test_docker_container_includes_only_configured_services(pyinfra_task_harness):
    pyinfra_task_harness.load("docker_container.py", {
        "docker": {
            "ci-smoke": {},
            "miniflux": {},
            "grav": {},
            "mdmesh": {"domain": "mdm.example.com"},
        },
    })
    assert pyinfra_task_harness.included == [
        "tests/fixtures/ci-smoke.py",
        "tasks/docker/miniflux.py",
        "tasks/docker/grav.py",
        "tasks/docker/mdmesh.py",
    ]


def test_docker_container_skips_mdmesh_without_domain(pyinfra_task_harness):
    """MDMesh is not deployed unless its required public hostname is configured."""
    pyinfra_task_harness.load("docker_container.py", {
        "docker": {"mdmesh": {"version": "0.5.0"}},
    })
    assert "tasks/docker/mdmesh.py" not in pyinfra_task_harness.included


def test_vscodium_rejects_invalid_extension_configuration(pyinfra_task_harness):
    with pytest.raises(ValueError, match="Invalid VSCodium extension ID"):
        pyinfra_task_harness.load("vscodium.py", {
            "vscodium": {"extensions": ["not-an-extension"]},
        })


def test_vscodium_deduplicates_extensions_and_installs_missing_ids(pyinfra_task_harness):
    pyinfra_task_harness.load("vscodium.py", {
        "vscodium": {"extensions": ["vendor.extension", "vendor.extension"]},
    })
    installs = [
        call for call in pyinfra_task_harness.calls
        if call[1] == "shell" and "Install VSCodium extension" in call[2].get("name", "")
    ]
    assert len(installs) == 1
    assert "vendor.extension" in installs[0][2]["commands"][0]


def test_flatpak_facts_ignore_blank_output_lines(pyinfra_task_harness):
    module = pyinfra_task_harness.load("flatpak.py")
    assert module.FlatpakUpdates().process(["app.one", "", " app.two "]) == [
        "app.one", " app.two ",
    ]
    assert module.FlatpakRemoteApplications().process([
        "Ref Origin",
        "",
        "app/org.example.App/x86_64/stable flathub",
        "runtime/org.example.Codecs/x86_64/stable other",
    ]) == {
        "flathub": {"org.example.App"},
        "other": {"org.example.Codecs"},
    }


def test_flatpak_ref_ids_normalizes_application_and_runtime_refs(pyinfra_task_harness):
    """Flatpak refs are normalized consistently for apps and runtimes."""
    module = pyinfra_task_harness.load("flatpak.py")
    assert module.flatpak_ref_ids([
        "app/org.example.App/x86_64/stable",
        "runtime/org.example.Codecs/x86_64/stable",
        "org.example.Installed/x86_64/stable",
        "org.example.Bare",
    ]) == [
        "org.example.App",
        "org.example.Codecs",
        "org.example.Installed",
        "org.example.Bare",
    ]


def test_ufw_fact_parsers_and_rule_matching(pyinfra_task_harness):
    module = pyinfra_task_harness.load("ufw.py")
    assert module.UfwActive().process(["Status: active"]) is True
    assert module.UfwActive().process(["Status: inactive"]) is False
    assert module.UfwRules().process([
        "Status: active", "To                         Action      From",
        "22/tcp                     ALLOW IN    Anywhere",
    ]) == {"22/tcp                     ALLOW IN    Anywhere"}
    assert module.UfwDefaults().process([
        "Default: deny (incoming), allow (outgoing), disabled (routed)",
    ]) == {"incoming": "deny", "outgoing": "allow", "routed": "disabled"}
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: {
        "22/tcp ALLOW Anywhere",
    }
    assert module.ufw_rule_exists("22/tcp") is True
    assert module.ufw_rule_exists("80/tcp") is False


def test_apparmor_fact_parses_json_profiles(pyinfra_task_harness):
    module = pyinfra_task_harness.load("apparmor.py")
    assert module.AppArmorStatus().process(['{"profiles": {"/usr/bin/foo": "enforce"}}']) == {
        "/usr/bin/foo": "enforce",
    }


def test_sudoers_fact_preserves_file_content_with_trailing_newline(pyinfra_task_harness):
    module = pyinfra_task_harness.load("sudo.py")
    assert module.SudoersFile().process(["Defaults timestamp_timeout=10"]) == (
        "Defaults timestamp_timeout=10\n"
    )
    assert module.SudoersFile().process([]) == ""


def test_wireguard_skips_service_when_host_is_on_local_network(pyinfra_task_harness):
    pyinfra_task_harness.host.get_fact = (
        lambda _fact, **_kwargs: {"eth0": ["192.168.42.25"]}
    )
    pyinfra_task_harness.load("vpn.py", {
        "local_network_cidr": "192.168.42.0/24",
        "wireguard_interface": "home",
    })
    service_calls = [
        call for call in pyinfra_task_harness.calls
        if call[0] == "server" and call[1] == "service"
    ]
    assert len(service_calls) == 2
    active_calls = [call[2] for call in service_calls if call[2]["_if"]()]
    assert len(active_calls) == 1
    assert active_calls[0]["service"] == "wg-quick@home"
    assert active_calls[0]["enabled"] is False
    assert active_calls[0]["running"] is None


def test_wireguard_ignores_loopback_and_link_local_addresses(pyinfra_task_harness):
    pyinfra_task_harness.host.get_fact = (
        lambda _fact, **_kwargs: {
            "lo": ["127.0.0.1"],
            "eth0": ["169.254.10.20"],
        }
    )
    pyinfra_task_harness.load("vpn.py", {
        "local_network_cidr": "127.0.0.0/8",
        "wireguard_interface": "home",
    })
    service_call = next(
        call for call in pyinfra_task_harness.calls
        if call[0] == "server" and call[1] == "service" and call[2]["_if"]()
    )
    assert service_call[2]["running"] is True
    assert service_call[2]["enabled"] is False


def test_caddyfile_does_not_set_a_global_response_write_timeout():
    """Dynamic Sablier pages do not need the previous global response deadline."""
    template = (ROOT / "templates/Caddyfile.j2").read_text()
    assert "write 2m" not in template


def test_sablier_caddy_routes_only_wrap_configured_docker_services(pyinfra_task_harness):
    """Only configured Docker reverse proxies should be routed through Sablier."""
    module = pyinfra_task_harness.load("caddy.py")
    config = {
        "linkwarden.example:443": {"reverse_proxy": "127.0.0.1:8021"},
        "fints.example:443": {"reverse_proxy": "127.0.0.1:8024"},
        "external.example:443": {"reverse_proxy": "127.0.0.1:9000"},
        "custom.example:443": {"reverse_proxy": "127.0.0.1:8123"},
        "custom-extra.example:443": {"reverse_proxy": "127.0.0.1:8124"},
    }
    docker = {
        "linkwarden": {"port": 8021},
        "firefly-iii": {"port": 8023, "fints_port": 8024},
        "custom": {"port": 8123, "metrics_port": 8124},
    }
    result = module.build_sablier_caddy_config(
        config,
        docker,
        {"enabled": True, "default_duration": "45m"},
    )
    assert "route" in result["linkwarden.example:443"]
    assert "route" in result["fints.example:443"]
    assert "route" in result["custom.example:443"]
    assert "route" in result["custom-extra.example:443"]
    assert result["external.example:443"]["reverse_proxy"] == "127.0.0.1:9000"
    linkwarden_sablier = result["linkwarden.example:443"]["route"][
        "sablier http://127.0.0.1:10000"
    ]
    assert linkwarden_sablier["group"] == "linkwarden"
    assert linkwarden_sablier["session_duration"] == "45m"
    assert linkwarden_sablier["dynamic"] == {
        "display_name": "Linkwarden",
        "theme": "ghost",
        "show_details": "true",
        "refresh_frequency": "5s",
    }
    assert (
        result["fints.example:443"]["route"]
        ["sablier http://127.0.0.1:10000"]["group"]
        == "firefly-iii"
    )
    assert "reverse_proxy" in config["linkwarden.example:443"]


def test_sablier_dynamic_options_can_be_overridden_per_service(pyinfra_task_harness):
    """Per-service dynamic presentation options override the global defaults."""
    module = pyinfra_task_harness.load("caddy.py")
    result = module.build_sablier_caddy_config(
        {"custom.example:443": {"reverse_proxy": "127.0.0.1:8123"}},
        {"custom": {"port": 8123, "sablier": {
            "display_name": "Custom Service",
            "theme": "matrix",
            "show_details": False,
            "refresh_frequency": "3s",
        }}},
        {"enabled": True, "default_theme": "retro", "refresh_frequency": "10s"},
    )
    dynamic = result["custom.example:443"]["route"][
        "sablier http://127.0.0.1:10000"
    ]["dynamic"]
    assert dynamic == {
        "display_name": "Custom Service",
        "theme": "matrix",
        "show_details": "false",
        "refresh_frequency": "3s",
    }


def test_sablier_blocking_strategy_remains_available(pyinfra_task_harness):
    """Services can opt into blocking mode and retain its timeout override."""
    module = pyinfra_task_harness.load("caddy.py")
    result = module.build_sablier_caddy_config(
        {"custom.example:443": {"reverse_proxy": "127.0.0.1:8123"}},
        {"custom": {"port": 8123, "sablier": {
            "strategy": "blocking",
            "blocking_timeout": "7m",
        }}},
        {"enabled": True, "blocking_timeout": "3m"},
    )
    sablier = result["custom.example:443"]["route"][
        "sablier http://127.0.0.1:10000"
    ]
    assert sablier["blocking"] == {"timeout": "7m"}
    assert "dynamic" not in sablier


def test_sablier_rejects_unknown_strategy(pyinfra_task_harness):
    """Invalid strategy names fail instead of silently generating bad Caddy config."""
    module = pyinfra_task_harness.load("caddy.py")
    with pytest.raises(ValueError, match="Unsupported Sablier strategy"):
        module.build_sablier_caddy_config(
            {"custom.example:443": {"reverse_proxy": "127.0.0.1:8123"}},
            {"custom": {"port": 8123, "sablier": {"strategy": "unknown"}}},
            {"enabled": True},
        )


def test_homepage_is_managed_by_sablier_by_default(pyinfra_task_harness):
    """Homepage can use the global Sablier setting and its own service group."""
    module = pyinfra_task_harness.load("caddy.py")
    result = module.build_sablier_caddy_config(
        {"homepage.example:443": {"reverse_proxy": "127.0.0.1:8020"}},
        {"homepage": {"port": 8020}},
        {"enabled": True},
    )
    route = result["homepage.example:443"]["route"]
    assert route["sablier http://127.0.0.1:10000"]["group"] == "homepage"


def test_docker_service_app_services_come_from_service_configuration(pyinfra_task_harness):
    """Systemd unit receives app services from Docker config, with a generic fallback."""
    module = pyinfra_task_harness.load("docker.py", {
        "docker_sablier": {"enabled": True},
        "docker": {
            "custom": {
                "app_services": ["worker", "scheduler"],
                "sablier_services": ["worker", "scheduler", "database"],
            },
            "generic": {},
        },
    })
    pyinfra_task_harness.host.get_fact = lambda _fact, command="", **_kwargs: (
        "1000" if command.startswith("id -u")
        else ("worker scheduler database" if "/custom/" in command else "generic")
    ) if "config --services" in command or command.startswith("id -u") else ""
    module.deploy_docker_service("custom", "Custom", "/home/tester")
    module.deploy_docker_service("generic", "Generic", "/home/tester", compose_services=["generic"])
    unit_calls = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "template"
        and kwargs.get("src") == "templates/docker/systemd.service.j2"
    ]
    assert [call["app_services"] for call in unit_calls] == [
        ["worker", "scheduler"],
        ["generic"],
    ]
    override_calls = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "template"
        and kwargs.get("src") == "templates/docker/sablier-override.yml.j2"
    ]
    assert [call["sablier_services"] for call in override_calls] == [
        ["database", "scheduler", "worker"],
        ["generic"],
    ]


def test_docker_service_rejects_empty_app_services(pyinfra_task_harness):
    """An explicit empty list must not be replaced by the service fallback."""
    module = pyinfra_task_harness.load("docker.py", {
        "docker_sablier": {"enabled": False},
        "docker": {"custom": {}},
    })

    with pytest.raises(ValueError, match="Invalid app_services configuration"):
        module.deploy_docker_service(
            "custom", "Custom", "/home/tester", app_services=[]
        )


def test_dehydrated_certificate_lines_support_multiple_certificates_and_sans(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    assert module.build_domains_file([
        ["*.example.com"],
        ["other.example.com", "www.other.example.com", "api.other.example.com"],
    ]) == [
        "*.example.com",
        "other.example.com www.other.example.com api.other.example.com",
    ]
    assert module.build_domains_file([]) == []
    with pytest.raises(ValueError, match="Certificate definition 1.*got str"):
        module.build_domains_file(["*.example.com"])
    with pytest.raises(ValueError, match="Certificate definition 1.*got list"):
        module.build_domains_file([[]])
    with pytest.raises(ValueError, match="Certificate definitions must be a list.*got str"):
        module.build_domains_file("*.example.com")


def test_dehydrated_hostname_certificates_group_names_and_keep_private_ips(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    assert module.build_dehydrated_certificates(
        {
            "192.168.1.10": ["server.example.com", "files.example.com", "localhost"],
            "10.0.0.5": ["nas.example.com"],
        },
        ["example.com"],
    ) == [
        ["server.example.com", "files.example.com"],
        ["nas.example.com"],
    ]


def test_dehydrated_hostname_certificates_apply_zone_boundaries_and_blacklist(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    assert module.build_dehydrated_certificates(
        {
            "192.168.1.10": ["web.example.com", "private.example.com"],
            "192.168.1.20": ["nas.example.com", "shared.example.com"],
            "192.168.1.21": ["shared.example.com"],
            "192.168.1.30": ["example.com.attacker.test", "other.test"],
        },
        ["example.com"],
        blacklist=["192.168.1.20", "private.example.com"],
    ) == [["web.example.com"]]


def test_dehydrated_wildcards_suppress_only_one_label_hostname_matches(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    assert module.build_dehydrated_certificates(
        {
            "192.168.1.10": [
                "web.example.com",
                "nested.api.example.com",
                "example.com",
                "other.example.net",
            ],
        },
        ["example.com", "example.net"],
        wildcards=[["*.example.com"]],
    ) == [
        ["*.example.com"],
        ["nested.api.example.com", "example.com", "other.example.net"],
    ]


def test_dehydrated_wildcard_certificate_can_include_apex_san(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    assert module.build_dehydrated_certificates(
        {"192.168.1.10": ["www.example.com", "example.com"]},
        ["example.com"],
        wildcards=[["example.com", "*.example.com"]],
    ) == [["example.com", "*.example.com"]]


def test_dehydrated_auto_hostname_discovery_can_be_disabled(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    assert module.build_dehydrated_certificates(
        {"192.168.1.10": ["web.example.com"]},
        ["example.com"],
        wildcards=[["*.example.com"]],
        auto_enabled=False,
    ) == [["*.example.com"]]
    assert module.build_dehydrated_certificates(
        {"192.168.1.10": ["web.example.com"]},
        ["example.com"],
        auto_enabled=False,
    ) == []


def test_dehydrated_certificate_configuration_rejects_unsafe_inputs(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")
    with pytest.raises(ValueError, match="outside the configured"):
        module.build_dehydrated_certificates(
            {}, ["example.com"], wildcards=[["*.attacker.test"]]
        )
    with pytest.raises(ValueError, match="duplicate zones"):
        module.build_dehydrated_certificates({}, ["example.com", "example.com"])
    with pytest.raises(ValueError, match="must be a boolean"):
        module.build_dehydrated_certificates({}, ["example.com"], auto_enabled="yes")
    with pytest.raises(ValueError, match="more than one certificate"):
        module.build_domains_file([
            ["example.com", "www.example.com"],
            ["example.net", "www.example.com"],
        ])
    with pytest.raises(ValueError, match="overlaps a hostname"):
        module.build_dehydrated_certificates(
            {"192.168.1.20": ["internal.example.com"]},
            ["example.com"],
            blacklist=["internal.example.com"],
            wildcards=[["*.example.com"]],
        )
    with pytest.raises(ValueError, match="Invalid domain"):
        module.build_domains_file([["not a domain"]])

def test_docker_service_treats_missing_systemd_status_as_inactive(pyinfra_task_harness):
    """A missing Command fact must not abort Docker service deployment."""
    module = pyinfra_task_harness.load("docker.py", {
        "docker": {"custom": {}},
    })
    pyinfra_task_harness.host.get_fact = lambda _fact, command="", **_kwargs: (
        "1000" if command.startswith("id -u")
        else ("custom" if "config --services" in command else None)
    )
    module.deploy_docker_service("custom", "Custom", "/home/tester")
    service_calls = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    ]
    assert len(service_calls) == 1
    assert service_calls[0]["_if"]() is True


def test_caddy_deploys_and_enables_daily_renewal_timer(pyinfra_task_harness, monkeypatch):
    """Caddy certificate renewal is scheduled by the user systemd timer."""
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {
        "dehydrated": {"hetzner_api_token": "test-token"},
    })
    pyinfra_task_harness.load("caddy.py", {
        "docker": {"custom": {"port": 8080}},
        "caddy_config": {"example.org:443": {"reverse_proxy": "127.0.0.1:8080"}},
        "hostnames": {"192.0.2.10": ["example.org"]},
        "dehydrated_zones": ["example.org"],
        "caddy_versions": {
            "version": "2.11.2",
            "sablier_plugin": "v1.0.2",
            "dehydrated": "0.7.2",
        },
    })
    timer_calls = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Enable daily Caddy certificate renewal"
    ]
    assert len(timer_calls) == 1
    assert any(
        command.endswith("systemctl --user enable --now caddy-renew.timer")
        for command in timer_calls[0]["commands"]
    )
    assert timer_calls[0]["_if"]() is True

def test_dehydrated_hook_handles_text_exit_argument():
    """A textual Dehydrated exit_hook argument must not trigger nounset errors."""
    hook = ROOT / "files/dehydrated_hook.sh"
    result = subprocess.run(
        ["bash", str(hook), "exit_hook", "The challenge failed"],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "API_TOKEN": "test-token"},
    )
    assert result.returncode == 0
    assert "dehydrated reported an error: The challenge failed" in result.stderr


def test_caddy_image_creates_dehydrated_config_include_directory():
    """The configured CONFIG_D path exists in the built Caddy image."""
    dockerfile = (ROOT / "templates/caddy/Dockerfile.j2").read_text()
    assert "mkdir -p /etc/dehydrated/conf.d" in dockerfile
    assert "caddy:{{ caddy_version }}-builder" in dockerfile
    assert "sablier-caddy-plugin@{{ sablier_plugin_version }}" in dockerfile
    assert "dehydrated/v{{ dehydrated_version }}/dehydrated" in dockerfile
    assert "ca-certificates setpriv" in dockerfile
    renewal_service = (ROOT / "templates/caddy/dehydrated-renew.service.j2").read_text()
    assert "docker exec --user {{ uid }}:{{ gid }} caddy /usr/local/bin/renew.sh" in renewal_service
    compose = (ROOT / "templates/docker/caddy/docker-compose.yml.j2").read_text()
    assert "    user:" not in compose
    assert "      - ALL" in compose
    assert "      - NET_BIND_SERVICE" in compose
    assert "      - SETUID" in compose
    assert "      - SETGID" in compose
    assert 'CADDY_UID: "{{ uid }}"' in compose
    assert 'CADDY_GID: "{{ gid }}"' in compose
    entrypoint = (ROOT / "files/caddy/entrypoint.sh").read_text()
    assert "--inh-caps=+net_bind_service" in entrypoint
    assert "--ambient-caps=+net_bind_service" in entrypoint
    assert 'exec setpriv' in entrypoint

def test_caddy_does_not_rebuild_or_recreate_when_image_and_container_are_current(
    pyinfra_task_harness, monkeypatch,
):
    """An unchanged Caddy image and healthy container cause no Docker actions."""
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {
        "dehydrated": {"hetzner_api_token": "test-token"},
    })
    status_sudo_flags = []
    def get_fact(fact, command="", **kwargs):
        if "systemctl --user is-active caddy-renew.timer" in command:
            status_sudo_flags.append(kwargs.get("_sudo"))
        if "id -u" in command or "id -g" in command:
            return "1000"
        if "--dry-run up --no-deps -d" in command:
            return "Container caddy Running"
        if "docker image inspect" in command:
            return "present"
        if "docker inspect -f '{{.State.Running}}'" in command:
            return "true"
        if "docker inspect -f '{{.State.Health.Status}}'" in command:
            return "healthy"
        if "systemctl --user is-active caddy-renew.timer" in command:
            return "active"
        if ".pyinfra-caddyfile.sha256" in command:
            return "match"
        return ""

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("caddy.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "docker": {"custom": {"port": 8080}},
        "caddy_config": {"example.org:443": {"reverse_proxy": "127.0.0.1:8080"}},
        "hostnames": {"192.0.2.10": ["example.org"]},
        "dehydrated_zones": ["example.org"],
        "caddy_versions": {
            "version": "2.11.2",
            "sablier_plugin": "v1.0.2",
            "dehydrated": "0.7.2",
        },
    })
    docker_actions = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") in {
            "Enable daily Caddy certificate renewal",
            "Build Caddy image with Sablier plugin and Dehydrated",
            "Start Caddy and Dehydrated containers",
            "Wait for Caddy container health",
            "Validate and reload Caddy when deployed configuration is unacknowledged",
        }
    ]
    assert len(docker_actions) == 5
    assert all(call["_if"]() is False for call in docker_actions), [
        (call["name"], call["_if"]()) for call in docker_actions
    ]
    assert status_sudo_flags == [False]


def test_caddy_retries_reload_when_deployed_config_is_not_acknowledged(
    pyinfra_task_harness, monkeypatch,
):
    """A missing or stale reload marker causes validation and reload to run."""
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {
        "dehydrated": {"hetzner_api_token": "test-token"},
    })
    def get_fact(_fact, command="", **_kwargs):
        if "id -u" in command or "id -g" in command:
            return "1000"
        if "docker image inspect" in command:
            return "present"
        if "docker inspect -f '{{.State.Running}}'" in command:
            return "true"
        if "docker inspect -f '{{.State.Health.Status}}'" in command:
            return "healthy"
        if "systemctl --user is-active caddy-renew.timer" in command:
            return "active"
        if ".pyinfra-caddyfile.sha256" in command:
            return "drift"
        return ""

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("caddy.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "docker": {"custom": {"port": 8080}},
        "caddy_config": {"example.org:443": {"reverse_proxy": "127.0.0.1:8080"}},
        "hostnames": {"192.0.2.10": ["example.org"]},
        "dehydrated_zones": ["example.org"],
        "caddy_versions": {
            "version": "2.11.2",
            "sablier_plugin": "v1.0.2",
            "dehydrated": "0.7.2",
        },
    })
    reload_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == (
            "Validate and reload Caddy when deployed configuration is unacknowledged"
        )
    )
    assert reload_call["_if"]() is True
    command = reload_call["commands"][0]
    assert "caddy validate --config /etc/pyinfra-caddy/Caddyfile" in command
    assert "caddy reload --config /etc/pyinfra-caddy/Caddyfile" in command
    assert "/config/.pyinfra-caddyfile.sha256" in command


def test_sablier_systemd_preparation_reconciles_existing_containers():
    """Sablier preparation updates labels without starting on-demand services."""
    unit = (ROOT / "templates/docker/systemd.service.j2").read_text()
    assert "docker compose {{ compose_files }} up --no-start" in unit
    assert "docker compose {{ compose_files }} create" not in unit


def test_homepage_api_requests_bypass_sablier_only_on_matching_paths(pyinfra_task_harness):
    """Homepage widget API prefixes bypass Sablier; other requests remain protected."""
    module = pyinfra_task_harness.load("caddy.py")
    homepage_services = [
        {"Services": [
            {"Miniflux": {"widget": {"type": "miniflux", "url": "https://rss.example"}}},
            {"Linkwarden": {"widget": {"type": "linkwarden", "url": "https://links.example"}}},
            {"Paperless": {"widget": {"type": "paperlessngx", "url": "https://paper.example"}}},
            {"Firefly": {"widget": {"type": "firefly", "url": "https://firefly.example"}}},
            {"Portainer": {"widget": {"type": "portainer", "url": "https://portainer.example", "env": 3}}},
            {"Forgejo": {"widget": {"type": "gitea", "url": "https://forgejo.example"}}},
            {"NocoDB": {"widget": {"type": "customapi", "url": "https://nocodb.example/api/v2/meta/bases/"}}},
            {"Snipe": {"widget": {"type": "customapi", "url": "https://snipe.example/api/v1/dashboard/companies"}}},
            {"TimeTagger": {"widget": {"type": "customapi", "url": "https://time.example/timetagger/api/v2/records?running=true"}}},
        ]},
    ]
    original = __import__("copy").deepcopy(homepage_services)
    exclusions = homepage_api_exclusions(homepage_services)
    assert exclusions["rss.example"] == ["/api/*", "/v1/*"]
    assert exclusions["links.example"] == ["/api/*", "/v1/*"]
    assert exclusions["portainer.example"] == ["/api/*", "/v1/*"]
    assert exclusions["nocodb.example"] == ["/api/*", "/api/v2/meta/bases/", "/v1/*"]
    assert exclusions["snipe.example"] == ["/api/*", "/api/v1/dashboard/companies", "/v1/*"]
    assert exclusions["time.example"] == ["/api/*", "/timetagger/api/v2/records", "/v1/*"]
    assert homepage_services == original
    # Widgets sharing a hostname are combined without changing Homepage config.
    homepage_services[0]["Services"].append(
        {"Second": {"widget": {"type": "customapi", "url": "https://rss.example/custom/status?x=1"}}}
    )
    combined = homepage_api_exclusions(homepage_services)
    assert combined["rss.example"] == ["/api/*", "/custom/status", "/v1/*"]
    config = {
        "links.example:443": {"reverse_proxy": "127.0.0.1:8021", "header": ["-Server"]},
        "other.example:443": {"reverse_proxy": "127.0.0.1:8022"},
    }
    result = module.build_sablier_caddy_config(
        config,
        {"linkwarden": {"port": 8021}, "paperless": {"port": 8022}},
        {"enabled": True, "homepage_services": homepage_services},
    )
    linkwarden_route = result["links.example:443"]["route"]
    assert linkwarden_route["@homepage_api"]["path"] == "/api/* /v1/*"
    assert linkwarden_route["handle @homepage_api"]["reverse_proxy"] == "127.0.0.1:8021"
    assert list(linkwarden_route) == [
        "@homepage_api",
        "handle @homepage_api",
        "sablier http://127.0.0.1:10000",
        "reverse_proxy",
    ]
    assert linkwarden_route["sablier http://127.0.0.1:10000"] == {
        "group": "linkwarden",
        "session_duration": "60m",
        "dynamic": {
            "display_name": "Linkwarden",
            "theme": "ghost",
            "show_details": "true",
            "refresh_frequency": "5s",
        },
    }
    assert result["links.example:443"]["header"] == ["-Server"]
    assert result["other.example:443"]["route"]["sablier http://127.0.0.1:10000"]
    assert list(result["other.example:443"]["route"]) == [
        "sablier http://127.0.0.1:10000",
        "reverse_proxy",
    ]

def test_snipe_it_uses_direct_bind_mounts():
    """Snipe-IT persists database and application data in host directories."""
    compose = (ROOT / "templates/docker/snipe-it/docker-compose.yml.j2").read_text()
    assert (
        '      - "{{ homedir }}/.docker/snipe-it/database:/var/lib/mysql"'
        in compose
    )
    assert (
        '      - "{{ homedir }}/.docker/snipe-it/storage:/var/lib/snipeit"'
        in compose
    )
    assert "database_data:" not in compose
    assert "storage_data:" not in compose


def test_appflowy_is_dispatched_when_configured(pyinfra_task_harness):
    """AppFlowy deployment is included only when its Docker service key exists."""
    pyinfra_task_harness.load("docker_container.py", {
        "docker": {"appflowy": {}},
    })
    assert pyinfra_task_harness.included == ["tasks/docker/appflowy.py"]


def test_appflowy_caddy_route_uses_loopback_upstream(pyinfra_task_harness):
    """Caddy routes configured AppFlowy services through their loopback-only port."""
    config = {
        "appflowy.example:443": {"reverse_proxy": "127.0.0.1:8026"},
    }
    module = pyinfra_task_harness.load("caddy.py")
    result = module.build_sablier_caddy_config(
        config,
        {"appflowy": {"port": 8026}},
        {"enabled": True},
    )
    route = result["appflowy.example:443"]["route"]
    assert route["sablier http://127.0.0.1:10000"]["group"] == "appflowy"
    assert route["reverse_proxy"] == "127.0.0.1:8026"


def test_appflowy_requires_encrypted_credentials(pyinfra_task_harness):
    """AppFlowy refuses to deploy with missing required credentials."""
    with pytest.raises(ValueError, match="Missing required secrets.docker.appflowy"):
        pyinfra_task_harness.load("docker/appflowy.py")



def test_docker_service_accepts_multiple_restart_triggers(pyinfra_task_harness):
    """A list of changed assets can restart a Compose service without nested triggers."""
    module = pyinfra_task_harness.load("docker.py", {
        "docker": {"custom": {}},
        "docker_sablier": {"enabled": False},
    })
    observed = []
    module.any_changed = lambda *operations: (
        observed.extend(operations) or (lambda: False)
    )
    pyinfra_task_harness.host.get_fact = lambda _fact, command="", **_kwargs: (
        "1000" if command.startswith("id -u")
        else ("active" if "show --property=ActiveState --value custom" in command else "")
    )
    triggers = [OperationResult(), OperationResult()]
    module.deploy_docker_service(
        "custom", "Custom", "/home/tester", restart_if=triggers
    )
    reload_call = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs.get("name") == "Reload systemd and ensure custom is prepared"
    )
    reload_call["_if"]()
    assert observed[-2:] == triggers






def test_appflowy_secret_environment_is_uploaded_with_private_permissions(
    pyinfra_task_harness, monkeypatch,
):
    """The secret-bearing .env is uploaded without rendering a content diff."""
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {
        "docker": {
            "appflowy": {
                "postgres_password": "a" * 32,
                "admin_password": "b" * 16,
                "jwt_secret": "c" * 32,
                "minio_access_key": "d" * 20,
                "minio_secret_key": "e" * 32,
            },
        },
    })
    docker_module = types.ModuleType("tasks.docker")
    docker_module.deploy_docker_service = lambda **_kwargs: None
    docker_module.ensure_numeric_directory = lambda *_args, **_kwargs: None
    monkeypatch.setitem(sys.modules, "tasks.docker", docker_module)
    pyinfra_task_harness.load("docker/appflowy.py", {
        "username": "gpkvt",
        "docker": {"appflowy": {}},
    })
    env_uploads = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "put"
        and kwargs.get("dest", "").endswith("/appflowy/.env")
    ]
    assert len(env_uploads) == 1
    assert env_uploads[0]["mode"] == "600"
    assert env_uploads[0]["user"] == "gpkvt"
    assert "GOTRUE_JWT_SECRET=" in env_uploads[0]["src"].getvalue()
    assert not any(
        namespace == "files" and name == "template"
        and kwargs.get("dest", "").endswith("/appflowy/.env")
        for namespace, name, kwargs in pyinfra_task_harness.calls
    )


def test_cron_task_manages_user_and_root_jobs(pyinfra_task_harness):
    pyinfra_task_harness.load("cron.py", {
        "username": "deploy",
        "cron_jobs": [
            {
                "name": "user-cleanup",
                "command": "/usr/local/bin/cleanup",
                "scope": "user",
                "minute": "*/15",
            },
            {
                "name": "root-maintenance",
                "command": "/usr/local/sbin/maintenance",
                "scope": "root",
                "special_time": "@daily",
            },
        ],
    })

    installs = [
        call for call in pyinfra_task_harness.calls
        if call[0] == "crontab" and call[1] == "crontab"
    ]
    assert len(installs) == 2
    user_job = installs[0][2]
    assert user_job["cron_name"] == "user-cleanup"
    assert user_job["user"] == "deploy"
    assert user_job["_sudo"] is True
    assert user_job["minute"] == "*/15"

    root_job = installs[1][2]
    assert root_job["cron_name"] == "root-maintenance"
    assert root_job["user"] == "root"
    assert root_job["special_time"] == "@daily"

    assert any(
        call[0] == "apt" and call[1] == "packages"
        and call[2]["packages"] == ["cron"]
        for call in pyinfra_task_harness.calls
    )
    assert any(
        call[0] == "server" and call[1] == "service"
        and call[2]["service"] == "cron"
        and call[2]["running"] is True
        and call[2]["enabled"] is True
        for call in pyinfra_task_harness.calls
    )


def test_cron_task_does_nothing_without_configured_jobs(pyinfra_task_harness):
    pyinfra_task_harness.load("cron.py", {"cron_jobs": []})

    assert not pyinfra_task_harness.calls


def test_cron_task_can_remove_job_by_stable_name(pyinfra_task_harness):
    pyinfra_task_harness.load("cron.py", {
        "username": "deploy",
        "cron_jobs": [{
            "name": "obsolete-job",
            "command": "/usr/local/bin/obsolete",
            "scope": "user",
            "present": False,
        }],
    })

    removal = [
        call for call in pyinfra_task_harness.calls
        if call[0] == "crontab" and call[1] == "crontab"
    ]
    assert len(removal) == 1
    assert removal[0][2]["cron_name"] == "obsolete-job"
    assert removal[0][2]["present"] is False


@pytest.mark.parametrize(
    ("config", "error"),
    [
        ({"cron_jobs": "not-a-list"}, "cron_jobs must be a list"),
        ({"username": "deploy", "cron_jobs": [{
            "name": "missing-schedule", "command": "/bin/true",
        }]}, "requires a schedule"),
        ({"username": "deploy", "cron_jobs": [{
            "name": "bad-scope", "command": "/bin/true", "scope": "system",
            "minute": 0,
        }]}, "Invalid cron scope"),
        ({"username": "deploy", "cron_jobs": [{
            "name": "bad-command", "command": "/bin/true\n/bin/false",
            "minute": 0,
        }]}, "single-line command"),
        ({"username": "deploy", "cron_jobs": [
            {"name": "duplicate", "command": "/bin/true", "minute": 0},
            {"name": "duplicate", "command": "/bin/false", "minute": 5},
        ]}, "Duplicate cron job name"),
    ],
)
def test_cron_task_rejects_invalid_configuration(
    pyinfra_task_harness, config, error,
):
    with pytest.raises(ValueError, match=error):
        pyinfra_task_harness.load("cron.py", config)



def test_caddy_resolves_unpinned_versions_in_one_read(pyinfra_task_harness):
    """Pinned releases skip discovery and unavailable tags share one fallback read."""
    module = pyinfra_task_harness.load("caddy.py")
    requested = []
    fallback = []

    def get_fact(fact, command, **kwargs):
        assert fact.__name__ == "Command" and kwargs == {"_sudo": False}
        if command.startswith("python3 -c"):
            urls = json.loads(shlex.split(command)[3])
            requested.append(set(urls))
            return json.dumps({"version": "v2.12.0", "sablier_plugin": "v2.12.0-rc.1"})
        if command.startswith("cat ") and "/.docker/caddy/build/Dockerfile" in command:
            fallback.append(command)
            return (
                "FROM caddy:2.11.2-builder\n"
                "RUN xcaddy build --with plugin/sablier-caddy-plugin@v1.0.2\n"
                "RUN curl -f https://example.test/dehydrated/v0.7.2/dehydrated\n"
            )
        raise AssertionError("Unexpected Caddy release fact")

    pyinfra_task_harness.host.get_fact = get_fact
    pinned = {"version": "2.11.2", "sablier_plugin": "v1.0.2", "dehydrated": "0.7.2"}
    assert module.resolve_caddy_versions(pinned) == pinned
    with pytest.raises(ValueError, match="caddy_versions.version"):
        module.resolve_caddy_versions({"version": ""})
    assert not requested and not fallback
    assert module.resolve_caddy_versions({"version": "2.11.2"}) == pinned
    assert requested == [{"sablier_plugin", "dehydrated"}]
    assert len(fallback) == 1
    assert module.resolve_caddy_versions({}) == {**pinned, "version": "2.12.0"}


def test_caddy_requires_stable_release_evidence_on_fresh_install(pyinfra_task_harness):
    module = pyinfra_task_harness.load("caddy.py")

    def get_fact(fact, command, **kwargs):
        assert fact.__name__ == "Command" and kwargs == {"_sudo": False}
        if command.startswith("python3 -c"):
            assert set(json.loads(shlex.split(command)[3])) == {"version"}
            return '{"version": "v2.12.0-rc.1"}'
        if command.startswith("cat ") and "/.docker/caddy/build/Dockerfile" in command:
            return []
        raise AssertionError("Unexpected Caddy release fact")

    pyinfra_task_harness.host.get_fact = get_fact
    with pytest.raises(ValueError, match="Unable to resolve stable release for caddy_versions.version"):
        module.resolve_caddy_versions({"sablier_plugin": "v1.0.2", "dehydrated": "0.7.2"})


def test_caddy_release_probe_runs_lookups_concurrently(pyinfra_task_harness, tmp_path, monkeypatch, capsys):
    module = pyinfra_task_harness.load("caddy.py")
    probe = tmp_path / "caddy-release-probe.py"
    probe.write_text(module._RELEASE_LOOKUP, encoding="utf-8")  # pylint: disable=protected-access
    urls = {key: f"https://releases.example.test/{key}" for key in ("version", "sablier_plugin", "dehydrated")}
    monkeypatch.setattr(sys, "argv", [str(probe), json.dumps(urls)])
    started = Barrier(len(urls), timeout=3)

    def open_release(request, timeout):
        assert timeout == 10
        assert request.full_url in urls.values()
        started.wait()
        if request.full_url == urls["dehydrated"]:
            raise OSError("test registry unavailable")
        return StringIO('{"tag_name": "v1.2.3"}')

    monkeypatch.setattr(urllib.request, "urlopen", open_release)
    runpy.run_path(str(probe))
    assert json.loads(capsys.readouterr().out) == {
        "version": "v1.2.3", "sablier_plugin": "v1.2.3", "dehydrated": None,
    }


@pytest.mark.parametrize("config, expected", [
    ({}, "docker.io/benkl/firefly-iii-fints-importer:latest"),
    ({"fints_image": "example.com/fints:patched"}, "example.com/fints:patched"),
    ({"fints_bank_sync": "effective"}, "docker.io/benkl/firefly-iii-fints-importer:latest"),
    ({"import_pending_transactions": True, "fints_reconcile_balance": True, "fints_auto_adjust_balance": True},
     "docker.io/benkl/firefly-iii-fints-importer:latest"),
])
def test_firefly_fints_image(pyinfra_task_harness, monkeypatch, config, expected):
    """Preserve the default importer image and pass explicit overrides to Compose."""
    calls = []
    docker_module = types.ModuleType("tasks.docker")
    docker_module.ensure_numeric_directory = lambda *args: None
    docker_module.deploy_docker_service = lambda **kwargs: calls.append(kwargs)
    monkeypatch.setitem(sys.modules, "tasks.docker", docker_module)
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {"docker": {"firefly-iii": {
        "database_password": "test-db",
        "mysql_root_password": "test-root",
        "app_key": "test-key",
        "cron_token": "a" * 32,
    }}})
    pyinfra_task_harness.load("docker/firefly-iii.py", {"docker": {"firefly-iii": config}})
    assert calls[0]["fints_image"] == expected
    assert not {"import_pending_transactions", "fints_reconcile_balance", "fints_auto_adjust_balance"} & calls[0].keys()
    template = (ROOT / "templates/docker/firefly-iii/docker-compose.yml.j2").read_text(
        encoding="utf-8"
    )
    assert "image: {{ fints_image }}" in template
    assert calls[0]["fints_bank_sync"] == config.get("fints_bank_sync", "off")
    assert "PYINFRA_FINTS_BANK_SYNC" in template
    assert not any(key in template for key in ("PYINFRA_FINTS_AUTO_ADJUST_BALANCE",
                                                "PYINFRA_FINTS_RECONCILE_BALANCE",
                                                "PYINFRA_FINTS_IMPORT_PENDING"))
    assert "{{ homedir }}/.docker/firefly-iii/fints:/data/configurations" in template


@pytest.mark.parametrize("config, scheduled", [({}, True), ({"fints_patch_tan": False}, False)])
def test_firefly_tan_patch_guard(pyinfra_task_harness, monkeypatch, config, scheduled):
    """Patch only known vulnerable source and allow disabling the workaround."""
    docker_module = types.ModuleType("tasks.docker")
    docker_module.ensure_numeric_directory = lambda *args: None
    docker_module.deploy_docker_service = lambda **kwargs: None
    monkeypatch.setitem(sys.modules, "tasks.docker", docker_module)
    monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {"docker": {"firefly-iii": {
        "database_password": "test-db", "mysql_root_password": "test-root",
        "app_key": "test-key", "cron_token": "a" * 32,
    }}})
    pyinfra_task_harness.load("docker/firefly-iii.py", {"docker": {"firefly-iii": config}})
    operations = [kwargs for _, _, kwargs in pyinfra_task_harness.calls
                  if kwargs.get("name") == "Apply upstream FinTS TAN polling fix"]
    assert bool(operations) is scheduled
    assert not any(kwargs.get("name") == "Apply Firefly reconciliation API compatibility fixes"
                   for _, _, kwargs in pyinfra_task_harness.calls)
    if scheduled:
        for status in ("unchanged", "", "needed"):
            pyinfra_task_harness.host.get_fact = lambda *args, **kwargs: status  # pylint: disable=cell-var-from-loop
            assert operations[0]["_if"]() is (status == "needed")


def test_fints_patch_exact_match_and_idempotency():
    """Do not edit unknown, duplicated, or already fixed source blocks."""
    helper = runpy.run_path(str(ROOT / "files/docker/firefly-iii/patch-fints-tan.py"))
    old, new, replace = (helper[key] for key in ("OLD", "NEW", "replacement"))
    assert replace(old) == new
    assert replace(new) == new
    assert replace(old + old) == old + old
    assert replace("unknown upstream source") == "unknown upstream source"


def test_docker_registry_digest_check_is_read_only(pyinfra_task_harness):
    """Only a positive missing/stale image result schedules an image pull."""
    module = pyinfra_task_harness.load("docker.py", {"docker": {}})
    commands = []
    def get_fact(_fact, command="", **_kwargs):
        commands.append(command)
        return "needed"
    pyinfra_task_harness.host.get_fact = get_fact
    assert module.docker_images_need_pull(pyinfra_task_harness.host, "docker compose") is True
    assert "imagetools inspect" in commands[-1]
    assert "RepoDigests" in commands[-1]
    assert "docker pull" not in commands[-1]
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: "current"
    assert module.docker_images_need_pull(pyinfra_task_harness.host, "docker compose") is False
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: ""
    assert module.docker_images_need_pull(pyinfra_task_harness.host, "docker compose") is False


def test_docker_container_image_drift_checks_stopped_containers(pyinfra_task_harness):
    """Image reconciliation must not mistake a deliberately paused container for drift."""
    module = pyinfra_task_harness.load("docker.py", {"docker": {}})
    commands = []
    def get_fact(_fact, command="", **_kwargs):
        commands.append(command)
        return "drift"
    pyinfra_task_harness.host.get_fact = get_fact
    assert module.compose_container_images_match(pyinfra_task_harness.host, "docker compose") is False
    assert "ps -a -q" in commands[-1]
    assert ".State.Running" not in commands[-1]
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: "match"
    assert module.compose_container_images_match(pyinfra_task_harness.host, "docker compose") is True
