"""Inventory deploying only the Docker service named in CI_DOCKER_SERVICE."""

import getpass
import grp
import json
import os

ci = [("@local", {
    "_sudo": True,
    "username": getpass.getuser(),
    "usergroup": grp.getgrgid(os.getgid()).gr_name,
    "homedir": os.path.expanduser("~"),
    "hostname": "docker-ci",
    "timezone": "UTC",
    # GitHub-hosted runners already provide Docker Engine and Compose.
    "docker_install": False,
    "docker": {os.environ["CI_DOCKER_SERVICE"]: json.loads(os.environ.get("CI_DOCKER_OPTIONS", "{}"))},
    "docker_sablier": {"enabled": False},
    "ssh_config": {},
    "docker_power_monitor": False,
})]
