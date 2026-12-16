#!/usr/bin/env python3
"""Nagios configuration check using the native pyinfra dry-run JSON plan."""

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess


ROOT = Path(__file__).resolve().parents[1]
TARGET = "@local"


class PluginParser(argparse.ArgumentParser):
    """Use the monitoring protocol even for invalid command-line arguments."""

    def error(self, message):
        print("UNKNOWN - invalid arguments; use --help")
        self.exit(3)


def executable():
    """Use an installed pyinfra, never install or upgrade dependencies during monitoring."""
    installed = ROOT / ".venv/bin/pyinfra"
    if installed.is_file() and os.access(installed, os.X_OK):
        return str(installed)
    return shutil.which("pyinfra")


def plan_rows(output):
    """Accept only a complete native dry-run plan, never a deployment result."""
    # Deploy files may print informational text before pyinfra emits its final
    # JSON document. The document starts on its own line on piped stdout.
    output = output.strip()
    start = output.rfind("\n{") + 1
    document = json.loads(output[start:] if start else output)
    if not isinstance(document, dict) or "results" not in document or document["results"] is not None:
        raise ValueError("Not a dry-run plan")
    plan = document.get("plan")
    if not isinstance(plan, list) or not plan:
        raise ValueError("No operations in the plan")
    seen = set()
    rows = []
    for operation in plan:
        if not isinstance(operation, dict):
            raise ValueError("Invalid operation")
        identity = operation.get("op_hash")
        definite = operation.get("hosts_with_change")
        conditional = operation.get("hosts_with_conditional_change")
        if not isinstance(identity, str) or not identity or identity in seen:
            raise ValueError("Invalid operation identity")
        if definite not in ([], [TARGET]) or conditional not in ([], [TARGET]) or (definite and conditional):
            raise ValueError("Invalid operation target or change classification")
        seen.add(identity)
        rows.append("change" if definite else "conditional" if conditional else "unchanged")
    return rows


def summarize(rows, verbose=False):
    """Report only counts and safe ordinal labels; raw plans can contain secrets."""
    definite = rows.count("change")
    conditional = rows.count("conditional")
    unchanged = rows.count("unchanged")
    code = 1 if definite or conditional else 0
    label = "WARNING" if code else "OK"
    output = (f"{label} - {definite} changes, {conditional} conditional, {unchanged} unchanged operations"
              f" | changes={definite};;;; conditional_changes={conditional};;;;"
              f" unchanged={unchanged};;;; operations={len(rows)};;;;")
    if verbose:
        output += "".join(f"\nOperation {index}: {status}" for index, status in enumerate(rows, 1)
                          if status != "unchanged")
    return code, output


def run_plan(command, timeout):
    """Close input, isolate the process group and never forward raw subprocess output."""
    environment = {**os.environ, "PYINFRA_PROGRESS": "off"}
    # A full check must not accidentally inherit a partial deployment or yes mode.
    for key in ("PYINFRA_TOOLKIT_TASKS", "PYINFRA_YES"):
        environment.pop(key, None)
    with subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          encoding="utf-8", start_new_session=True) as process:
        try:
            output, _ = process.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        return process.returncode, output


def main(argv=None):
    """Run exactly a local preview using the normal deployment configuration."""
    parser = PluginParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=ROOT / "inventory.py", help="Trusted pyinfra inventory")
    parser.add_argument("--deploy", type=Path, default=ROOT / "deploy.py", help="Trusted deployment entrypoint")
    parser.add_argument("--pyinfra", type=Path, help="Path to an already installed pyinfra executable")
    parser.add_argument("--timeout", type=int, default=180, help="Dry-run timeout in seconds (1–86400; default: 180)")
    parser.add_argument("--verbose", action="store_true", help="List changed/conditional operation indices without values")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 86400:
        parser.error("Timeout must be 1–86400 seconds")
    program = str(args.pyinfra.absolute()) if args.pyinfra else executable()
    if not program:
        print("UNKNOWN - pyinfra executable unavailable")
        return 3
    if not args.inventory.is_file() or not args.deploy.is_file():
        print("UNKNOWN - inventory or deployment entrypoint unavailable")
        return 3
    command = [program, str(args.inventory.absolute()), str(args.deploy.absolute()),
               "--dry", "--json", "--limit", TARGET, "--fail-percent", "0"]
    try:
        returncode, output = run_plan(command, args.timeout)
        if returncode:
            code, message = 2, "CRITICAL - pyinfra dry-run failed"
        else:
            code, message = summarize(plan_rows(output), args.verbose)
    except subprocess.TimeoutExpired:
        code, message = 3, "UNKNOWN - pyinfra dry-run timed out"
    except (OSError, ValueError):
        code, message = 3, "UNKNOWN - pyinfra dry-run unavailable or invalid plan"
    print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
