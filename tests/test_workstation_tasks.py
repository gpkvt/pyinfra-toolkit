"""Unit tests for workstation task selection and validation."""

import base64
import json
import os
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest


def test_disabled_feature_does_not_schedule_operations(task_environment):
    calls, load = task_environment
    load("storage", {"enabled": False})

    assert calls["apt"] == []


def test_hardware_installs_amd_microcode(task_environment):
    calls, load = task_environment
    load("hardware", {"enabled": True, "cpu_vendor": "amd"})

    assert calls["apt"][0]["packages"] == ["fwupd", "amd64-microcode"]


def test_hardware_installs_intel_microcode(task_environment):
    calls, load = task_environment
    load("hardware", {"enabled": True, "cpu_vendor": "intel"})

    assert calls["apt"][0]["packages"] == ["fwupd", "intel-microcode"]


def test_hardware_rejects_unknown_cpu_vendor(task_environment):
    _calls, load = task_environment

    with pytest.raises(ValueError, match="cpu_vendor"):
        load("hardware", {"enabled": True, "cpu_vendor": "arm"})


@pytest.mark.parametrize(
    ("manager", "expected_package", "conflicting_package"),
    [
        ("tlp", "tlp", "power-profiles-daemon"),
        ("power-profiles-daemon", "power-profiles-daemon", "tlp"),
    ],
)
def test_power_installs_selected_manager_and_removes_alternative(
    task_environment, manager, expected_package, conflicting_package
):
    calls, load = task_environment
    load("power", {"enabled": True, "manager": manager})

    assert calls["apt"][0]["packages"] == [expected_package]
    assert calls["apt"][1]["packages"] == [conflicting_package]
    assert calls["apt"][1]["present"] is False
    assert calls["server"][0]["service"] == manager


def test_power_rejects_unknown_manager(task_environment):
    _calls, load = task_environment

    with pytest.raises(ValueError, match="power.manager"):
        load("power", {"enabled": True, "manager": "unknown"})


def test_desktop_uses_default_packages(task_environment):
    calls, load = task_environment
    load("desktop", {"enabled": True})

    assert calls["apt"][0]["packages"] == [
        "xdg-utils", "xdg-user-dirs", "xdg-user-dirs-gtk",
    ]


def test_desktop_accepts_custom_packages(task_environment):
    calls, load = task_environment
    load("desktop", {"enabled": True, "packages": ["my-desktop-tool"]})

    assert calls["apt"][0]["packages"] == ["my-desktop-tool"]


@pytest.mark.parametrize("packages", ["not-a-list", ["", "valid"], [1]])
def test_desktop_rejects_invalid_package_configuration(task_environment, packages):
    _calls, load = task_environment

    with pytest.raises(ValueError, match="desktop.packages"):
        load("desktop", {"enabled": True, "packages": packages})


def test_peripherals_do_nothing_when_neither_option_is_enabled(task_environment):
    calls, load = task_environment
    load("peripherals", {"enabled": True, "printing": False, "scanning": False})

    assert calls["apt"] == []
    assert calls["server"] == []


def test_peripherals_install_and_enable_printing(task_environment):
    calls, load = task_environment
    load("peripherals", {"enabled": True, "printing": True, "scanning": False})

    assert calls["apt"][0]["packages"] == [
        "cups", "cups-client", "system-config-printer",
    ]
    assert calls["server"][0]["service"] == "cups"
    assert calls["server"][0]["enabled"] is True


def test_peripherals_install_scanning_without_printing_service(task_environment):
    calls, load = task_environment
    load("peripherals", {"enabled": True, "printing": False, "scanning": True})

    assert calls["apt"][0]["packages"] == ["sane-utils", "simple-scan"]
    assert calls["server"] == []


@pytest.mark.parametrize("status", ["needed", "current", "mismatch", "unmanaged", "invalid"])
def test_backup_installs_tools_and_deploys_config(pyinfra_task_harness, monkeypatch, status):
    harness = pyinfra_task_harness
    password = "synthetic-borgmatic-private-821"
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"backup_secrets": {"borgmatic_passphrase": password}})
    def inspect(command, **kwargs):
        assert shlex.split(command)[3:] == ["status", "/etc/borgmatic/config.yaml"]
        assert password not in command and not kwargs["print_input"] and not kwargs["print_output"]
        assert password in json.loads(kwargs["_stdin"])["desired"]
        return True, SimpleNamespace(stdout=status)
    harness.host.run_shell_command = inspect
    data = {"homedir": "/home/tester", "backup": {"enabled": True}}
    if status not in ("needed", "current"):
        with pytest.raises(ValueError) as error:
            harness.load("workstation/backup.py", data)
        assert password not in str(error.value)
        assert not harness.calls
        return
    harness.load("workstation/backup.py", data)
    assert [entry["packages"] for namespace, name, entry in harness.calls
            if (namespace, name) == ("apt", "packages")] == [["restic", "borgbackup", "rsync", "borgmatic"]]
    operations = [entry for namespace, name, entry in harness.calls if (namespace, name) == ("server", "shell")]
    if status == "needed":
        assert operations[0]["_if"]()
        assert password not in repr(operations[0]["commands"])
        assert password in operations[0]["_stdin"]
    else:
        assert not operations


def test_borgmatic_requires_vault_before_operations(pyinfra_task_harness):
    with pytest.raises(ValueError, match="backup_secrets.borgmatic_passphrase"):
        pyinfra_task_harness.load("workstation/backup.py", {"backup": {"enabled": True}})
    assert not pyinfra_task_harness.calls


def test_storage_installs_health_tools(task_environment):
    calls, load = task_environment
    load("storage", {"enabled": True})

    assert calls["apt"][0]["packages"] == ["smartmontools", "nvme-cli"]


def test_maintenance_installs_utilities_without_scheduling_reboots(task_environment):
    calls, load = task_environment
    load("maintenance", {"enabled": True})

    assert calls["apt"][0]["packages"] == [
        "needrestart", "debian-goodies", "apt-file",
    ]
    assert calls["server"] == []



def _limusic_release_payload():
    release = {
        "tag_name": "v1.3.0",
        "assets": [{
            "name": "limusic_1.3.0_amd64.AppImage",
            "digest": "sha256:" + "0" * 64,
            "browser_download_url": "https://example.invalid/limusic.AppImage",
        }],
    }
    return base64.b64encode(json.dumps(release).encode()).decode()

def test_limusic_does_not_schedule_operations_when_disabled(task_environment):
    calls, load = task_environment
    load("limusic", {"enabled": False})

    assert calls["apt"] == []
    assert calls["files"] == []
    assert calls["server"] == []


def test_limusic_installs_release_icon_and_cosmic_launcher(pyinfra_task_harness):
    pyinfra_task_harness.host.get_fact = (
        lambda _fact, command, **_kwargs: _limusic_release_payload()
        if "api.github.com/repos/SimoHypers/limusic/releases/latest" in command
        else ""
    )
    pyinfra_task_harness.load("workstation/limusic.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "limusic": {"enabled": True},
    })

    operations = pyinfra_task_harness.calls
    install = next(
        kwargs for namespace, name, kwargs in operations
        if namespace == "server" and name == "shell"
        and kwargs["name"] == "Install Limusic AppImage v1.3.0"
    )
    assert install["_sudo"] is True
    assert install["_sudo_user"] == "tester"
    assert install["_if"]() is True
    assert "sha256" in install["commands"][0]
    assert "src-tauri/icons/128x128.png" in install["commands"][0]
    assert "src-tauri/icons/icon.png" not in install["commands"][0]
    assert install["commands"][0].index("128x128.png") < install["commands"][0].index(
        'os.replace(temporary, appimage)'
    )

    launcher = next(
        kwargs for namespace, name, kwargs in operations
        if namespace == "files" and name == "put"
        and kwargs["name"] == "Create Limusic COSMIC desktop launcher"
    )
    desktop = launcher["src"].getvalue()
    assert launcher["dest"] == "/home/tester/.local/share/applications/limusic.desktop"
    assert 'Exec="/home/tester/.local/opt/limusic/limusic.AppImage" %U' in desktop
    assert "Icon=/home/tester/.local/share/icons/limusic.png" in desktop
    assert "Categories=AudioVideo;Audio;Player;" in desktop
    assert launcher["mode"] == "0644"


def test_limusic_icon_download_failure_preserves_existing_installation(
    pyinfra_task_harness, monkeypatch, tmp_path,
):
    harness = pyinfra_task_harness
    harness.host.get_fact = (
        lambda _fact, command, **_kwargs: _limusic_release_payload()
        if "api.github.com/repos/SimoHypers/limusic/releases/latest" in command
        else ""
    )
    harness.load("workstation/limusic.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "limusic": {"enabled": True},
    })
    operation = next(
        kwargs for namespace, name, kwargs in harness.calls
        if namespace == "server" and name == "shell"
        and kwargs["name"] == "Install Limusic AppImage v1.3.0"
    )
    command = shlex.split(operation["commands"][0])
    appimage = tmp_path / "limusic.AppImage"
    icon = tmp_path / "limusic.png"
    version = tmp_path / ".release"
    appimage.write_bytes(b"existing-appimage")
    icon.write_bytes(b"existing-icon")
    version.write_text("v1.2.0\n", encoding="utf-8")

    requested = []

    def missing_icon(request, **kwargs):
        assert kwargs["timeout"] == 30
        requested.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", missing_icon)
    monkeypatch.setattr(
        sys, "argv",
        ["-c", *command[3:5], str(appimage), str(icon), str(version)],
    )
    with pytest.raises(urllib.error.HTTPError):
        exec(  # pylint: disable=exec-used
            compile(command[2], "<limusic-installer>", "exec"),
            {"__name__": "__main__"},
        )

    assert requested == [
        "https://raw.githubusercontent.com/SimoHypers/limusic/v1.3.0/"
        "src-tauri/icons/128x128.png"
    ]
    assert appimage.read_bytes() == b"existing-appimage"
    assert icon.read_bytes() == b"existing-icon"
    assert version.read_text(encoding="utf-8") == "v1.2.0\n"


def test_limusic_skips_appimage_download_when_release_is_current(pyinfra_task_harness):
    pyinfra_task_harness.host.get_fact = (
        lambda _fact, command, **_kwargs: _limusic_release_payload()
        if "api.github.com/repos/SimoHypers/limusic/releases/latest" in command
        else "v1.3.0"
    )
    pyinfra_task_harness.load("workstation/limusic.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "limusic": {"enabled": True},
    })

    assert not any(
        namespace == "server" and name == "shell"
        and kwargs["name"].startswith("Install Limusic AppImage")
        for namespace, name, kwargs in pyinfra_task_harness.calls
    )
    assert any(
        namespace == "files" and name == "put"
        and kwargs["name"] == "Create Limusic COSMIC desktop launcher"
        for namespace, name, kwargs in pyinfra_task_harness.calls
    )

def test_limusic_skips_operations_when_release_metadata_is_invalid(
    pyinfra_task_harness,
):
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: "not-valid-json"

    pyinfra_task_harness.load("workstation/limusic.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "limusic": {"enabled": True},
    })

    assert pyinfra_task_harness.calls == []


def test_limusic_skips_operations_when_github_api_is_rate_limited(
    pyinfra_task_harness,
):
    pyinfra_task_harness.host.get_fact = lambda *_args, **_kwargs: ""

    pyinfra_task_harness.load("workstation/limusic.py", {
        "username": "tester",
        "usergroup": "tester",
        "homedir": "/home/tester",
        "limusic": {"enabled": True},
    })

    assert pyinfra_task_harness.calls == []


@pytest.mark.parametrize("output, expected", [
    ("Package 'power-profiles-daemon' is not installed, so not removed\n"
     "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.", False),
    ("Remv power-profiles-daemon [0.21]\n"
     "0 upgraded, 0 newly installed, 1 to remove and 0 not upgraded.", True),
])
def test_power_removal_checks_current_apt_state(pyinfra_task_harness, output, expected):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    command = ("LC_ALL=C apt-get -s -o Dir::Cache::pkgcache= "
               "-o Dir::Cache::srcpkgcache= remove -- power-profiles-daemon")
    harness.explicit_facts[("Command", command)] = output
    harness.load("workstation/power.py", {"power": {"enabled": True, "manager": "tlp"}})
    removal = next(kwargs for namespace, name, kwargs in harness.calls
                   if (namespace, name) == ("apt", "packages") and not kwargs["present"])
    assert not harness.fact_requests
    assert removal["_if"]() is expected
    assert harness.fact_requests == [("Command", command)]


@pytest.mark.parametrize("target, repository, packages", [
    ("local", "/mnt/backup/repo", ["restic"]),
    ("protondrive", "rclone:protondrive:Backups/test", ["restic"]),
    ("rclone", "rclone:remote:repo", ["restic"]),
])
def test_restic_deploys_config_only(pyinfra_task_harness, target, repository, packages):
    harness = pyinfra_task_harness
    config = {"enabled": True, "backend": "restic", "target": target,
              "repository": repository, "sources": ["/home/tester"],
              "exclude": ["**/.cache", "some space", "*.tmp"], "install_rclone": False}
    harness.enable_strict_facts()
    harness.host.run_shell_command = existing_restic_password
    harness.load("workstation/backup.py", {"username": "tester", "usergroup": "tester",
                 "homedir": "/home/tester", "backup": config})
    assert not harness.fact_requests
    assert [kwargs["packages"] for namespace, name, kwargs in harness.calls
            if (namespace, name) == ("apt", "packages")] == [packages]
    uploads = {kwargs["dest"]: kwargs for namespace, name, kwargs in harness.calls
               if (namespace, name) == ("files", "put")}
    prefix = "/home/tester/.config/pyinfra-restic/"
    assert set(uploads) == {prefix + "exclude.txt", prefix + "run"}
    assert uploads[prefix + "exclude.txt"]["src"].getvalue().splitlines() == [
        "**/.cache", "some space", "*.tmp", prefix.rstrip("/"), "/home/tester/.config/rclone"]
    assert uploads[prefix + "exclude.txt"]["mode"] == "0600"
    assert uploads[prefix + "run"]["mode"] == "0700"
    assert all(item["user"] == "tester" for item in uploads.values())
    assert all(namespace in {"apt", "files"} for namespace, _, _ in harness.calls)


@pytest.mark.parametrize("settings", [
    {"backend": "unknown"},
    {"repository": "rclone:remote:"},
    {"repository": "/home/tester/repo", "target": "local"},
    {"sources": []},
    {"exclude": ["bad\npattern"]},
    {"rclone_program": "relative"},
    {"exclude_caches": "yes"},
    {"compression": "zstd"},
    {"keep_daily": -1},
    {"keep_weekly": True},
    {"check_frequency": "tomorrow"},
    {"read_data_frequency": False},
])
def test_restic_rejects_invalid_configuration_before_changes(pyinfra_task_harness, settings):
    config = {"enabled": True, "backend": "restic", "target": "protondrive",
              "repository": "rclone:protondrive:repo", **settings}
    with pytest.raises(ValueError):
        pyinfra_task_harness.load("workstation/backup.py", {"username": "tester",
            "usergroup": "tester", "homedir": "/home/tester", "backup": config})
    assert not pyinfra_task_harness.calls


def test_restic_upstream_rclone_version_guard(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    lookup = "curl -fsSL --max-time 20 https://downloads.rclone.org/version.txt"
    installed = " /usr/local/bin/rclone version 2>/dev/null | head -n 1"
    harness.explicit_facts[("Command", lookup)] = "rclone v1.99.0"
    harness.explicit_facts[("Command", installed)] = "rclone v1.98.0"
    harness.host.run_shell_command = existing_restic_password
    harness.load("workstation/backup.py", {"username": "tester", "usergroup": "tester",
        "homedir": "/home/tester", "backup": {"enabled": True,
        "backend": "restic", "target": "protondrive", "repository": "rclone:protondrive:repo"}})
    operation = next(kwargs for namespace, name, kwargs in harness.calls
                     if (namespace, name) == ("server", "shell"))
    assert operation["_if"]()
    harness.explicit_facts[("Command", installed)] = "rclone v1.99.0"
    assert not operation["_if"]()


@pytest.fixture(name="restic_runner")
def fixture_restic_runner(pyinfra_task_harness, tmp_path):
    """Run the actual generated wrapper using a disposable fake Restic binary."""
    def create(**policy):
        home = tmp_path / "home"
        home.mkdir()
        directory = home / ".config/pyinfra-restic"
        directory.mkdir(parents=True)
        (directory / "password").write_text("synthetic-test-password\n", encoding="utf-8")
        config = {
            "enabled": True, "backend": "restic", "target": "local",
            "repository": str(tmp_path / "repo"), "sources": [str(home)],
            **policy,
        }
        pyinfra_task_harness.enable_strict_facts()
        pyinfra_task_harness.host.run_shell_command = existing_restic_password
        pyinfra_task_harness.load("workstation/backup.py", {
            "username": "tester", "usergroup": "tester", "homedir": str(home), "backup": config,
        })
        (directory / "exclude.txt").write_text("*.tmp\n", encoding="utf-8")
        script = next(kwargs["src"].getvalue()
                      for namespace, name, kwargs in pyinfra_task_harness.calls
                      if (namespace, name) == ("files", "put") and kwargs["dest"].endswith("/run"))
        log = tmp_path / "calls"
        fake = tmp_path / "restic"
        fake.write_text(
            "#!/bin/sh\nprintf '%s\\n' \"$@\" >> " + shlex.quote(str(log)) + "\n"
            'exit "${RESTIC_TEST_EXIT:-0}"\n', encoding="utf-8",
        )
        fake.chmod(0o700)
        wrapper = directory / "run"
        wrapper.write_text(script.replace("/usr/bin/restic", shlex.quote(str(fake))), encoding="utf-8")

        def run(*args, status=0):
            log.unlink(missing_ok=True)
            result = subprocess.run(
                ["sh", str(wrapper), *args], check=False, capture_output=True, text=True,
                env={**os.environ, "RESTIC_TEST_EXIT": str(status)}, timeout=10,
            )
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            return result, calls

        return run, directory, home
    return create


def test_restic_backup_and_retention_commands(restic_runner):
    run, directory, home = restic_runner()
    result, calls = run("backup", "--dry-run")
    assert calls[calls.index("--exclude-file") + 1] == str(directory / "exclude.txt")
    assert result.returncode == 0
    assert "--exclude-caches" in calls
    assert calls[calls.index("--compression") + 1] == "auto"
    assert calls[-2:] == ["--", str(home)]
    assert "--dry-run" in calls
    assert "forget" not in calls
    result, calls = run("forget", "--dry-run")
    assert result.returncode == 0
    for period, count in (("daily", "7"), ("weekly", "4"), ("monthly", "6"), ("yearly", "2")):
        assert calls[calls.index(f"--keep-{period}") + 1] == count
    assert calls[calls.index("--path") + 1] == str(home)
    assert "--host" in calls
    assert "--dry-run" in calls
    assert "--prune" not in calls
    result, calls = run("forget", "--prune")
    assert result.returncode != 0
    assert not calls
    result, calls = run("forget")
    assert result.returncode == 0
    assert "forget" in calls
    assert "--dry-run" not in calls


def test_restic_maintenance_records_only_success_and_skips_recent_checks(restic_runner):
    run, directory, _home = restic_runner()
    result, calls = run("maintenance", status=1)
    assert result.returncode != 0
    assert calls[-2:] == ["check", "--read-data"]
    state = next(directory.glob("checks-*"))
    assert not (state / "data").exists()
    assert not (state / "repository").exists()
    result, calls = run("maintenance")
    assert result.returncode == 0
    assert calls[-2:] == ["check", "--read-data"]
    assert (state / "data").is_file()
    assert (state / "repository").is_file()
    result, calls = run("maintenance")
    assert result.returncode == 0
    assert not calls
    os.utime(state / "repository", (1, 1))
    result, calls = run("maintenance")
    assert result.returncode == 0
    assert calls[-1] == "check"
    assert "--read-data" not in calls


def test_restic_disabled_policy(restic_runner):
    run, _directory, _home = restic_runner(
        exclude_caches=False, compression="off",
        keep_daily=0, keep_weekly=0, keep_monthly=0, keep_yearly=0,
        check_frequency=0, read_data_frequency=0,
    )
    result, calls = run("backup")
    assert result.returncode == 0
    assert "--exclude-caches" not in calls
    assert calls[calls.index("--compression") + 1] == "off"
    result, calls = run("forget")
    assert result.returncode != 0
    assert not calls
    result, calls = run("maintenance")
    assert result.returncode == 0
    assert not calls


def test_protondrive_vault_config_is_sent_only_via_stdin(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    keys = ("username", "password", "2fa", "mailbox_password", "client_uid",
            "client_access_token", "client_refresh_token", "client_salted_key_pass")
    values = {key: f"synthetic-private-{key}-771" for key in keys}
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"backup_secrets": {"protondrive": values}})
    config = {"enabled": True, "backend": "restic", "target": "protondrive",
              "repository": "rclone:custom:repo", "install_rclone": False, "configure_rclone": True}
    original = harness.host.get_fact

    def status(fact, command, **kwargs):
        assert fact.__name__ == "Command"
        assert shlex.split(command)[3:] == [
            "status", "/home/tester/.config/rclone/rclone.conf", "custom", "tester",
        ]
        assert kwargs["_sudo_user"] == "tester"
        return "needed"

    harness.host.get_fact = status
    harness.host.run_shell_command = existing_restic_password
    harness.load("workstation/backup.py", {"username": "tester", "usergroup": "tester",
        "homedir": "/home/tester", "backup": config})
    operation = next(kwargs for namespace, name, kwargs in harness.calls
                     if (namespace, name) == ("server", "shell"))
    assert operation["_sudo_user"] == "tester"
    assert operation["_if"]()
    assert operation["_stdin"].startswith("[custom]\ntype = protondrive\n")
    for key, value in values.items():
        assert f"{key} = {value}\n" in operation["_stdin"]
        assert value not in str(operation["commands"])
        assert all(value not in str(kwargs) for namespace, _, kwargs in harness.calls
                   if namespace != "server")
    harness.host.get_fact = original
    wrapper = next(kwargs["src"].getvalue() for namespace, name, kwargs in harness.calls
                   if (namespace, name) == ("files", "put") and kwargs["dest"].endswith("/run"))
    assert "export RCLONE_CONFIG=/home/tester/.config/rclone/rclone.conf" in wrapper


def test_protondrive_missing_vault_fails_before_operations(pyinfra_task_harness):
    with pytest.raises(ValueError, match="secrets.backup_secrets.protondrive"):
        pyinfra_task_harness.load("workstation/backup.py", {
            "username": "tester", "usergroup": "tester", "homedir": "/home/tester",
            "backup": {"enabled": True, "backend": "restic", "target": "protondrive",
                       "repository": "rclone:custom:repo", "configure_rclone": True},
        })
    assert not pyinfra_task_harness.calls


@pytest.mark.parametrize("status", ["needed", "current", "mismatch", "invalid"])
def test_restic_vault_password_provisioning(pyinfra_task_harness, monkeypatch, status):
    harness = pyinfra_task_harness
    password = "synthetic-password-never-log-9517"
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"backup_secrets": {"restic_password": password}})

    def inspect(command, **kwargs):
        assert shlex.split(command)[3:] == [
            "status", "/home/tester/.config/pyinfra-restic/password", "tester",
        ]
        assert kwargs["_stdin"] == password + "\n"
        assert kwargs["_sudo_user"] == "tester"
        assert password not in command
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout=status)

    harness.host.run_shell_command = inspect
    data = {"username": "tester", "usergroup": "tester", "homedir": "/home/tester",
            "backup": {"enabled": True, "backend": "restic", "target": "local",
                       "repository": "/mnt/backup/repo"}}
    if status in ("mismatch", "invalid"):
        with pytest.raises(ValueError) as error:
            harness.load("workstation/backup.py", data)
        assert password not in str(error.value)
        assert not harness.calls
        return
    harness.load("workstation/backup.py", data)
    operations = [kwargs for namespace, name, kwargs in harness.calls
                  if (namespace, name) == ("server", "shell")]
    if status == "current":
        assert not operations
    else:
        assert len(operations) == 1
        assert operations[0]["_stdin"] == password + "\n"
        assert operations[0]["_if"]()
        assert password not in str(operations[0]["commands"])


def existing_restic_password(command, **kwargs):
    """Explicit fixture for an already provisioned manual password."""
    assert shlex.split(command)[3] == "manual-status"
    assert kwargs["_stdin"] is None
    return True, SimpleNamespace(stdout="current")


def test_restic_requires_password_when_vault_and_file_are_absent(pyinfra_task_harness):
    harness = pyinfra_task_harness

    def missing(command, **kwargs):
        assert shlex.split(command)[3] == "manual-status"
        assert kwargs["_stdin"] is None
        return True, SimpleNamespace(stdout="missing")

    harness.host.run_shell_command = missing
    with pytest.raises(ValueError, match="Restic password missing"):
        harness.load("workstation/backup.py", {
            "username": "tester", "usergroup": "tester", "homedir": "/home/tester",
            "backup": {"enabled": True, "backend": "restic", "target": "local",
                       "repository": "/mnt/backup/repo"},
        })
    assert not harness.calls


def test_restic_missing_exclusions_refuses_backup(restic_runner):
    run, directory, _home = restic_runner()
    (directory / "exclude.txt").unlink()
    result, calls = run("backup")
    assert result.returncode != 0
    assert "exclusion file missing" in result.stderr
    assert not calls
