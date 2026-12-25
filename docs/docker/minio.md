# MinIO

**Purpose:** Standalone S3-compatible object storage with a web console. This task deploys one MinIO server; it is intended for small/self-hosted use and is not a distributed, high-availability cluster.

**Enable and configure:** Add `docker.minio`. The default image is `quay.io/minio/minio:RELEASE.2025-09-06T17-38-46Z`; override `image` to select another compatible image. The S3 API binds to `127.0.0.1:9000` and the console to `127.0.0.1:9001`; configure `api_port` and `console_port` to change the host ports. Publish either through a trusted HTTPS reverse proxy or access through VPN; do not expose the root account publicly.

**Required secrets:** `root_user` and `root_password` under `secrets.docker.minio`. The root username must be at least 3 characters and the password at least 8; use strong randomly generated credentials. Credentials are injected into a private mode-`0600` project `.env` file and are not written into the Compose template or diffs.

**Persistent data:** Object data and MinIO configuration are stored at `~/.docker/minio/data/` using a host-directory bind mount. No Docker-managed named volumes are used.

**Maintenance:** Back up the data directory consistently and test restore procedures. Standalone MinIO is a single-node service, not an HA deployment; for critical data, use a supported distributed architecture and independent backups. Create least-privilege S3 users and policies for application access instead of sharing root credentials.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Each option has an inline comment.

```python
docker = {
    "minio": {
        "image": "quay.io/minio/minio:RELEASE.2025-09-06T17-38-46Z",  # Compatible MinIO image; override tag to control upgrades.
        "api_port": 9000,  # Host port for S3 API; binds to loopback.
        "console_port": 9001,  # Host port for web console; binds to loopback.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.minio` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "root_user": "REPLACE_WITH_ROOT_USERNAME",
  "root_password": "REPLACE_WITH_STRONG_PASSWORD"
}
```

Generate unique values locally, for example:

- `root_user`: `openssl rand -hex 10`
- `root_password`: `openssl rand -hex 32`

## Operations and maintenance

- Configure interactively: `./scripts/docker/minio.py --write --show-secrets` (preview by default; `--write` applies the reviewed host-data/vault changes).
- Status: `systemctl --user status minio.service`; logs: `journalctl --user -u minio.service`.
- Containers: `docker compose -f ~/.docker/minio/docker-compose.yml ps`.
- S3 endpoint: `http://127.0.0.1:9000`; Console: `http://127.0.0.1:9001` from the host or through a secured proxy.
- Store application access keys separately; rotate credentials and update clients during a reviewed maintenance window.
- Back up `~/.docker/minio/data/` and encrypted secrets. Do not remove the data directory when retiring the service.

See [Docker lifecycle](../docker.md), [Docker service catalog](../docker-services.md) and [Secrets management](../secrets.md).
