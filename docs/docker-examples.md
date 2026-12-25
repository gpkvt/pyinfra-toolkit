# Docker configuration samples

Each application sample is a standalone host-data fragment. Combine selected entries into one `docker` mapping. Replace example domains and verify ports for the target. For required credentials, use the [encrypted vault](secrets.md#supported-top-level-keys).

- **Applications** — all supported Docker service keys
- **Lifecycle** — installation, battery monitor, Sablier and retirement
- **Endpoints** — manual proxy sites and DNS-01 certificates

## Applications

??? example "AdGuard Home"

    The web UI uses web_port. DNS uses host networking. Review existing listeners and who can reach the resolver.

    ```python
    docker = {
        "adguard_home": {"web_port": 3001},
    }
    ```

??? example "AppFlowy"

    Set up the AppFlowy credentials in the encrypted vault.

    ```python
    docker = {
        "appflowy": {"domain": "appflowy.example.com", "port": 8026, "admin_email": "admin@example.com"},
    }
    ```

??? example "Home Assistant"

    Enable the official stable image and open `http://<host>:8123` for onboarding. See [Home Assistant](docker.md#home-assistant) for networking and persistence details.

    ```python
    docker = {
        "homeassistant": {},
    }
    ```

??? example "Firefly III"

    Set the Firefly III database, application and cron credentials in the vault. The example leaves FinTS bank synchronization off.

    ```python
    docker = {
        "firefly-iii": {"domain": "finance.example.com", "port": 8023, "fints_bank_sync": "off"},
    }
    ```

??? example "Forgejo"

    Enable ssh_server and set ssh_port only if you intend to publish Git over SSH.

    ```python
    docker = {
        "forgejo": {"domain": "git.example.com", "port": 8027, "ssh_server": False},
    }
    ```

??? example "Grav"

    This uses the stable channel with scheduled jobs enabled.

    ```python
    docker = {
        "grav": {"port": 8080, "channel": "stable", "scheduler": True},
    }
    ```

??? example "Homepage"

    Store widget API keys in the encrypted vault. See [Linkwarden sync commands](command-reference.md#linkwarden-bookmarks) to populate bookmarks.

    ```python
    docker = {
        "homepage": {
            "domain": "home.example.com",  # Allowed dashboard hostname.
            "port": 8020,  # Loopback web interface port.
            "settings": {"title": "Home Lab", "theme": "dark"},  # Dashboard title and theme.
            "services": [{"Infrastructure": [{"Proxmox": {"href": "https://proxmox.example.com:8006"}}]}],  # Service groups and links.
            "bookmarks": [{"Development": [{"GitHub": {"abbr": "GH", "href": "https://github.com/"}}]}],  # Compact bookmark group.
            "widgets": [{"resources": {"cpu": True, "memory": True, "disk": "/"}}],  # Header resource widget.
        },
    }
    ```

    See [the complete Homepage configuration example](docker/homepage.md) for service widgets, encrypted API-key injection, Glances and integration prerequisites.

??? example "Huginn"

    The domain is required. Set the database and application credentials in the vault.

    ```python
    docker = {
        "huginn": {"domain": "automate.example.com", "port": 8028, "enable_smokescreen": True},
    }
    ```

??? example "Linkwarden"

    Populate the vault first. The example omits bookmark ID 42 from Homepage synchronization.

    ```python
    docker = {
        "linkwarden": {"domain": "links.example.com", "port": 8021, "blacklist": [42]},
    }
    ```

??? example "MDMesh"

    Use a public HTTPS hostname and provision the [MDMesh vault fields](secrets.md#supported-top-level-keys). The endpoint stays available outside Sablier sessions.

    ```python
    docker = {
        "mdmesh": {"domain": "mdm.example.com", "port": 8030, "admin_email": "admin@example.com"},
    }
    ```

??? example "Miniflux"

    Set admin and database credentials in the vault. For an existing installation use its current PostgreSQL major version unless you have migrated the database.

    ```python
    docker = {
        "miniflux": {"domain": "rss.example.com", "port": 8015, "postgres_version": 16},
    }
    ```

??? example "Nextcloud with ONLYOFFICE"

    Set the public Nextcloud domain and put the PostgreSQL password, initial administrator username/password and ONLYOFFICE JWT secret in the encrypted vault under `docker.nextcloud`. Configure the ONLYOFFICE connector in Nextcloud after startup with the matching JWT secret. Publish both endpoints only through trusted HTTPS reverse-proxy routes. See [Nextcloud with ONLYOFFICE](docker.md#nextcloud-with-onlyoffice).

    ```python
    docker = {
        "nextcloud": {"domain": "cloud.example.com", "port": 8029, "onlyoffice_port": 8090},
    }
    ```

??? example "NocoDB"

    Set the public application URL with its scheme.

    ```python
    docker = {
        "nocodb": {"domain": "https://db.example.com", "port": 8019},
    }
    ```

??? example "Paperless-ngx"

    Use the target user's actual numeric UID and GID. Set the database password and application secret in the vault.

    ```python
    docker = {
        "paperless": {"domain": "docs.example.com", "port": 8022, "uid": 1000, "gid": 1000},
    }
    ```

??? example "Portainer"

    Restrict access to trusted administrators because this service controls Docker.

    ```python
    docker = {
        "portainer": {"port": 9000},
    }
    ```

??? example "Snipe-IT"

    Set the database credentials and persistent application key in the vault.

    ```python
    docker = {
        "snipe-it": {"domain": "assets.example.com", "port": 8025},
    }
    ```

??? example "TasmoAdmin"

    Set the published web port.

    ```python
    docker = {
        "tasmoadmin": {"port": 8016},
    }
    ```

??? example "TimeTagger"

    Set TimeTagger credentials in the vault. The experimental Firefox compatibility patch is off.

    ```python
    docker = {
        "timetagger": {"port": 8014, "rfp_compatibility": False},
    }
    ```

??? example "Vaultwarden"

    Use the HTTPS application URL. If enabling the admin interface, store the Argon2 PHC token hash in the vault.

    ```python
    docker = {
        "vaultwarden": {"domain": "https://vault.example.com", "port": 8018},
    }
    ```

??? example "Wallabag"

    Use the public application URL with its scheme.

    ```python
    docker = {
        "wallabag": {"domain": "https://read.example.com", "port": 8017},
    }
    ```

??? example "WG-Easy"

    The UI binds to loopback. WireGuard uses UDP 51820. Set the public VPN endpoint in the initial setup wizard.

    ```python
    docker = {
        "wg-easy": {"ui_port": 51821, "sablier": {"enabled": False}},
    }
    ```


??? example "Grafana"

    Keep the dashboard loopback-only by default and store its administrator password in the encrypted vault.

    ```python
    docker = {
        "grafana": {
            "image": "grafana/grafana:latest",  # Grafana image/tag.
            "port": 8031,  # Loopback UI port.
            "admin_user": "admin",  # Initial admin username.
        },
    }
    ```

??? example "Prometheus"

    The default scrape configuration monitors Prometheus itself; add targets and exporters in the tracked config source.

    ```python
    docker = {
        "prometheus": {
            "image": "prom/prometheus:latest",  # Prometheus image/tag.
            "port": 9090,  # Loopback query/UI port.
            "retention": "15d",  # TSDB retention duration.
        },
    }
    ```

??? example "Redis"

    Authentication is enabled by default and uses the encrypted vault password. Disable it only on an isolated trusted network.

    ```python
    docker = {
        "redis": {
            "image": "redis:7-alpine",  # Redis image/tag.
            "port": 6379,  # Loopback Redis protocol port.
            "password_enabled": True,  # Require vault-backed password.
        },
    }
    ```

??? example "RabbitMQ"

    Store the bootstrap username/password in the encrypted vault and create separate application users/vhosts.

    ```python
    docker = {
        "rabbitmq": {
            "image": "rabbitmq:4-management",  # Broker image with management UI.
            "amqp_port": 5672,  # Loopback AMQP port.
            "management_port": 15672,  # Loopback management UI port.
        },
    }
    ```

??? example "Icinga 2 with Icinga Web 2"

    This is a starter core/Web/MariaDB stack. First-run Icinga API credentials and monitoring backend setup remain manual.

    ```python
    docker = {
        "icinga": {
            "icinga_image": "icinga/icinga2:latest",  # Icinga 2 core image/tag.
            "web_image": "icinga/icingaweb2:latest",  # Icinga Web image/tag.
            "database_image": "mariadb:11",  # MariaDB image/major version.
            "api_port": 5665,  # Loopback API port.
            "web_port": 8032,  # Loopback Web UI port.
        },
    }
    ```

??? example "Munin"

    Configure monitored Munin Node hosts; this task deploys the master and graph UI only.

    ```python
    docker = {
        "munin": {
            "image": "dockurr/munin:latest",  # Munin master image/tag.
            "port": 8033,  # Loopback graph UI port.
            "nodes": "server:192.0.2.10,nas:192.0.2.20",  # Node name:address[:port] list.
            "timezone": "UTC",  # IANA timezone.
        },
    }
    ```

??? example "Postfix outbound relay"

    This is a local outbound relay only. Narrow trusted source networks and configure upstream SMTP credentials in the encrypted vault if needed.

    ```python
    docker = {
        "postfix": {
            "image": "ghcr.io/bokysan/postfix:latest",  # Relay image/tag.
            "port": 1587,  # Loopback host submission port.
            "hostname": "mailrelay.example.invalid",  # Postfix hostname.
            "relayhost": "smtp.example.invalid:587",  # Optional upstream host:port.
            "allowed_sender_domains": "example.invalid",  # Space-separated sender domains.
            "mynetworks": "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",  # Trusted source CIDRs.
        },
    }
    ```

??? example "Mosquitto MQTT"

    MQTT authentication is mandatory. Store username/password in encrypted secrets; anonymous access is disabled.

    ```python
    docker = {
        "mosquitto": {
            "image": "eclipse-mosquitto:2",  # Official Mosquitto image/tag.
            "port": 1883,  # Loopback MQTT TCP port.
            "listen_address": "127.0.0.1",  # Loopback bind only.
        },
    }
    ```

??? example "DNSCrypt Proxy"

    Configure the local system resolver or a DNS forwarder separately. This task does not change host DNS or DHCP settings.

    ```python
    docker = {
        "dnscrypt_proxy": {
            "image": "klutchell/dnscrypt-proxy:latest",  # Multi-architecture DNSCrypt image/tag.
            "port": 5353,  # Alternate loopback DNS TCP/UDP port.
            "listen_address": "127.0.0.1",  # Loopback bind only.
            "timezone": "UTC",  # IANA timezone.
        },
    }
    ```

??? example "Dropbear SSH"

    Requires one or more valid public keys. Password authentication is disabled; the endpoint binds to loopback by default.

    ```python
    docker = {
        "dropbear": {
            "image": "tozd/dropbear:alpine-322",  # Dropbear image/tag.
            "port": 2222,  # Loopback SSH port mapped to container port 22.
            "listen_address": "127.0.0.1",  # Loopback bind only.
            "authorized_keys": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 user@host"],  # Replace with real public key.
        },
    }
    ```

??? example "Fail2ban"

    The container uses host networking and NET_ADMIN/NET_RAW to alter host firewall rules. Its SSH jail is disabled until explicitly enabled; add admin IPs to ignoreip and verify auth.log before activation.

    ```python
    docker = {
        "fail2ban": {
            "image": "ghcr.io/crazy-max/fail2ban:latest",  # Fail2ban image/tag.
            "ignoreip": "127.0.0.1/8 ::1",  # Trusted IPs/CIDRs excluded from bans.
            "sshd_enabled": False,  # Enable only after confirming auth.log and trusted admin allowlist.
            "maxretry": 5,  # Failed logins before ban.
            "findtime": "10m",  # Failure window.
            "bantime": "1h",  # Ban duration.
        },
    }
    ```

## Lifecycle and endpoints

??? example "Docker installation"

    Set docker_install to False when Docker and the Compose plugin are managed separately. An application entry selects the service.

    ```python
    docker_install = True
    docker = {"forgejo": {"port": 8027}}
    ```

??? example "Battery monitor"

    Use actual container names. Choose the battery monitor for this example and leave Sablier disabled.

    ```python
    docker_power_monitor = True
    docker_power_save = ["forgejo"]
    docker_sablier = {"enabled": False}
    ```

??? example "Sablier"

    The global settings enable a 15-minute on-demand session. The service settings select the Compose services enrolled in that session. Configure matching Caddy routes and see [Sablier lifecycle options](docker.md#sablier).

    ```python
    docker_power_monitor = False
    docker_sablier = {
        "enabled": True,
        "default_duration": "15m",
        "provider_strategy": "pause",
        "strategy": "dynamic",
    }
    docker = {
        "forgejo": {
            "domain": "git.example.com",
            "port": 8027,
            "sablier_services": ["forgejo"],
            "sablier": {"enabled": True},
        },
    }
    ```

??? example "Caddy and Dehydrated"

    This manual site proxies an existing local HTTP service. Use a hostname and DNS zone you control and set the Hetzner API token in the encrypted vault. See [certificate discovery and wildcard parameters](configuration.md#caddy-and-sablier).

    ```python
    caddy_enabled = True
    caddy_config = {
        "status.example.com": {"encode": "gzip", "reverse_proxy": "127.0.0.1:8081"},
    }
    dehydrated_auto_domains = True
    dehydrated_zones = ["example.com"]
    dehydrated_blacklist = ["internal.example.com"]
    ```

??? example "Retire the final managed service"

    To retire one service, remove only its key from the existing mapping. Use the empty mapping when retiring all configured Docker applications. Review the full deployment dry run for obsolete containers. Cleanup preserves persistent data. See [service removal](docker.md#removing-configured-services).

    ```python
    docker = {}
    ```
