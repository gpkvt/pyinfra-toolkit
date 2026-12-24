# Vaultwarden

**Purpose:** Lightweight Bitwarden-compatible password manager server.

**Enable and configure:** Add `docker.vaultwarden`. Options: `image` (default `vaultwarden/server:latest`), `port` (8018) and `domain` (default `https://vaultwarden.21x9.org`).

**Optional secret:** `secrets.docker.vaultwarden.admin_token` is an optional Argon2 PHC hash for the administrative interface. Generate it using the upstream container's `/vaultwarden hash` command. The plaintext admin token must never be stored in inventory or the vault in place of the hash.

**Optional configuration and integrations:** Public signups and invitations are disabled by default. Keep the service behind HTTPS and verify WebSocket support in the reverse proxy for client synchronization. Enable administrative access only when needed and protect the admin endpoint.

**Persistent data:** `~/.docker/vaultwarden/`.

**Maintenance:** Back up the complete data directory and preserve the encryption/configuration keys. Verify backup restores before upgrading; client compatibility and database migrations should be checked against upstream release notes.

## Populate with the service wizard

Run `./scripts/docker/vaultwarden.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "vaultwarden": {
        "image": "vaultwarden/server:latest",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8018,  # Host web interface port.
        "domain": "https://vaultwarden.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.vaultwarden` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "admin_token": "REPLACE_WITH_ARGON2_PHC_HASH"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- admin_token: run `docker run --rm -it vaultwarden/server:latest /vaultwarden hash`, enter a strong token at the prompt, and store the resulting Argon2id PHC hash (never the plaintext token).

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/vaultwarden/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status vaultwarden.service`; logs: `journalctl --user -u vaultwarden.service`.
- Containers: `docker compose -f ~/.docker/vaultwarden/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
