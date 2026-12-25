# Redis

Redis is a standalone key-value store, cache and queue backend. Persistence uses AOF and a host bind mount.

## Complete host configuration

```python
docker = {
    "redis": {
        "image": "redis:7-alpine",  # Redis image/tag; review major upgrades and persistence compatibility.
        "port": 6379,  # Loopback Redis protocol host port.
        "password_enabled": True,  # Require encrypted Redis password; disable only on isolated trusted networks.
    },
}
```

## Encrypted secrets

When password_enabled is true (default), store password at hosts.<inventory-host>.docker.redis in the encrypted vault. If it is false, the wizard skips credential prompts and the task omits requirepass; use that mode only on an isolated trusted network:

```json
{
    "password": "REPLACE_WITH_AT_LEAST_16_URL_SAFE_CHARACTERS"
}
```

## Operations and maintenance

- Redis TCP: 127.0.0.1:6379 by default.
- Data/AOF: ~/.docker/redis/data/.
- Status/logs: systemctl --user status redis.service and journalctl --user -u redis.service.
- The bootstrap password is not a replacement for application ACLs; create separate least-privilege users when needed.
- Never expose the unauthenticated instance to the public Internet. Back up AOF/data and encrypted secrets together.

Setup wizard: ./scripts/docker/redis.py. Review its preview, use --write to save host configuration/vault, then run a pyinfra dry run before deployment.
