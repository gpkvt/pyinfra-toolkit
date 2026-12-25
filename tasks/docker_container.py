""" Docker container """

import os

from pyinfra import host, local

container = host.data.get("docker", {})
selection = os.environ.get("PYINFRA_TOOLKIT_TASKS")
selected = set(selection.split(",")) if selection is not None else None


def wanted(service):
    """Preserve configured-service gates and restrict partial deployments."""
    return (selected is None or "tasks/docker_container.py" in selected
            or f"tasks/docker/{service}.py" in selected)


if "ci-smoke" in container and selected is None:
    local.include("tests/fixtures/ci-smoke.py")

if "miniflux" in container and wanted("miniflux"):
    local.include("tasks/docker/miniflux.py")

if "minio" in container and wanted("minio"):
    local.include("tasks/docker/minio.py")

if "huginn" in container and wanted("huginn"):
    local.include("tasks/docker/huginn.py")

if "timetagger" in container and wanted("timetagger"):
    local.include("tasks/docker/timetagger.py")

if "grav" in container and wanted("grav"):
    local.include("tasks/docker/grav.py")

if "forgejo" in container and wanted("forgejo"):
    local.include("tasks/docker/forgejo.py")

if "adguard_home" in container and wanted("adguard_home"):
    local.include("tasks/docker/adguard_home.py")

if "portainer" in container and wanted("portainer"):
    local.include("tasks/docker/portainer.py")

if "tasmoadmin" in container and wanted("tasmoadmin"):
    local.include("tasks/docker/tasmoadmin.py")

if "wallabag" in container and wanted("wallabag"):
    local.include("tasks/docker/wallabag.py")

if "vaultwarden" in container and wanted("vaultwarden"):
    local.include("tasks/docker/vaultwarden.py")

if "nextcloud" in container and wanted("nextcloud"):
    local.include("tasks/docker/nextcloud.py")

if "nocodb" in container and wanted("nocodb"):
    local.include("tasks/docker/nocodb.py")

if "linkwarden" in container and wanted("linkwarden"):
    local.include("tasks/docker/linkwarden.py")

if "homeassistant" in container and wanted("homeassistant"):
    local.include("tasks/docker/homeassistant.py")

if "homepage" in container and wanted("homepage"):
    local.include("tasks/docker/homepage.py")

if "appflowy" in container and wanted("appflowy"):
    local.include("tasks/docker/appflowy.py")

if "paperless" in container and wanted("paperless"):
    local.include("tasks/docker/paperless.py")

if "firefly-iii" in container and wanted("firefly-iii"):
    local.include("tasks/docker/firefly-iii.py")

if "snipe-it" in container and wanted("snipe-it"):
    local.include("tasks/docker/snipe-it.py")

if "wg-easy" in container and wanted("wg-easy"):
    local.include("tasks/docker/wg-easy.py")

if "mdmesh" in container and wanted("mdmesh") and container["mdmesh"].get("domain"):
    local.include("tasks/docker/mdmesh.py")

if "grafana" in container and wanted("grafana"):
    local.include("tasks/docker/grafana.py")

if "prometheus" in container and wanted("prometheus"):
    local.include("tasks/docker/prometheus.py")

if "redis" in container and wanted("redis"):
    local.include("tasks/docker/redis.py")

if "rabbitmq" in container and wanted("rabbitmq"):
    local.include("tasks/docker/rabbitmq.py")

if "icinga" in container and wanted("icinga"):
    local.include("tasks/docker/icinga.py")

if "munin" in container and wanted("munin"):
    local.include("tasks/docker/munin.py")

if "postfix" in container and wanted("postfix"):
    local.include("tasks/docker/postfix.py")

if "mosquitto" in container and wanted("mosquitto"):
    local.include("tasks/docker/mosquitto.py")

if "dnscrypt_proxy" in container and wanted("dnscrypt_proxy"):
    local.include("tasks/docker/dnscrypt_proxy.py")

if "dropbear" in container and wanted("dropbear"):
    local.include("tasks/docker/dropbear.py")

if "fail2ban" in container and wanted("fail2ban"):
    local.include("tasks/docker/fail2ban.py")
