"""Exercise the Caddy startup script without Docker or external network access."""
import os
from pathlib import Path
import subprocess

import pytest
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "validation,renewal,expected,status",
    [
        (0, 1, ["mkdir", "validate", "run"], 0),
        (1, 0, ["mkdir", "validate", "dehydrated", "run"], 0),
        (1, 1, ["mkdir", "validate", "dehydrated"], 1),
    ],
)
def test_startup_uses_existing_certificates_or_bootstraps(
    tmp_path, validation, renewal, expected, status,
):
    """Run the actual entrypoint with deterministic command stubs."""
    trace = tmp_path / "trace"
    stub = tmp_path / "setpriv"
    stub.write_text(
        '#!/bin/sh\n'
        'while [ "$1" != "--" ]; do shift; done\n'
        'shift\n'
        'case "$1" in\n'
        '  mkdir) echo mkdir >> "$TRACE";;\n'
        '  dehydrated) echo dehydrated >> "$TRACE"; exit "$RENEWAL";;\n'
        '  caddy) echo "$2" >> "$TRACE"; '
        'if [ "$2" = validate ]; then exit "$VALIDATION"; fi;;\n'
        '  *) exit 99;;\n'
        'esac\n',
        encoding="utf-8",
    )
    stub.chmod(0o700)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
               CADDY_UID="1000", CADDY_GID="1000", TRACE=str(trace),
               VALIDATION=str(validation), RENEWAL=str(renewal))
    result = subprocess.run(
        ["sh", str(ROOT / "files/caddy/entrypoint.sh")],
        env=env, check=False, capture_output=True, text=True,
    )
    assert result.returncode == status
    assert trace.read_text(encoding="utf-8").splitlines() == expected


def test_container_lock_is_volatile_and_standalone_is_unchanged():
    """Only the Docker configuration overrides Dehydrated's default lock."""
    template = Environment().from_string(
        (ROOT / "templates/dehydrated_config.j2").read_text(encoding="utf-8")
    )
    assert 'LOCKFILE="/tmp/dehydrated.lock"' in template.render(caddy_container=True)
    assert "LOCKFILE=" not in template.render()
