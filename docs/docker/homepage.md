# Homepage

**Purpose:** Customizable start page/dashboard aggregating links, service status and optional widgets.

**Enable and configure:** Add `docker.homepage`. Options: `image` (default `ghcr.io/gethomepage/homepage:latest`), `port` (8020), `domain` (`homepage.21x9.org`), plus optional `settings`, `services`, `bookmarks`, `widgets`, `docker`, `kubernetes`, `proxmox`, `environment` and `glances` mappings. Use `environment` only for non-secret defaults; encrypted `secrets.docker.homepage.environment` values override them. These are rendered into separate YAML files under `config/`. Glances can optionally be deployed as a host system service when its configuration is present.

**Secrets:** Optional API keys and widget credentials belong under `secrets.docker.homepage.environment`. Encrypted values override matching public environment values. Do not put API tokens in widget YAML or service definitions. Homepage does not receive Docker socket access from this task.

**Optional configuration and integrations:** Linkwarden bookmark synchronization can reuse the encrypted Linkwarden API credential. Custom icons/images are synchronized additively, preserving local-only files. Keep the dashboard behind a trusted reverse proxy, VPN or Homepage authentication because widgets may display sensitive infrastructure information.

**Persistent data:** `~/.docker/homepage/config/`, `public/icons/` and `public/images/`.

**Maintenance:** Back up the config directory and private environment values. Keep API keys scoped read-only where possible and rotate them through the source service. Review widget compatibility after Homepage upgrades.

## Populate with the service wizard

Run `./scripts/docker/homepage.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "homepage": {
        "image": "ghcr.io/gethomepage/homepage:latest",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8020,  # Loopback web interface port published by this task.
        "domain": "homepage.example.com",  # Hostname allowed by Homepage; match the reverse-proxy hostname.
        "environment": {  # Non-secret values available for {{HOMEPAGE_VAR_*}} substitutions.
            "HOMEPAGE_VAR_SITE_NAME": "Home Lab",  # Reusable public label; keep credentials out of this mapping.
        },
        "settings": {  # Rendered as settings.yaml; controls dashboard appearance and group layout.
            "title": "{{HOMEPAGE_VAR_SITE_NAME}}",
            "theme": "dark",
            "color": "slate",
            "language": "en",
            "target": "_blank",
            "statusStyle": "dot",
            "layout": {
                "Infrastructure": {"style": "row", "columns": 3},
                "Applications": {"style": "row", "columns": 3},
            },
        },
        "services": [  # Rendered as services.yaml; each top-level item is a group of dashboard cards.
            {
                "Infrastructure": [
                    {
                        "Proxmox": {
                            "href": "https://proxmox.example.com:8006",
                            "description": "Virtualization host",
                            "siteMonitor": "https://proxmox.example.com:8006",
                        }
                    },
                    {
                        "Host metrics": {
                            "widget": {
                                "type": "glances",
                                "url": "http://host.docker.internal:61208",
                                "version": 4,
                                "metric": "info",
                            }
                        }
                    },
                    {
                        "Home Assistant VM": {
                            "href": "https://homeassistant.example.com",
                            "description": "Home automation virtual machine",
                            "proxmoxNode": "pve",
                            "proxmoxVMID": 100,
                        }
                    },
                ]
            },
            {
                "Applications": [
                    {
                        "Forgejo": {
                            "icon": "forgejo.png",
                            "href": "https://git.example.com",
                            "description": "Self-hosted Git service",
                            "widget": {
                                "type": "gitea",
                                "url": "https://git.example.com",
                                "key": "{{HOMEPAGE_VAR_FORGEJO_API_KEY}}",
                            },
                            "server": "my-docker",
                            "container": "forgejo",
                        }
                    },
                    {
                        "Linkwarden": {
                            "icon": "linkwarden.png",
                            "href": "https://links.example.com",
                            "description": "Bookmarks and reading list",
                            "siteMonitor": "https://links.example.com",
                        }
                    },
                ]
            },
        ],
        "bookmarks": [  # Rendered as bookmarks.yaml; compact links grouped separately from services.
            {
                "Development": [
                    {"GitHub": {"abbr": "GH", "href": "https://github.com/"}},
                    {"Python": {"abbr": "PY", "href": "https://docs.python.org/3/"}},
                ]
            },
        ],
        "widgets": [  # Rendered as widgets.yaml; these are global header widgets, not service widgets.
            {"datetime": {"text_size": "xl", "format": {"dateStyle": "long", "timeStyle": "short"}}},
            {"resources": {"cpu": True, "memory": True, "disk": "/"}},
            {"search": {"provider": "duckduckgo", "target": "_blank"}},
        ],
        "glances": {  # Optional host Glances web service used by the Host metrics service card above.
            "bind_address": "172.17.0.1",  # Docker host-gateway address used by the Homepage container.
            "port": 61208,  # Glances web API port; allow access only from trusted local containers.
        },
        "docker": {  # docker.yaml: use a separate read-only socket proxy, never the raw Docker socket.
            "my-docker": {
                "host": "host.docker.internal",  # Proxy endpoint reachable through this container's host-gateway mapping.
                "port": 2375,  # Proxy must listen on the Docker bridge gateway, not only host loopback.
            },
        },
        "kubernetes": {  # kubernetes.yaml: explicitly disabled until a kubeconfig/service account is mounted.
            "mode": "disabled",
        },
        "proxmox": {  # proxmox.yaml: API token identifier and secret are injected from the encrypted vault.
            "pve": {
                "url": "https://proxmox.example.com:8006",
                "token": "{{HOMEPAGE_VAR_PROXMOX_TOKEN_ID}}",
                "secret": "{{HOMEPAGE_VAR_PROXMOX_TOKEN_SECRET}}",
            },
        },
        # Do not add docker until a restricted Docker socket proxy is available; this task does not mount the Docker socket.
        # Add kubernetes only after its kubeconfig/service-account access is deliberately mounted for Homepage.
        # Add proxmox only with a separately managed API token; put its secret in the encrypted vault, never here.
    },
}
```

This is a working starting point rather than a list of empty placeholders: services, bookmarks and widgets are lists because Homepage expects YAML sequences for those files. Homepage uses its Gitea widget for Forgejo; the widget reads its API key from the encrypted HOMEPAGE_VAR_FORGEJO_API_KEY environment value shown below. The Glances service is enabled by the glances mapping and is queried through host.docker.internal.

Docker discovery uses a separately deployed read-only socket proxy at the Docker host-gateway address (172.17.0.1:2375); this task never mounts the raw Docker socket. Restrict the proxy to read-only container inspection and firewall it to the Homepage bridge. Kubernetes is explicitly disabled because this task does not mount a kubeconfig or service-account token. Proxmox discovery is configured with a token ID and token secret referenced through Homepage variables; both values are stored in the encrypted vault and prompted by the service wizard.

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.homepage` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "environment": {
    "HOMEPAGE_VAR_MINIFLUX_API_KEY": "REPLACE_WITH_MINIFLUX_API_KEY",
    "HOMEPAGE_VAR_FORGEJO_API_KEY": "REPLACE_WITH_FORGEJO_API_KEY",
    "HOMEPAGE_VAR_PORTAINER_API_KEY": "REPLACE_WITH_PORTAINER_API_KEY",
    "HOMEPAGE_VAR_PAPERLESS_API_KEY": "REPLACE_WITH_PAPERLESS_API_KEY",
    "HOMEPAGE_VAR_LINKWARDEN_API_KEY": "REPLACE_WITH_LINKWARDEN_API_KEY",
    "HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY": "REPLACE_WITH_OPENWEATHERMAP_API_KEY",
    "HOMEPAGE_VAR_PROXMOX_TOKEN_ID": "REPLACE_WITH_PROXMOX_API_TOKEN_ID",
    "HOMEPAGE_VAR_PROXMOX_TOKEN_SECRET": "REPLACE_WITH_PROXMOX_API_TOKEN_SECRET"
  }
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`. Commands do not edit the vault automatically.

- HOMEPAGE_VAR_MINIFLUX_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_FORGEJO_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_PORTAINER_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_PAPERLESS_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_LINKWARDEN_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_PROXMOX_TOKEN_ID: create a dedicated Proxmox API token ID with read-only permissions.
- HOMEPAGE_VAR_PROXMOX_TOKEN_SECRET: copy the matching Proxmox API token secret at creation time.

Obtain externally issued API tokens and account names from their issuing application.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/homepage/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status homepage.service`; logs: `journalctl --user -u homepage.service`.
- Containers: `docker compose -f ~/.docker/homepage/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
