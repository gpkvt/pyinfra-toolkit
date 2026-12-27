"""Configure Borgmatic or Restic, including optional Restic schedules and sample restores."""

import builtins
from io import StringIO
from pathlib import Path
import re
import shlex

from jinja2 import StrictUndefined, Template
from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed

from common import command_output_text
from helpers import borgmatic_config
from helpers.backup_config import (ResticWrapperOptions, ScheduleOptions, freshness_policy,
                                   restic_policy, restic_settings, restic_wrapper as render_restic_wrapper,
                                   schedule_units, scheduled_policy)


def existing_schedule_file(path):
    """Require ownership evidence before managing an existing scheduler unit."""
    info = host.get_fact(File, path=path, _sudo=True)
    if info is None:
        return False
    if not isinstance(info, dict) or info.get("user") != "root":
        raise ValueError("Unsafe existing Restic scheduler unit")
    lines = host.get_fact(FileContents, path=path, _sudo=True)
    if not isinstance(lines, list) or not lines or lines[0] != "# Managed by pyinfra-toolkit":
        raise ValueError("Refusing to overwrite an unmanaged Restic scheduler unit")
    return True


def prepare_schedule(owner, directory, schedule, persistent, failure_unit=None):
    """Check all unit paths before any writes and preserve omitted timers."""
    if not schedule:
        return {}
    if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", owner):
        raise ValueError("Restic schedule requires a portable account name")
    plans = {}
    for action, calendar in sorted(schedule.items()):
        timer = f"pyinfra-restic-{owner}-{action}.timer"
        if calendar is False:
            if existing_schedule_file("/etc/systemd/system/" + timer):
                plans[timer] = None
            continue
        units = schedule_units(owner, directory, action, ScheduleOptions(calendar, persistent, failure_unit))
        for unit in units:
            existing_schedule_file("/etc/systemd/system/" + unit)
        plans[timer] = units
    return plans


def deploy_schedule(plans):
    """Install units and reload only on change; never directly start backup services."""
    results = {}
    for timer, units in plans.items():
        if units is None:
            continue
        results[timer] = [
            files.put(name=f"Configure Restic scheduled unit {unit}", src=StringIO(content),
                      dest="/etc/systemd/system/" + unit, user="root", group="root", mode="0644", _sudo=True)
            for unit, content in units.items()
        ]
    changes = [operation for items in results.values() for operation in items]
    if changes:
        systemd.daemon_reload(name="Reload Restic timer definitions", _if=any_changed(*changes), _sudo=True)
    for timer, units in plans.items():
        if units is None:
            systemd.service(name=f"Disable Restic timer {timer}", service=timer, running=False, enabled=False, _sudo=True)
        else:
            systemd.service(name=f"Enable Restic timer {timer}", service=timer, running=True, enabled=True, _sudo=True)
            systemd.service(name=f"Refresh changed Restic timer {timer}", service=timer, running=None, restarted=True,
                            _if=results[timer][-1].did_change, _sudo=True)


def restic_wrapper(args, directory, sources, policy, options=None):
    """Render the shared wrapper using the deployed freshness helper source."""
    options = ResticWrapperOptions() if options is None else options
    source = Path("helpers/restic_freshness.py").read_text(encoding="utf-8") if options.freshness_hours is not None else None
    wrapper_options = ResticWrapperOptions(options.samples, options.freshness_hours, source)
    return render_restic_wrapper(args, directory, sources, policy, wrapper_options)


PROTON_FIELDS = (
    "password", "2fa", "mailbox_password", "username", "client_uid",
    "client_access_token", "client_refresh_token", "client_salted_key_pass",
)


def protondrive_config(config, target, repository):
    """Render the eight vault-backed fields without accepting INI injection."""
    enabled = config.get("configure_rclone", False)
    if not isinstance(enabled, bool):
        raise ValueError("backup.configure_rclone must be a bool")
    if not enabled:
        return None
    if target != "protondrive":
        raise ValueError("backup.configure_rclone requires target protondrive")
    remote = repository.split(":", 2)[1]
    if remote == "DEFAULT":
        raise ValueError("Unsupported Proton Drive remote name")
    backup_secrets = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    values = backup_secrets.get("protondrive", {}) if isinstance(backup_secrets, dict) else {}
    for key in PROTON_FIELDS:
        value = values.get(key) if isinstance(values, dict) else None
        if (not isinstance(value, str) or value != value.strip()
                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                or (key in ("username", "password") and not value)):
            raise ValueError(f"Missing or invalid secrets.backup_secrets.protondrive.{key}")
    template = Path("templates/workstation/rclone.conf.j2").read_text(encoding="utf-8")
    return remote, Template(template, undefined=StrictUndefined, keep_trailing_newline=True).render(
        remote_name=remote, protondrive=values,
    )


def deploy_protondrive(remote_config, home, owner, group):
    """Inspect only status, then send the template over stdin with no content diff."""
    remote, payload = remote_config
    path = f"{home.rstrip('/')}/.config/rclone/rclone.conf"
    script = Path("helpers/rclone_config.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script, mode, path, remote, group])

    def needs_config():
        result = command_output_text(host.get_fact(
            Command, command("status"), _sudo=True, _sudo_user=owner,
        )).strip()
        if result not in ("needed", "current"):
            raise ValueError("Cannot safely inspect rclone configuration; inspect it privately")
        return result == "needed"

    if needs_config():
        server.shell(
            name="Seed private Proton Drive configuration",
            commands=[command("apply")], _stdin=payload, _sudo=True, _sudo_user=owner,
            _if=needs_config,
        )
    return path


def install_upstream_rclone(version):
    """Resolve the stable release read-only, then install only on version drift."""
    if version == "latest":
        version = command_output_text(host.get_fact(
            Command, "curl -fsSL --max-time 20 https://downloads.rclone.org/version.txt",
        )).strip().removeprefix("rclone ")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise ValueError("Unable to resolve stable upstream rclone version")
    installed = " /usr/local/bin/rclone version 2>/dev/null | head -n 1"
    if command_output_text(host.get_fact(Command, installed)).strip() == f"rclone {version}":
        return
    install = r'''
set -eu
case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    armv7l) arch=arm-v7 ;;
    i?86) arch=386 ;;
    *) echo "Unsupported rclone architecture" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
asset="rclone-$version-linux-$arch.zip"
base="https://downloads.rclone.org/$version"
curl -fsSL --max-time 180 "$base/$asset" -o "$asset"
curl -fsSL --max-time 30 "$base/SHA256SUMS" -o SHA256SUMS
grep -E "^[a-fA-F0-9]{64} [ *]$asset$" SHA256SUMS > selected
sha256sum -c selected
unzip -q "$asset" "rclone-$version-linux-$arch/rclone"
install -m 0755 "rclone-$version-linux-$arch/rclone" /usr/local/bin/rclone
'''
    server.shell(name=f"Install upstream rclone {version}",
                 commands=[f"version={shlex.quote(version)}\n" + install],
                 _sudo=True,
                 _if=lambda: command_output_text(host.get_fact(Command, installed)).strip() != f"rclone {version}")


def restic_password():
    """Read optional repository credentials exclusively from the vault."""
    values = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    if not isinstance(values, dict):
        raise ValueError("secrets.backup_secrets must be a mapping")
    if "restic_password" not in values:
        return None
    value = values["restic_password"]
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("Invalid secrets.backup_secrets.restic_password: expected a nonempty single-line string")
    return value + "\n"


def deploy_restic_password(payload, path, owner, group):
    """Use private stdin for comparison and creation, never a content diff."""
    script = Path("helpers/restic_password.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script,
                           f"manual-{mode}" if payload is None else mode, path, group])

    def needs_password():
        success, output = host.run_shell_command(
            command("status"), _sudo=True, _sudo_user=owner,
            _stdin=payload, print_input=False, print_output=False,
        )
        result = output.stdout.strip() if success else "invalid"
        if result == "missing":
            raise ValueError("Restic password missing; set backup_secrets.restic_password in the encrypted secrets "
                             "for this host and redeploy")
        if result == "mismatch":
            raise ValueError("Existing Restic password differs from secrets.backup_secrets.restic_password; verify privately")
        if result not in ("needed", "current"):
            raise ValueError("Cannot safely inspect Restic password file")
        return result == "needed"

    if needs_password():
        server.shell(
            name="Provision private Restic repository password",
            commands=[command("apply")], _stdin=payload, _sudo=True, _sudo_user=owner,
            _if=needs_password,
        )


def _restic_deployment_context(config):
    """Resolve validated Restic settings, ownership and generated schedule state."""
    home = host.data.get("homedir")
    target, repository, sources, exclude, program, install_rclone, version = restic_settings(config, home)
    policy = restic_policy(config)
    password_payload = restic_password()
    remote_config = protondrive_config(config, target, repository)
    owner, group = host.data.get("username"), host.data.get("usergroup")
    if not owner or not group:
        raise ValueError("Restic requires username and usergroup")
    directory = f"{home.rstrip('/')}/.config/pyinfra-restic"
    schedule, persistent, samples = scheduled_policy(config, sources, directory)
    freshness_hours, failure_unit = freshness_policy(config, schedule)
    plans = prepare_schedule(owner, directory, schedule, persistent, failure_unit)
    return {
        "home": home, "target": target, "repository": repository, "sources": sources,
        "exclude": exclude, "program": program, "install_rclone": install_rclone,
        "version": version, "policy": policy, "password_payload": password_payload,
        "remote_config": remote_config, "owner": owner, "group": group, "directory": directory,
        "schedule": schedule, "persistent": persistent, "samples": samples,
        "freshness_hours": freshness_hours, "failure_unit": failure_unit, "plans": plans,
    }


def _deploy_restic_tools(state):
    """Install the selected backup and optional remote transport packages."""
    packages = ["restic"]
    if state["target"] != "local" and state["install_rclone"]:
        packages.extend(["curl", "unzip", "ca-certificates"])
    apt.packages(name="Install Restic backup tools", packages=packages, _sudo=True)
    if state["target"] != "local" and state["install_rclone"]:
        install_upstream_rclone(state["version"])


def _deploy_restic_files(state):
    """Create private Restic state and update the exact managed exclusion list."""
    directory, home, owner, group = state["directory"], state["home"], state["owner"], state["group"]
    files.directory(name="Create Restic configuration directory", path=directory,
                    user=owner, group=group, mode="0700", _sudo=True)
    patterns = [*state["exclude"], directory, f"{home.rstrip('/')}/.config/rclone"]
    files.put(name="Configure Restic exclusions", src=StringIO("\n".join(patterns) + "\n"),
              dest=f"{directory}/exclude.txt", user=owner, group=group, mode="0600", _sudo=True,
              create_remote_dir=False)


def _deploy_restic_command(state):
    """Render and install the guarded manual Restic command and optional Rclone config."""
    args = ["/usr/bin/restic", "--repo", state["repository"], "--password-file",
            f"{state['directory']}/password"]
    if state["target"] != "local":
        args.extend(["-o", f"rclone.program={state['program']}"])
    options = ResticWrapperOptions(state["samples"], state["freshness_hours"])
    script = restic_wrapper(args, state["directory"], state["sources"], state["policy"], options)
    if state["remote_config"]:
        config_path = deploy_protondrive(state["remote_config"], state["home"], state["owner"], state["group"])
        script = script.replace("set -eu\n", f"set -eu\nexport RCLONE_CONFIG={shlex.quote(config_path)}\n", 1)
    files.put(name="Configure Restic backup command", src=StringIO(script),
              dest=f"{state['directory']}/run", user=state["owner"], group=state["group"], mode="0700",
              _sudo=True, create_remote_dir=False)


def deploy_restic(config):
    """Deploy configuration and optional vault credentials; leave repositories alone."""
    state = _restic_deployment_context(config)
    deploy_restic_password(state["password_payload"], f"{state['directory']}/password",
                           state["owner"], state["group"])
    _deploy_restic_tools(state)
    _deploy_restic_files(state)
    _deploy_restic_command(state)
    deploy_schedule(state["plans"])

def deploy_restic(config):
    """Deploy configuration and optional vault credentials; leave repositories alone."""
    state = _restic_deployment_context(config)
    deploy_restic_password(state["password_payload"], f"{state['directory']}/password",
                           state["owner"], state["group"])
    _deploy_restic_tools(state)
    _deploy_restic_files(state)
    _deploy_restic_command(state)
    deploy_schedule(state["plans"])

"""Configure Borgmatic or Restic, including optional Restic schedules and sample restores."""

import builtins
from io import StringIO
from pathlib import Path
import re
import shlex

from jinja2 import StrictUndefined, Template
from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed

from common import command_output_text
from helpers import borgmatic_config
from helpers.backup_config import (ResticWrapperOptions, ScheduleOptions, freshness_policy,
                                   restic_policy, restic_settings, restic_wrapper as render_restic_wrapper,
                                   schedule_units, scheduled_policy)


def existing_schedule_file(path):
    """Require ownership evidence before managing an existing scheduler unit."""
    info = host.get_fact(File, path=path, _sudo=True)
    if info is None:
        return False
    if not isinstance(info, dict) or info.get("user") != "root":
        raise ValueError("Unsafe existing Restic scheduler unit")
    lines = host.get_fact(FileContents, path=path, _sudo=True)
    if not isinstance(lines, list) or not lines or lines[0] != "# Managed by pyinfra-toolkit":
        raise ValueError("Refusing to overwrite an unmanaged Restic scheduler unit")
    return True


def prepare_schedule(owner, directory, schedule, persistent, failure_unit=None):
    """Check all unit paths before any writes and preserve omitted timers."""
    if not schedule:
        return {}
    if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", owner):
        raise ValueError("Restic schedule requires a portable account name")
    plans = {}
    for action, calendar in sorted(schedule.items()):
        timer = f"pyinfra-restic-{owner}-{action}.timer"
        if calendar is False:
            if existing_schedule_file("/etc/systemd/system/" + timer):
                plans[timer] = None
            continue
        units = schedule_units(owner, directory, action, ScheduleOptions(calendar, persistent, failure_unit))
        for unit in units:
            existing_schedule_file("/etc/systemd/system/" + unit)
        plans[timer] = units
    return plans


def deploy_schedule(plans):
    """Install units and reload only on change; never directly start backup services."""
    results = {}
    for timer, units in plans.items():
        if units is None:
            continue
        results[timer] = [
            files.put(name=f"Configure Restic scheduled unit {unit}", src=StringIO(content),
                      dest="/etc/systemd/system/" + unit, user="root", group="root", mode="0644", _sudo=True)
            for unit, content in units.items()
        ]
    changes = [operation for items in results.values() for operation in items]
    if changes:
        systemd.daemon_reload(name="Reload Restic timer definitions", _if=any_changed(*changes), _sudo=True)
    for timer, units in plans.items():
        if units is None:
            systemd.service(name=f"Disable Restic timer {timer}", service=timer, running=False, enabled=False, _sudo=True)
        else:
            systemd.service(name=f"Enable Restic timer {timer}", service=timer, running=True, enabled=True, _sudo=True)
            systemd.service(name=f"Refresh changed Restic timer {timer}", service=timer, running=None, restarted=True,
                            _if=results[timer][-1].did_change, _sudo=True)


def restic_wrapper(args, directory, sources, policy, options=None):
    """Render the shared wrapper using the deployed freshness helper source."""
    options = ResticWrapperOptions() if options is None else options
    source = Path("helpers/restic_freshness.py").read_text(encoding="utf-8") if options.freshness_hours is not None else None
    wrapper_options = ResticWrapperOptions(options.samples, options.freshness_hours, source)
    return render_restic_wrapper(args, directory, sources, policy, wrapper_options)


PROTON_FIELDS = (
    "password", "2fa", "mailbox_password", "username", "client_uid",
    "client_access_token", "client_refresh_token", "client_salted_key_pass",
)


def protondrive_config(config, target, repository):
    """Render the eight vault-backed fields without accepting INI injection."""
    enabled = config.get("configure_rclone", False)
    if not isinstance(enabled, bool):
        raise ValueError("backup.configure_rclone must be a bool")
    if not enabled:
        return None
    if target != "protondrive":
        raise ValueError("backup.configure_rclone requires target protondrive")
    remote = repository.split(":", 2)[1]
    if remote == "DEFAULT":
        raise ValueError("Unsupported Proton Drive remote name")
    backup_secrets = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    values = backup_secrets.get("protondrive", {}) if isinstance(backup_secrets, dict) else {}
    for key in PROTON_FIELDS:
        value = values.get(key) if isinstance(values, dict) else None
        if (not isinstance(value, str) or value != value.strip()
                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                or (key in ("username", "password") and not value)):
            raise ValueError(f"Missing or invalid secrets.backup_secrets.protondrive.{key}")
    template = Path("templates/workstation/rclone.conf.j2").read_text(encoding="utf-8")
    return remote, Template(template, undefined=StrictUndefined, keep_trailing_newline=True).render(
        remote_name=remote, protondrive=values,
    )


def deploy_protondrive(remote_config, home, owner, group):
    """Inspect only status, then send the template over stdin with no content diff."""
    remote, payload = remote_config
    path = f"{home.rstrip('/')}/.config/rclone/rclone.conf"
    script = Path("helpers/rclone_config.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script, mode, path, remote, group])

    def needs_config():
        result = command_output_text(host.get_fact(
            Command, command("status"), _sudo=True, _sudo_user=owner,
        )).strip()
        if result not in ("needed", "current"):
            raise ValueError("Cannot safely inspect rclone configuration; inspect it privately")
        return result == "needed"

    if needs_config():
        server.shell(
            name="Seed private Proton Drive configuration",
            commands=[command("apply")], _stdin=payload, _sudo=True, _sudo_user=owner,
            _if=needs_config,
        )
    return path


def install_upstream_rclone(version):
    """Resolve the stable release read-only, then install only on version drift."""
    if version == "latest":
        version = command_output_text(host.get_fact(
            Command, "curl -fsSL --max-time 20 https://downloads.rclone.org/version.txt",
        )).strip().removeprefix("rclone ")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise ValueError("Unable to resolve stable upstream rclone version")
    installed = " /usr/local/bin/rclone version 2>/dev/null | head -n 1"
    if command_output_text(host.get_fact(Command, installed)).strip() == f"rclone {version}":
        return
    install = r'''
set -eu
case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    armv7l) arch=arm-v7 ;;
    i?86) arch=386 ;;
    *) echo "Unsupported rclone architecture" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
asset="rclone-$version-linux-$arch.zip"
base="https://downloads.rclone.org/$version"
curl -fsSL --max-time 180 "$base/$asset" -o "$asset"
curl -fsSL --max-time 30 "$base/SHA256SUMS" -o SHA256SUMS
grep -E "^[a-fA-F0-9]{64} [ *]$asset$" SHA256SUMS > selected
sha256sum -c selected
unzip -q "$asset" "rclone-$version-linux-$arch/rclone"
install -m 0755 "rclone-$version-linux-$arch/rclone" /usr/local/bin/rclone
'''
    server.shell(name=f"Install upstream rclone {version}",
                 commands=[f"version={shlex.quote(version)}\n" + install],
                 _sudo=True,
                 _if=lambda: command_output_text(host.get_fact(Command, installed)).strip() != f"rclone {version}")


def restic_password():
    """Read optional repository credentials exclusively from the vault."""
    values = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    if not isinstance(values, dict):
        raise ValueError("secrets.backup_secrets must be a mapping")
    if "restic_password" not in values:
        return None
    value = values["restic_password"]
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("Invalid secrets.backup_secrets.restic_password: expected a nonempty single-line string")
    return value + "\n"


def deploy_restic_password(payload, path, owner, group):
    """Use private stdin for comparison and creation, never a content diff."""
    script = Path("helpers/restic_password.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script,
                           f"manual-{mode}" if payload is None else mode, path, group])

    def needs_password():
        success, output = host.run_shell_command(
            command("status"), _sudo=True, _sudo_user=owner,
            _stdin=payload, print_input=False, print_output=False,
        )
        result = output.stdout.strip() if success else "invalid"
        if result == "missing":
            raise ValueError("Restic password missing; set backup_secrets.restic_password in the encrypted secrets "
                             "for this host and redeploy")
        if result == "mismatch":
            raise ValueError("Existing Restic password differs from secrets.backup_secrets.restic_password; verify privately")
        if result not in ("needed", "current"):
            raise ValueError("Cannot safely inspect Restic password file")
        return result == "needed"

    if needs_password():
        server.shell(
            name="Provision private Restic repository password",
            commands=[command("apply")], _stdin=payload, _sudo=True, _sudo_user=owner,
            _if=needs_password,
        )


def deploy_restic(config):
    """Deploy configuration and optional vault credentials; leave repositories alone."""
    home = host.data.get("homedir")
    target, repository, sources, exclude, program, install_rclone, version = restic_settings(config, home)
    policy = restic_policy(config)
    password_payload = restic_password()
    remote_config = protondrive_config(config, target, repository)
    owner = host.data.get("username")
    group = host.data.get("usergroup")
    if not owner or not group:
        raise ValueError("Restic requires username and usergroup")
    directory = f"{home.rstrip('/')}/.config/pyinfra-restic"
    schedule, persistent, samples = scheduled_policy(config, sources, directory)
    freshness_hours, failure_unit = freshness_policy(config, schedule)
    plans = prepare_schedule(owner, directory, schedule, persistent, failure_unit)
    password = f"{directory}/password"
    exclusion_file = f"{directory}/exclude.txt"
    deploy_restic_password(password_payload, password, owner, group)
    packages = ["restic"]
    if target != "local" and install_rclone:
        packages.extend(["curl", "unzip", "ca-certificates"])
    apt.packages(name="Install Restic backup tools", packages=packages, _sudo=True)
    if target != "local" and install_rclone:
        install_upstream_rclone(version)
    files.directory(name="Create Restic configuration directory", path=directory,
                    user=owner, group=group, mode="0700", _sudo=True)
    # Use exact literal patterns; no shell expansion or extra implicit exclusions
    # except the local credential/config directory and rclone's standard config.
    patterns = [*exclude, directory, f"{home.rstrip('/')}/.config/rclone"]
    files.put(name="Configure Restic exclusions", src=StringIO("\n".join(patterns) + "\n"),
              dest=exclusion_file, user=owner, group=group, mode="0600", _sudo=True,
              create_remote_dir=False)
    args = ["/usr/bin/restic", "--repo", repository, "--password-file", password]
    if target != "local":
        args.extend(["-o", f"rclone.program={program}"])
    script = restic_wrapper(args, directory, sources, policy, ResticWrapperOptions(samples, freshness_hours))
    if remote_config:
        config_path = deploy_protondrive(remote_config, home, owner, group)
        script = script.replace("set -eu\n", f"set -eu\nexport RCLONE_CONFIG={shlex.quote(config_path)}\n", 1)
    files.put(name="Configure Restic backup command", src=StringIO(script),
              dest=f"{directory}/run", user=owner, group=group, mode="0700", _sudo=True,
              create_remote_dir=False)
    deploy_schedule(plans)



def deploy_borgmatic(config):
    """Render privately and refuse replacing a different existing repository password."""
    secrets = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    if not isinstance(secrets, dict) or "borgmatic_passphrase" not in secrets:
        raise ValueError("Set backup_secrets.borgmatic_passphrase in the encrypted vault before deploying Borgmatic")
    password = borgmatic_config.single_line(secrets["borgmatic_passphrase"])
    values = borgmatic_config.settings(config, host.data.get("homedir"), {
        key: host.data.get(key) for key in borgmatic_config.CONTEXT if host.data.get(key) is not None
    })
    template = Path("templates/workstation/borgmatic.yml.j2").read_text(encoding="utf-8")
    payload = borgmatic_config.payload(template, values, password)
    script = Path("helpers/borgmatic_config.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script, mode, "/etc/borgmatic/config.yaml"])

    def needs_config():
        success, output = host.run_shell_command(command("status"), _sudo=True, _stdin=payload,
                                                 print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status == "mismatch":
            raise ValueError("Existing Borgmatic passphrase differs from the vault; verify existing repository credentials privately")
        if status == "unmanaged":
            raise ValueError("Existing Borgmatic configuration is not the selected legacy policy; review migration privately")
        if status not in ("needed", "current"):
            raise ValueError("Cannot safely inspect Borgmatic configuration")
        return status == "needed"

    changed = needs_config()
    apt.packages(name="Install workstation backup tools", packages=["restic", "borgbackup", "rsync", "borgmatic"],
                 present=True, _sudo=True)
    if changed:
        server.shell(name="Provision private Borgmatic configuration", commands=[command("apply")],
                     _stdin=payload, _sudo=True, _if=needs_config)


backup_config = host.data.get("backup", {})
if backup_config.get("enabled", False):
    backend = backup_config.get("backend", "borgmatic")
    if backend == "restic":
        deploy_restic(backup_config)
    elif backend == "borgmatic":
        deploy_borgmatic(backup_config)
    else:
        raise ValueError("backup.backend must be borgmatic or restic")
