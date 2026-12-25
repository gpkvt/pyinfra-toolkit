# Redis

**Purpose:** Standalone Redis key-value store, cache and queue backend. Enable with `docker.redis`. Data uses a persistent host bind mount at `~/.docker/redis/data/` and AOF persistence.

## Host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Every option has an inline comment.

```python
docker = {
    "redis": {
        "image": "redis:7-alpine",  # Redis image/tag; review major upgrades and persistence compatibility.
        "port": 6379,  # Loopback host port for Redis protocol.
        "password_enabled": True,  # Require encrypted docker.redis.password; set False only on trusted isolated networks.
    },
}
```

## Encrypted secrets

When `password_enabled` is true (default), store `password` at `hosts.<inventory-host>.docker.redis` in the encrypted vault. Use at least 16 characters, ideally generated randomly. The password is supplied to Redis via the private .env and its startup command; do not use this standalone instance as a publicly accessible cache.

## Access and operations

Redis binds to `127.0.0.1:6379`. Data is stored under `~/.docker/redis/data/`. Status/logs: `systemctl --user status redis.service`, `journalctl --user -u redis.service`. Back up AOF/data and encrypted secrets. Applications should use separate ACL users and least-privilege credentials when appropriate; the configured password is the bootstrap/default protection.

See [Docker lifecycle](../docker.md), [service catalog](../docker-services.md) and [secrets](../secrets.md).
