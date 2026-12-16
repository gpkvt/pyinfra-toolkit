#!/usr/bin/env python3
"""Nagios configuration check using the native pyinfra dry-run JSON plan."""

import argparse
import ast
import errno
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


def public_operation_names():
    """Index literal operation labels in trusted toolkit task source, not inventory."""
    labels = {}
    for path in [ROOT / "deploy.py", *(ROOT / "tasks").rglob("*.py")]:
        try:
            relative = path.relative_to(ROOT).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeError):
            continue
        labels[relative] = {
            node.value.value for node in ast.walk(tree)
            if isinstance(node, ast.keyword) and node.arg == "name"
            and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            and node.value.value.isprintable()
        }
    return labels


def safe_operation_name(operation, labels):
    """Show only repository task paths and exact static labels, never runtime values."""
    names = operation.get("names", [])
    if not isinstance(names, list):
        return ""
    safe = set()
    for name in names:
        if not isinstance(name, str):
            continue
        source, separator, label = name.partition(" | ")
        if separator and source in labels:
            safe.add(name if label in labels[source] else source)
        elif name in labels.get("deploy.py", set()):
            safe.add(name)
    return ", ".join(sorted(safe))


def plan_rows(output, labels=None):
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
        status = "change" if definite else "conditional" if conditional else "unchanged"
        rows.append((status, safe_operation_name(operation, labels or {})))
    return rows


def summarize(rows, verbose=False, strict=False):
    """Report definite changes by default; keep conditional counts separately."""
    statuses = [status for status, _ in rows]
    definite = statuses.count("change")
    conditional = statuses.count("conditional")
    unchanged = statuses.count("unchanged")
    code = 1 if definite or (strict and conditional) else 0
    label = "WARNING" if code else "OK"
    output = (f"{label} - {definite} changes, {conditional} conditional, {unchanged} unchanged operations"
              f" | changes={definite};;;; conditional_changes={conditional};;;;"
              f" unchanged={unchanged};;;; operations={len(rows)};;;;")
    if verbose:
        output += "".join(
            f"\nOperation {index}: {status}" + (f" — {name}" if name else "")
            for index, (status, name) in enumerate(rows, 1) if status != "unchanged"
        )
    return code, output


def run_plan(command, timeout):
    """Close input, isolate the process group and never forward raw subprocess output."""
    environment = {**os.environ, "PYINFRA_PROGRESS": "off"}
    # A full check must not accidentally inherit a partial deployment or yes mode.
    for key in ("PYINFRA_TOOLKIT_TASKS", "PYINFRA_YES"):
        environment.pop(key, None)
    with subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", start_new_session=True) as process:
        try:
            output, errors = process.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        return process.returncode, output, errors


def failure_reason(output, errors):
    """Classify common failures without forwarding potentially sensitive text."""
    evidence = (output + "\n" + errors).lower()
    if "syntaxerror:" in evidence or "indentationerror:" in evidence:
        return "Python syntax error; check inventory and deployment files"
    if "no such directory:" in evidence:
        return "missing source directory; check configured file sources"
    if "decryption failed" in evidence or "need_passphrase" in evidence or "cannot decrypt" in evidence:
        return "vault decryption failed; check noninteractive GPG authorization"
    if any(marker in evidence for marker in ("permission denied", "password is required", "permissionerror:")):
        return "permission or authentication failure; check deployment account and sudo"
    return "review the normal dry-run privately"


def launch_failure(error):
    """Distinguish a missing launcher interpreter from an unavailable plan."""
    if error.errno == errno.ENOENT:
        return "UNKNOWN - pyinfra launcher or interpreter missing; check .venv (recreate if moved)"
    if error.errno == errno.EACCES:
        return "UNKNOWN - pyinfra launcher not executable or permission denied"
    if error.errno == errno.ENOEXEC:
        return "UNKNOWN - invalid pyinfra executable format"
    return "UNKNOWN - unable to start pyinfra"


def main(argv=None):
    """Run exactly a local preview using the normal deployment configuration."""
    parser = PluginParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=ROOT / "inventory.py", help="Trusted pyinfra inventory")
    parser.add_argument("--deploy", type=Path, default=ROOT / "deploy.py", help="Trusted deployment entrypoint")
    parser.add_argument("--pyinfra", type=Path, help="Path to an already installed pyinfra executable")
    parser.add_argument("--timeout", type=int, default=180, help="Dry-run timeout in seconds (1–86400; default: 180)")
    parser.add_argument("--verbose", action="store_true", help="List changed/conditional operations with safe source labels")
    parser.add_argument("--strict", action="store_true", help="Warn on conditional changes as well as definite changes")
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
        returncode, output, errors = run_plan(command, args.timeout)
        if returncode:
            code = 2
            message = f"CRITICAL - pyinfra dry-run failed (exit {returncode}); {failure_reason(output, errors)}"
        else:
            labels = public_operation_names() if args.verbose else {}
            code, message = summarize(plan_rows(output, labels), args.verbose, args.strict)
    except subprocess.TimeoutExpired:
        code, message = 3, "UNKNOWN - pyinfra dry-run timed out"
    except OSError as error:
        code, message = 3, launch_failure(error)
    except ValueError:
        code, message = 3, "UNKNOWN - invalid pyinfra dry-run JSON plan; review the normal dry-run privately"
    print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
