"""Idempotent NetworkManager profile reconciliation for the system task."""

import builtins
import shlex
from pathlib import Path

from pyinfra.facts.server import Command

from common import command_output_text
from helpers.network_profiles import (
    PROFILE_MARKER, PROFILES_QUERY, normalize as normalize_network_profiles, profile_rows,
    profile_query, parse_properties, create_keyfile,
)


def read_network_profile(command, host_module):
    """Require successful non-secret nmcli output, including an explicit empty listing."""
    output = command_output_text(host_module.get_fact(Command, command=command + PROFILE_MARKER, _sudo=True))
    if not output.rstrip().endswith("PYINFRA_NM_OK"):
        raise ValueError("Cannot read NetworkManager profiles")
    return output.rstrip().removesuffix("PYINFRA_NM_OK").rstrip("\n")


def new_network_profile(identity, entry, host_module):
    """Plan a private keyfile seed followed by a profile load, never connection up."""
    password = None
    if entry["kind"] == "wifi":
        private = getattr(builtins, "secrets", {}).get("network_secrets", {})
        record = private.get(identity, {}) if isinstance(private, dict) else {}
        password = record.get("psk") if isinstance(record, dict) else None
    payload = create_keyfile(identity, entry, password)
    profile_path = f"/etc/NetworkManager/system-connections/pyinfra-{identity}.nmconnection"
    script = Path("helpers/network_profile_seed.py").read_text(encoding="utf-8")
    status_command = shlex.join(["/usr/bin/python3", "-c", script, "status", profile_path])
    success, output = host_module.run_shell_command(status_command, _stdin=payload, _sudo=True, print_input=False, print_output=False)
    status = output.stdout.strip() if success else "invalid"
    if status not in {"needed", "current"}:
        raise ValueError("Cannot safely seed NetworkManager profile; review existing file privately")
    return profile_path, payload, script, status


def _network_profile_plan(identity, entry, existing, host_module):
    """Build one UUID-selected profile create or granular modification plan."""
    if identity not in existing:
        if not entry.get("create") or any(name == entry["name"] for _, name in existing.values()):
            raise ValueError("Network profile missing or name conflicts; explicit reviewed creation required")
        return identity, "create", new_network_profile(identity, entry, host_module)
    if existing[identity] != (entry["kind"], entry["name"]):
        raise ValueError("Network profile UUID identity conflicts; review manually")
    wanted = entry["settings"]
    if not wanted:
        return None
    actual = parse_properties(read_network_profile(profile_query(identity, tuple(sorted(wanted))), host_module), wanted)
    modifications = [part for key, value in sorted(wanted.items()) if actual[key] != value for part in (key, value)]
    return (identity, "modify", modifications) if modifications else None


def _apply_network_profile_plan(identity, action, details, server_module):
    """Apply one prevalidated profile create or update using existing task helpers."""
    if action == "modify":
        server_module.shell(name=f"Update persistent NetworkManager profile {identity}",
                     commands=[shlex.join(["nmcli", "connection", "modify", "uuid", identity, *details])], _sudo=True)
        return
    profile_path, payload, script, status = details
    if status == "needed":
        server_module.shell(name=f"Create private NetworkManager profile {identity}",
                     commands=[shlex.join(["/usr/bin/python3", "-c", script, "apply", profile_path])],
                     _stdin=payload, _sudo=True)
    server_module.shell(name=f"Load new NetworkManager profile {identity}",
                 commands=[shlex.join(["nmcli", "connection", "load", profile_path])], _sudo=True)


def configure_network_profiles(settings, host_module, server_module):
    """Manage persistent profiles by UUID, preserving unrelated settings and live interfaces."""
    desired = normalize_network_profiles(settings)
    if not desired:
        return
    existing = profile_rows(read_network_profile(PROFILES_QUERY, host_module))
    plans = [plan for identity, entry in sorted(desired.items())
             if (plan := _network_profile_plan(identity, entry, existing, host_module)) is not None]
    for identity, action, details in plans:
        _apply_network_profile_plan(identity, action, details, server_module)
