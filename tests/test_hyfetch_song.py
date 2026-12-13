"""Behavioral tests for the HyFetch LiMusic now-playing helper."""

import os
import shutil
import subprocess
from pathlib import Path


HELPER = Path(__file__).parents[1] / "files" / "hyfetch-song"


def run_helper(tmp_path, playerctl_source=None):
    binary_dir = tmp_path / "bin"
    binary_dir.mkdir()
    bash = shutil.which("bash")
    assert bash is not None, "These tests require Bash"
    (binary_dir / "bash").symlink_to(Path(bash).resolve())
    if playerctl_source is not None:
        playerctl = binary_dir / "playerctl"
        playerctl.write_text(playerctl_source, encoding="utf-8")
        playerctl.chmod(0o755)

    # Do not inherit host executables, Bash startup hooks or desktop D-Bus state.
    # Neowofetch invokes its config with LC_ALL=C; reproduce that environment.
    env = {"PATH": str(binary_dir), "HOME": str(tmp_path), "LC_ALL": "C"}
    return subprocess.run(
        [str(binary_dir / "bash"), str(HELPER)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=10,
    )


def test_helper_prints_only_the_playing_limusic_track(tmp_path):
    result = run_helper(
        tmp_path,
        """#!/usr/bin/env bash
case "$*" in
    -l) printf '%s\\n' 'spotify' 'org.mpris.MediaPlayer2.LiMusic' ;;
    *status) printf '%s\\n' 'Playing' ;;
    *metadata*) printf '%s\\n' 'Artist — Track' ;;
esac
""",
    )

    assert result.returncode == 0
    assert result.stdout == "Artist — Track\n"
    assert result.stderr == ""


def test_helper_uses_utf8_locale_for_non_ascii_metadata(tmp_path):
    result = run_helper(
        tmp_path,
        """#!/usr/bin/env bash
[[ "$LC_ALL" == "C.UTF-8" ]] || exit 23
case "$*" in
    -l) printf '%s\\n' 'limusic' ;;
    *status) printf '%s\\n' 'Playing' ;;
    *metadata*) printf '%s\\n' 'Zella Day — Hypnotic' ;;
esac
""",
    )

    assert result.returncode == 0
    assert result.stdout == "Zella Day — Hypnotic\n"
    assert result.stderr == ""


def test_helper_is_silent_when_limusic_is_not_playing(tmp_path):
    result = run_helper(
        tmp_path,
        """#!/usr/bin/env bash
case "$*" in
    -l) printf '%s\\n' 'org.mpris.MediaPlayer2.LiMusic' ;;
    *status) printf '%s\\n' 'Paused' ;;
    *metadata*) printf '%s\\n' 'must not be printed' ;;
esac
""",
    )

    assert result.returncode == 0
    assert result.stdout == ""


def test_helper_is_silent_when_limusic_is_not_available(tmp_path, monkeypatch):
    """Even a playing host-side player must never be reached by this test."""
    host_bin = tmp_path / "host-bin"
    host_bin.mkdir()
    marker = tmp_path / "host-player-called"
    playerctl = host_bin / "playerctl"
    playerctl.write_text(
        "#!/bin/bash\n"
        f": > '{marker}'\n"
        "case \"$*\" in\n"
        "    -l) printf '%s\\n' 'limusic' ;;\n"
        "    *status) printf '%s\\n' 'Playing' ;;\n"
        "    *metadata*) printf '%s\\n' 'Host artist — Host track' ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    playerctl.chmod(0o755)
    monkeypatch.setenv("PATH", str(host_bin), prepend=os.pathsep)
    result = run_helper(tmp_path)

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    assert not marker.exists()


def test_helper_is_silent_when_only_other_players_are_available(tmp_path):
    result = run_helper(
        tmp_path,
        """#!/usr/bin/env bash
case "$*" in
    -l) printf '%s\\n' 'spotify' ;;
    *status) printf '%s\\n' 'Playing' ;;
    *metadata*) printf '%s\\n' 'must not be printed' ;;
esac
""",
    )
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_helper_is_silent_when_player_discovery_fails(tmp_path):
    result = run_helper(tmp_path, "#!/usr/bin/env bash\nprintf 'No players found\\n' >&2\nexit 1\n")
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
