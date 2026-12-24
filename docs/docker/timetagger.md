# Timetagger

**Purpose:** Self-hosted time tracking and timesheet application.

**Enable and configure:** Add `docker.timetagger`. Options: `port` (8080) and `rfp_compatibility` (default `False`). The compatibility flag deploys a local launcher patch for a specific Firefox/Mullvad compatibility issue; it is opt-in.

**Required secret:** `secrets.docker.timetagger.credentials` must be a single-line `username:bcrypt-hash` value. It is written to `~/.docker/timetagger/.env` with mode `0600` and excluded from Compose diffs.

**Optional configuration and integrations:** Enable `rfp_compatibility` only when the affected browser compatibility behavior is needed. The patch is deployed as a separate helper file and triggers service reconciliation when changed.

**Persistent data:** `~/.docker/timetagger/` (application data and private `.env`).

**Maintenance:** Back up the application data directory and preserve the credential hash in the vault. If disabling the compatibility patch, recreate/reconcile the container as documented so the upstream launcher is restored.

## Populate with the service wizard

Run `./scripts/docker/timetagger.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "timetagger": {
        "port": 8080,  # Host web interface port.
        "rfp_compatibility": False,  # Opt-in Firefox/Mullvad compatibility patch.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.timetagger` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "credentials": "REPLACE_USERNAME:REPLACE_WITH_BCRYPT_HASH"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- credentials: install `apache2-utils`, then run `read -rsp 'Password: ' PASSWORD; echo; htpasswd -bnBC 12 YOUR_USERNAME "$PASSWORD"` and store `YOUR_USERNAME:<bcrypt-hash>`. The password is entered interactively and is not printed.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/timetagger/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status timetagger.service`; logs: `journalctl --user -u timetagger.service`.
- Containers: `docker compose -f ~/.docker/timetagger/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
