""" Docker container """

from pyinfra import host, local

container = host.data.get("docker", {})

if "ci-smoke" in container:
    local.include("tasks/docker/ci-smoke.py")

if "miniflux" in container:
    local.include("tasks/docker/miniflux.py")

if "timetagger" in container:
    local.include("tasks/docker/timetagger.py")

if "grav" in container:
    local.include("tasks/docker/grav.py")

if "forgejo" in container:
    local.include("tasks/docker/forgejo.py")

if "adguard_home" in container:
    local.include("tasks/docker/adguard_home.py")

if "portainer" in container:
    local.include("tasks/docker/portainer.py")

if "tasmoadmin" in container:
    local.include("tasks/docker/tasmoadmin.py")

if "wallabag" in container:
    local.include("tasks/docker/wallabag.py")

if "vaultwarden" in container:
    local.include("tasks/docker/vaultwarden.py")

if "nocodb" in container:
    local.include("tasks/docker/nocodb.py")

if "linkwarden" in container:
    local.include("tasks/docker/linkwarden.py")

if "homepage" in container:
    if "linkwarden" in container:
        local.include("tasks/docker/linkwarden_bookmarks.py")
    local.include("tasks/docker/homepage.py")

if "appflowy" in container:
    local.include("tasks/docker/appflowy.py")

if "paperless" in container:
    local.include("tasks/docker/paperless.py")

if "firefly-iii" in container:
    local.include("tasks/docker/firefly-iii.py")

if "snipe-it" in container:
    local.include("tasks/docker/snipe-it.py")

if "wg-easy" in container:
    local.include("tasks/docker/wg-easy.py")

#if "mdmesh" in container and container["mdmesh"].get("domain"):
#    local.include("tasks/docker/mdmesh.py")
