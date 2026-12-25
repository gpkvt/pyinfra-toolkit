# Icinga 2 with Icinga Web 2

This starter single-node stack deploys Icinga 2, Icinga Web 2 and MariaDB. It does not install agents, configure host/service checks or deploy Icinga DB/Redis.

## Complete host configuration

\`\`\`python
docker = {
    "icinga": {
        "icinga_image": "icinga/icinga2:latest",  # Icinga 2 core image and tag.
        "web_image": "icinga/icingaweb2:latest",  # Icinga Web 2 image and tag.
        "database_image": "mariadb:11",  # MariaDB image and major version.
        "api_port": 5665,  # Loopback Icinga API host port.
        "web_port": 8032,  # Loopback Icinga Web UI host port.
    },
}
\`\`\`

## Encrypted secrets

Store these values at hosts.<inventory-host>.docker.icinga in the encrypted vault:

\`\`\`json
{
    "web_admin_password": "REPLACE_WITH_STRONG_RANDOM_PASSWORD",
    "database_password": "REPLACE_WITH_DISTINCT_STRONG_PASSWORD",
    "database_root_password": "REPLACE_WITH_ANOTHER_STRONG_PASSWORD"
}
\`\`\`

All passwords must be at least 16 characters and unique. They are rendered into a private mode-0600 Compose .env.

## Operations and maintenance

- Icinga Web 2: http://127.0.0.1:8032 (initial user icingaadmin).
- Icinga API: 127.0.0.1:5665, not exposed to the public network.
- Persistent state: ~/.docker/icinga/icinga2/, ~/.docker/icinga/icingaweb/ and ~/.docker/icinga/db/.
- The official Icinga 2 image generates an API root user's password on first setup. Configure Icinga Web's monitoring backend with that generated account through its setup/UI or persistent config; do not copy it to plaintext inventory or logs.
- Keep web/API ports loopback-only and publish the web UI through a trusted reverse proxy/VPN. Back up the entire data tree and encrypted vault.

See the [official Icinga container setup](https://icinga.com/docs/icinga-2/latest/doc/02-installation/For-Container/) and [Icinga Web image guide](https://github.com/Icinga/docker-icingaweb2).

Setup wizard: ./scripts/docker/icinga.py. Review its preview, use --write to save host configuration/vault, then run a pyinfra dry run before deployment.
