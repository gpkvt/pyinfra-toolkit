"""Verify credential helper selection in the deployed Git configuration."""

import subprocess
from pathlib import Path

import pytest


GITCONFIG = Path(__file__).resolve().parents[1] / "files/git/gitconfig"


def git_config(*args):
    return subprocess.run(
        ["git", "config", "--file", str(GITCONFIG), *args],
        check=True, capture_output=True, text=True,
    ).stdout.splitlines()


@pytest.mark.parametrize("hostname", ["github.com", "gist.github.com"])
def test_github_helpers_reset_inherited_store(hostname):
    url = f"https://{hostname}"
    assert git_config("--get-all", f"credential.{url}.helper") == [
        "", "!/usr/bin/gh auth git-credential",
    ]
    assert git_config("--get-urlmatch", "credential.helper", f"{url}/owner/repo") == [
        "!/usr/bin/gh auth git-credential",
    ]


def test_other_hosts_keep_store_helper():
    assert git_config("--get-urlmatch", "credential.helper", "https://example.test/repo") == ["store"]
