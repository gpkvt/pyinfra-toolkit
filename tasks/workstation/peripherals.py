"""
Install optional desktop peripheral support.

Printer/scanner support is opt-in because not every workstation needs it.
"""

import json
from pathlib import Path, PurePosixPath
import shlex

from pyinfra import host
from pyinfra.operations import apt, server

from helpers.cups_preferences import normalize
from helpers.scanner_preferences import normalize as normalize_scanner


def printer_plans(settings):
    """Validate desired CUPS settings and prepare private status/apply commands."""
    desired = normalize(settings)
    if not desired["queues"] and not desired["options"] and desired["default"] is None:
        return []
    account = host.data.get("username")
    home = host.data.get("homedir")
    if not account or not isinstance(home, str) or not PurePosixPath(home).is_absolute() or ".." in PurePosixPath(home).parts:
        raise ValueError("CUPS preferences require configured account and absolute home")
    script = Path("helpers/cups_preferences.py").read_text(encoding="utf-8")
    payload = json.dumps(desired)
    path = str(PurePosixPath(home) / ".cups/lpoptions")
    plans = []
    for mode, needed in (("queues", bool(desired["queues"])),
                         ("user", bool(desired["options"] or desired["default"] is not None))):
        if not needed:
            continue
        privileges = {"_sudo": True}
        if mode == "user":
            privileges["_sudo_user"] = account
        check = shlex.join(["/usr/bin/python3", "-c", script, "status", mode, path])
        apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", mode, path])
        plans.append((mode, check, apply, payload, privileges))
    return plans


def printer_changed(check, payload, privileges):
    """Distinguish unavailable CUPS or conflicting queues from a valid no-op."""
    success, output = host.run_shell_command(check, _stdin=payload, print_input=False, print_output=False, **privileges)
    status = output.stdout.strip() if success else "invalid"
    if status not in {"needed", "current"}:
        raise ValueError("Cannot safely inspect CUPS settings; ensure local CUPS is running and review existing queues")
    return status == "needed"


def configure_printers(settings):
    """Check drift during execution, after CUPS installation and service startup."""
    for mode, check, apply, payload, privileges in printer_plans(settings):
        server.shell(name=f"Configure local CUPS {mode}", commands=[apply], _stdin=payload,
                     _if=lambda check=check, payload=payload, privileges=privileges: printer_changed(check, payload, privileges),
                     **privileges)


def configure_scanners(settings):
    """Check configuration after packages are installed, never during discovery."""
    if not (settings.get("hosts") or settings.get("backends") or "connect_timeout" in settings):
        return
    script = Path("helpers/scanner_preferences.py").read_text(encoding="utf-8")
    payload = json.dumps(settings)
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", "/etc/sane.d"])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", "/etc/sane.d"])

    def changed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect SANE client configuration")
        return status == "needed"

    server.shell(name="Configure SANE scanner clients", commands=[apply], _stdin=payload, _if=changed, _sudo=True)


config = host.data.get("peripherals", {})
if config.get("enabled", False):
    packages = []
    if config.get("printing", False):
        normalize(config.get("cups", {}))
        packages.extend(["cups", "cups-client", "system-config-printer"])
    if config.get("scanning", False):
        scanner = normalize_scanner(config.get("scanner", {}))
        packages.extend(["sane-utils", "simple-scan"])
        if "airscan" in scanner.get("backends", []):
            packages.append("sane-airscan")

    if packages:
        apt.packages(
            name="Install desktop peripheral support",
            packages=packages,
            present=True,
            _sudo=True,
        )

    if config.get("printing", False):
        server.service(
            name="Enable local printing service",
            service="cups",
            running=True,
            enabled=True,
            _sudo=True,
        )
        configure_printers(config.get("cups", {}))

    if config.get("scanning", False):
        configure_scanners(scanner)
