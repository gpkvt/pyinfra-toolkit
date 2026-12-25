# Fail2ban host intrusion prevention

Fail2ban watches configured authentication logs and updates firewall rules to temporarily block abusive source addresses. The container uses host networking and NET_ADMIN/NET_RAW because its firewall actions must affect the host namespace. Host logs are mounted read-only.

## Complete host configuration

\`\`\`python
docker = {
    "fail2ban": {
        "image": "ghcr.io/crazy-max/fail2ban:latest",  # Fail2ban image and tag.
        "ignoreip": "127.0.0.1/8 ::1",  # Trusted IPs/CIDRs excluded from bans; add your admin source carefully.
        "sshd_enabled": False,  # Enable SSH jail only after confirming auth logs and adding trusted admin IPs to ignoreip.
        "maxretry": 5,  # Failed SSH logins allowed within findtime before ban.
        "findtime": "10m",  # Fail2ban failure-counting window.
        "bantime": "1h",  # Fail2ban ban duration.
    },
}
\`\`\`

## Operations and maintenance

- No published web port; host network and firewall capabilities are required.
- Persistent config and ban database: ~/.docker/fail2ban/data/. Host /var/log is mounted read-only.
- The generated SSH jail targets host INPUT. It is disabled by default; enable it only after confirming the log path and allowlist. It does not automatically protect Docker-published app ports; those need a reviewed DOCKER-USER/nftables forward jail.
- **This service can block real host traffic.** Before enabling it, add the current remote management IP/trusted networks to ignoreip, confirm authentication logs exist and retain console/out-of-band recovery access. Incorrect jail thresholds or a missing allowlist can lock administrators out.
- Debian/Ubuntu hosts without /var/log/auth.log need rsyslog or a reviewed journald setup; do not assume the SSH jail works on journal-only systems.
- Fail2ban requires host networking and elevated firewall capabilities by design. Service retirement preserves its config and data.

Setup wizard: ./scripts/docker/fail2ban.py. Review its preview, use --write to save host configuration, then run a pyinfra dry run before deployment.
