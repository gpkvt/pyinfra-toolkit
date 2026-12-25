# Fail2ban host intrusion prevention

Fail2ban watches configured authentication logs and updates firewall rules to temporarily block abusive source addresses. The container uses `ghcr.io/crazy-max/fail2ban`, host networking and `NET_ADMIN`/`NET_RAW` because its firewall actions must affect the host network namespace. Host logs are mounted read-only.

## Enable and configure

Add to local host data under `docker`:

```python
"fail2ban": {
    "image": "ghcr.io/crazy-max/fail2ban:latest",  # Fail2ban image/tag.
    "ignoreip": "127.0.0.1/8 ::1 192.0.2.10",  # Loopback and trusted admin source IP/CIDRs excluded from bans; replace example with your actual admin source.
    "sshd_enabled": True,  # Enable SSH jail; requires /var/log/auth.log or a reviewed journald configuration.
    "maxretry": 5,  # Failed login attempts before ban.
    "findtime": "10m",  # Count failures within this duration.
    "bantime": "1h",  # Ban duration.
},
```

The task generates `~/.docker/fail2ban/data/jail.d/sshd.local`. Persistent configuration and ban database are under `~/.docker/fail2ban/data/`; add custom `.local` jail files there. Host logs at `/var/log` and `/var/log/journal` are read-only bind mounts.

## Security and operations

**This service can block real host traffic.** Before enabling it, add the current remote management IP and trusted networks to `ignoreip`, confirm your SSH authentication logs exist, and retain console/out-of-band recovery access. Incorrect jail thresholds or a missing allowlist can lock administrators out. On Debian/Ubuntu hosts without `/var/log/auth.log`, configure rsyslog or use a reviewed journald backend/image setup; do not assume the SSH jail works on journal-only systems.

Fail2ban uses host networking and elevated firewall capabilities by design. It does not expose a listening web port. Rules and ban state are retained; service retirement stops/removes the managed container but preserves its configuration/data. Docker-published container traffic may require a separate `DOCKER-USER`/nftables forward jail; the generated default SSH jail targets host `INPUT` only. Do not rely on UFW alone to filter Docker-published ports.
