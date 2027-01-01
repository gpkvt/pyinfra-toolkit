"""Deploy an authenticated, loopback-only Eclipse Mosquitto MQTT broker."""

import re

from pyinfra import host
from pyinfra.operations import files
from common import host_homedir, host_secrets
from helpers.docker_service_config import mosquitto_options, private_environment
from tasks.docker import deploy_docker_service, ensure_numeric_directory

homedir = host_homedir(host)

mosquitto = host.data.get("docker", {}).get("mosquitto", {})
mosquitto_secrets = host_secrets(host).get("docker", {}).get("mosquitto", {})
required = ("username", "password")
missing = [key for key in required if not mosquitto_secrets.get(key)]
if missing:
    raise ValueError("Mosquitto requires encrypted username and password under docker.mosquitto: " + ", ".join(missing))
if not isinstance(mosquitto_secrets["username"], str) or not re.fullmatch(
    r"[A-Za-z0-9_-]{1,64}", mosquitto_secrets["username"]
):
    raise ValueError("Mosquitto username must be 1-64 letters, digits, underscore or hyphen")
if not isinstance(mosquitto_secrets["password"], str) or len(mosquitto_secrets["password"]) < 20:
    raise ValueError("Mosquitto password must be at least 20 characters without control characters")

private_env = private_environment("mosquitto", mosquitto, mosquitto_secrets)

service_home = f"{homedir}/.docker/mosquitto"
for directory in ("data", "log"):
    ensure_numeric_directory(f"{service_home}/{directory}", 1883, 1883, "750")
files.directory(
    name="Create Mosquitto configuration directory",
    path=f"{service_home}/config",
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="755",
)
files.template(
    name="Configure authenticated Mosquitto listener and persistence",
    src="templates/docker/mosquitto/mosquitto.conf.j2",
    dest=f"{service_home}/config/mosquitto.conf",
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="644",
    config=mosquitto,
)

deploy_docker_service(
    service="mosquitto",
    description="Eclipse Mosquitto MQTT Broker",
    homedir=homedir,
    compose_services=["mosquitto"],
    username=host.data.get("username", "root"),
    usergroup=host.data.get("usergroup", "root"),
    private_env=private_env,
    **mosquitto_options(mosquitto),
)
