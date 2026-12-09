"""Execute the real image-inspection shell against controlled Docker responses."""

import os
import subprocess

import pytest

from common import compose_container_images_match


@pytest.mark.parametrize("scenario,expected", [
    ("running", True), ("paused", True), ("exited", True), ("created", True),
    ("missing", False), ("different", False), ("compose-error", False),
    ("inspect-error", False), ("image-error", False), ("empty-image", False),
])
def test_image_inspection_shell_is_read_only(tmp_path, scenario, expected):
    """Exercise all shell branches without any access to a real Docker daemon."""
    docker = tmp_path / "docker"
    log = tmp_path / "calls"
    docker.write_text(
        '#!/bin/sh\n'
        'printf "%s\\n" "$*" >> "$TEST_LOG"\n'
        'case "$1" in\n'
        'compose) [ "$TEST_STATE" != compose-error ] || exit 1; '
        '[ "$TEST_STATE" != missing ] || exit 0; printf "fixture-id\\n";;\n'
        'inspect) [ "$TEST_STATE" != inspect-error ] || exit 1; '
        'case "$3" in *Config.Image*) printf "fixture:tag\\n";; '
        '*) printf "sha256:old\\n";; esac;;\n'
        'image) [ "$TEST_STATE" != image-error ] || exit 1; '
        '[ "$TEST_STATE" != empty-image ] || exit 0; '
        'if [ "$TEST_STATE" = different ]; then printf "sha256:new\\n"; '
        'else printf "sha256:old\\n"; fi;;\n'
        '*) exit 99;;\n'
        'esac\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
               TEST_LOG=str(log), TEST_STATE=scenario)

    class ShellHost:
        def get_fact(self, _fact, command, **kwargs):
            assert kwargs == {"_sudo": False}
            return subprocess.run(
                ["sh", "-c", command], env=env, capture_output=True,
                text=True, check=True, timeout=10,
            ).stdout

    assert compose_container_images_match(ShellHost(), "docker compose -f fixture.yml") is expected
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls[0] == "compose -f fixture.yml ps -a -q"
    assert all(call.startswith(("compose ", "inspect ", "image inspect ")) for call in calls)
