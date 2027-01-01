"""Keep CI coverage inventory synchronized with every task and utility."""

import ast
import base64
import json
import shutil
import subprocess
import shlex
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from conftest import cron_state
from helpers import github_repositories


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / ".github" / "ci" / "task_coverage.json"


def _discovered_files(directory, suffixes=None):
    paths = (ROOT / directory).rglob("*")
    return {
        path.relative_to(ROOT).as_posix()
        for path in paths
        if path.is_file()
        and (suffixes is None or path.suffix in suffixes)
        and "__pycache__" not in path.parts
    }


def test_every_task_and_utility_has_an_explicit_coverage_entry():
    coverage = json.loads(MANIFEST.read_text(encoding="utf-8"))

    discovered = _discovered_files("tasks", {".py"})
    discovered |= _discovered_files("files/scripts")
    discovered |= _discovered_files("scripts")
    discovered |= _discovered_files("helpers", {".py"})
    discovered |= _discovered_files("tests/fixtures", {".py"})

    missing = discovered - coverage.keys()
    stale = coverage.keys() - discovered

    assert not missing, f"Missing CI coverage entries: {sorted(missing)}"
    assert not stale, f"Stale CI coverage entries: {sorted(stale)}"


def test_coverage_entries_use_supported_execution_kinds():
    coverage = json.loads(MANIFEST.read_text(encoding="utf-8"))

    invalid = {
        path: kind
        for path, kind in coverage.items()
        if kind not in {"deployment", "dispatcher", "helper", "utility", "preflight"}
    }

    assert not invalid, f"Unsupported CI coverage kinds: {invalid}"
    assert coverage.get("helpers/homepage_config.py") == "helper"
    assert coverage.get("helpers/cosmic_config.py") == "helper"
    assert all(
        kind == "deployment"
        for path, kind in coverage.items()
        if path.startswith("tasks/")
        and path not in {
            "tasks/workstation/cosmic/deploy.py",
            "tasks/config_preflight.py",
            "tasks/docker_container.py",
            "tasks/server/firewall.py",
            "tasks/server/vpn.py",
        }
    )
    assert coverage.get("tasks/workstation/cosmic/deploy.py") == "dispatcher"
    assert coverage.get("tasks/docker_container.py") == "dispatcher"
    assert coverage.get("tasks/config_preflight.py") == "preflight"
    assert all(
        kind == "utility"
        for path, kind in coverage.items()
        if path.startswith(("files/scripts/", "scripts/"))
    )


def test_deployment_modules_and_dispatchers_import_pyinfra():
    coverage = json.loads(MANIFEST.read_text(encoding="utf-8"))

    for relative_path, kind in coverage.items():
        if kind not in {"deployment", "dispatcher"}:
            continue

        source = (ROOT / relative_path).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=relative_path)
        imports_pyinfra = any(
            isinstance(node, ast.Import)
            and any(alias.name == "pyinfra" or alias.name.startswith("pyinfra.")
                    for alias in node.names)
            or isinstance(node, ast.ImportFrom)
            and (node.module == "pyinfra" or (node.module or "").startswith("pyinfra."))
            for node in ast.walk(tree)
        )
        assert imports_pyinfra, (
            f"{relative_path} is classified as a deployment but does not "
            "import the pyinfra API"
        )


def test_python_utility_sources_compile():
    coverage = json.loads(MANIFEST.read_text(encoding="utf-8"))

    for relative_path, kind in coverage.items():
        if kind != "utility" or not relative_path.endswith(".py"):
            continue

        source = (ROOT / relative_path).read_text(encoding="utf-8")
        compile(source, relative_path, "exec")


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is unavailable")
def test_shell_utilities_pass_bash_syntax_validation():
    coverage = json.loads(MANIFEST.read_text(encoding="utf-8"))

    for relative_path, kind in coverage.items():
        if kind != "utility" or relative_path.endswith(".py"):
            continue

        result = subprocess.run(
            ["bash", "-n", str(ROOT / relative_path)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"{relative_path} failed bash -n:\\n{result.stderr}"
        )



def test_dispatchers_include_child_task_modules():
    coverage = json.loads(MANIFEST.read_text(encoding="utf-8"))

    for relative_path, kind in coverage.items():
        if kind != "dispatcher":
            continue

        tree = ast.parse(
            (ROOT / relative_path).read_text(encoding="utf-8"),
            filename=relative_path,
        )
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
        assert includes, f"{relative_path} does not include any child tasks"



def _docker_task_fixture(service):
    """Provide deterministic host config and synthetic vault values for Docker task coverage."""
    docker_config = {service: {"enabled": True}}
    if service == "docker_container":
        docker_config = {"ci-smoke": {"app_services": ["smoke"]}}
    if service == "miniflux":
        docker_config[service] = {"postgres_version": 12}
    if service == "minio":
        docker_config[service] = {"image": "quay.io/minio/minio:test", "api_port": 9000, "console_port": 9001}
    if service == "huginn":
        docker_config[service] = {"domain": "huginn.example.com"}
    if service == "mdmesh":
        docker_config[service] = {"version": "0.5.0", "domain": "mdm.example.com"}
    if service == "ci-smoke":
        docker_config[service] = {"image": "alpine:3.21", "app_services": ["smoke"]}
    secrets_data = {
        "docker": {
            "appflowy": {
                "postgres_password": "a" * 40,
                "admin_password": "b" * 40,
                "jwt_secret": "c" * 40,
                "minio_access_key": "d" * 20,
                "minio_secret_key": "e" * 40,
            },
            "firefly-iii": {
                "database_password": "ci-database",
                "mysql_root_password": "ci-mysql-root",
                "app_key": "base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
                "cron_token": "f" * 32,
            },
            "linkwarden": {
                "postgres_password": "ci-linkwarden-db",
                "nextauth_secret": "ci-linkwarden-nextauth",
                "meili_master_key": "ci-linkwarden-meili",
            },
            "huginn": {
                "postgres_password": "a" * 32,
                "app_secret_token": "b" * 64,
                "seed_password": "c" * 32,
                "invitation_code": "d" * 32,
            },
            "miniflux": {
                "postgres_password": "ci-miniflux-db",
                "admin_username": "ci-admin",
                "admin_password": "ci-miniflux-admin",
            },
            "minio": {"root_user": "ci-minio-admin", "root_password": "ci-minio-password-long"},
            "mdmesh": {
                "database_password": "m" * 40,
                "hash_secret": "h" * 40,
                "admin_password": "a" * 40,
            },
            "nextcloud": {
                "postgres_password": "ci-nextcloud-db",
                "admin_user": "ci-admin",
                "admin_password": "ci-nextcloud-admin",
                "onlyoffice_jwt_secret": "ci-nextcloud-jwt",
            },
            "paperless": {
                "postgres_password": "ci-postgres",
                "secret_key": "ci-paperless-secret",
            },
            "snipe-it": {
                "database_password": "ci-database",
                "mysql_root_password": "ci-mysql-root",
                "app_key": "base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            },
            "timetagger": {"credentials": "ci:$2a$08$fake-hash"},
            "grafana": {"admin_password": "ci-grafana-admin-password-123"},
            "redis": {"password": "ci_redis_password_long_enough_123"},
            "rabbitmq": {"username": "ciworker", "password": "ci-rabbitmq-password-123"},
            "icinga": {
                "web_admin_password": "ci-icinga-web-admin-password",
                "database_password": "ci-icinga-database-password",
                "database_root_password": "ci-icinga-root-database-password",
            },
            "mosquitto": {"username": "ci_mqtt", "password": "ci-mqtt-password-long-enough-123"},
        }
    }
    return {"docker": docker_config, "secrets": secrets_data}


@pytest.mark.parametrize(
    "relative_path",
    [
        path
        for path, kind in json.loads(MANIFEST.read_text(encoding="utf-8")).items()
        if kind in {"deployment", "dispatcher"}
    ],
)
def test_every_task_module_evaluates_in_a_pyinfra_context(
    pyinfra_task_harness, monkeypatch, relative_path
):  # pylint: disable=R0912,R0915
    """Evaluate every deployable module, including nested service tasks."""
    calls_before = len(pyinfra_task_harness.calls)
    includes_before = len(pyinfra_task_harness.included)
    if relative_path.startswith(("tasks/docker/", "tests/fixtures/")):
        docker_fixture = _docker_task_fixture(Path(relative_path).stem)
        monkeypatch.delitem(sys.modules, "tasks.docker", raising=False)
        monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", docker_fixture["secrets"], raising=False)
        pyinfra_task_harness.load(
            relative_path.removeprefix("tasks/") if relative_path.startswith("tasks/") else "../" + relative_path,
            {
                "docker": docker_fixture["docker"],
                "docker_sablier": {"enabled": False},
                "docker_power_monitor": False,
            },
        )
    else:
        data = {}
        if relative_path == "tasks/fail2ban.py":
            data = {"fail2ban": {"enabled": True}}
        elif relative_path == "tasks/dropbear.py":
            data = {"dropbear": {"enabled": True, "authorized_keys": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 ci@test"]}}
        elif relative_path == "tasks/caddy.py":
            monkeypatch.delitem(sys.modules, "tasks.docker", raising=False)
            monkeypatch.setattr(
                pyinfra_task_harness.host, "toolkit_secrets",
                {"dehydrated": {"hetzner_api_token": "ci-dummy-token"}},
                raising=False,
            )
            data = {
                "caddy_config": {"ci.invalid": {"respond": "CI"}},
                "docker": {"ci-smoke": {"app_services": ["smoke"]}},
                "docker_sablier": {"enabled": False},
                "dehydrated_domains": [["ci.invalid"]],
                "username": "tester",
                "usergroup": "tester",
                "homedir": "/home/tester",
            }
        elif relative_path.startswith("tasks/workstation/cosmic/"):
            monkeypatch.delitem(sys.modules, "helpers.cosmic_config", raising=False)
            data = {
                "cosmic": {
                    "enabled": True,
                    "appearance": {"enabled": True},
                    "window_management": {"enabled": True, "autotile": False},
                    "input": {"enabled": True, "default": "()"},
                    "shortcuts": {"enabled": True, "ron": "{}"},
                    "dock": {"enabled": True},
                    "panel": {"enabled": True},
                    "workspaces": {"enabled": True, "ron": "[]"},
                    "config_files": {
                        "custom": {"src": "files", "dest": ".config/cosmic/custom"}
                    },
                },
                "username": "tester",
                "usergroup": "tester",
                "homedir": "/home/tester",
            }
        elif relative_path == "tasks/system.py":
            data = {"editor": "vi", "visual_editor": "vi"}

            def editor_status(command, **kwargs):
                assert shlex.split(command)[3:] == ["status", "/etc/environment"]
                assert json.loads(kwargs["_stdin"]) == {"EDITOR": "vi", "VISUAL": "vi"}
                assert kwargs["_sudo"] and not kwargs["print_input"] and not kwargs["print_output"]
                return True, SimpleNamespace(stdout="needed")

            monkeypatch.setattr(pyinfra_task_harness.host, "run_shell_command", editor_status)
        elif relative_path == "tasks/github_repositories.py":
            config = {"example/project": {}}
            data = {"github_repositories": config, "homedir": "/home/tester", "username": "tester"}
            source = (ROOT / "helpers/github_repositories.py").read_text(encoding="utf-8")
            command = github_repositories.target_command(source, "status", "/home/tester", "tester", config)
            pyinfra_task_harness.explicit_facts["Command", command] = json.dumps({"example/project": "missing"})
            pyinfra_task_harness.enable_strict_facts()
        elif relative_path == "tasks/server/deploy.py":
            data = {"server": {"enabled": True, "ssh": {"enabled": True}}}
        elif relative_path == "tasks/server/vpn.py":
            monkeypatch.setattr(
                pyinfra_task_harness.host, "toolkit_secrets",
                {"wireguard": {"wg0": {"privatekey": "synthetic-ci-key", "peers": []}}},
                raising=False,
            )
            data = {
                "server": {"enabled": True, "vpn": {"enabled": True}},
                "wireguard_config": {
                    "wg0": {"interface": {"Address": ["10.80.0.1/24"], "ListenPort": 51820}},
                },
            }
        elif relative_path == "tasks/zfs.py":
            pyinfra_task_harness.host.run_shell_command = lambda *_args, **_kwargs: cron_state()
            data = {"zfs": {"enabled": True}}
        elif relative_path == "tasks/cron.py":
            pyinfra_task_harness.host.run_shell_command = lambda *_args, **_kwargs: cron_state()
            data = {
                "username": "tester",
                "cron_jobs": [{
                    "name": "ci-coverage",
                    "command": "/usr/bin/true",
                    "minute": "0",
                    "hour": "0",
                }],
            }
        elif relative_path == "tasks/docker_container.py":
            data = {"docker": {"ci-smoke": {"app_services": ["smoke"]}}}
        elif relative_path == "tasks/proton.py":
            data = {
                "proton": {
                    "mail": True,
                    "bridge": False,
                    "vpn": False,
                    "pass": False,
                    "flatpak": False,
                    "drive_cli": True,
                    "drive_cli_version": "0.9.0",
                }
            }
        elif relative_path == "tasks/docker_sablier.py":
            data = {"docker_sablier": {"enabled": True, "version": "1.20.0"}}
        elif relative_path == "tasks/mpd.py":
            data = {"mpd": {"server": {"enabled": True}, "client": {"enabled": True}}}
        elif relative_path == "tasks/samba.py":
            data = {"samba": {"enabled": True, "allowed_networks": ["192.168.1.0/24"]}}
        elif relative_path == "tasks/hosts.py":
            data = {"hostnames": {"127.0.0.1": ["localhost"]}}
        elif relative_path == "tasks/ssh_keys.py":
            data = {
                "username": "tester",
                "usergroup": "tester",
                "ssh_authorized_keys": {
                    "tester": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestFixture ci"]
                },
            }
        elif relative_path == "tasks/sudo.py":
            data = {"sudoers_rules": ["tester ALL=(ALL) NOPASSWD: /usr/bin/true"]}
        elif relative_path == "tasks/vscodium.py":
            data = {
                "username": "tester",
                "vscodium": {"extensions": ["Vendor.Extension"]},
            }
        elif relative_path.startswith("tasks/workstation/"):
            feature = Path(relative_path).stem
            config = {"enabled": True}
            if feature == "peripherals":
                config["printing"] = True
            data = {feature: config}
            if feature == "backup":
                monkeypatch.setattr(pyinfra_task_harness.host, "toolkit_secrets", {"backup_secrets": {"borgmatic_passphrase": "synthetic-ci-borgmatic-secret"}})
                def borgmatic_status(command, **kwargs):
                    assert shlex.split(command)[3:] == ["status", "/etc/borgmatic/config.yaml"]
                    assert kwargs["_stdin"] and not kwargs["print_input"] and not kwargs["print_output"]
                    return True, SimpleNamespace(stdout="needed")
                monkeypatch.setattr(pyinfra_task_harness.host, "run_shell_command", borgmatic_status)
            if feature == "limusic":
                release = {
                    "tag_name": "v1.3.0",
                    "assets": [{
                        "name": "limusic_1.3.0_amd64.AppImage",
                        "digest": "sha256:" + "0" * 64,
                        "browser_download_url": (
                            "https://example.invalid/limusic.AppImage"
                        ),
                    }],
                }
                encoded_release = base64.b64encode(
                    json.dumps(release).encode()
                ).decode()
                pyinfra_task_harness.host.get_fact = (
                    lambda _fact, command, **_kwargs: encoded_release
                    if "api.github.com/repos/SimoHypers/limusic/releases/latest"
                    in command
                    else ""
                )
        pyinfra_task_harness.load(
            relative_path.removeprefix("tasks/") if relative_path.startswith("tasks/") else "../" + relative_path,
            data,
        )

    assert (
        len(pyinfra_task_harness.calls) > calls_before
        or len(pyinfra_task_harness.included) > includes_before
    ), f"{relative_path} scheduled no deployment operation or child task"


def test_cosmic_nested_file_alias_schedules_same_custom_sync(pyinfra_task_harness):
    mapping = {"panel": {"src": "files/panel", "dest": ".config/panel"}}
    data = {"cosmic": {"enabled": True, "cosmic_config_files": mapping},
            "homedir": "/home/tester", "username": "tester", "usergroup": "tester"}
    pyinfra_task_harness.load("workstation/cosmic/config_files.py", data)
    operations = [kwargs for module, operation, kwargs in pyinfra_task_harness.calls
                  if module == "files" and operation == "sync"]
    assert len(operations) == 1
    assert operations[0]["src"] == "files/panel"
    assert operations[0]["dest"] == "/home/tester/.config/panel"
