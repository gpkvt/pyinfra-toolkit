# Fail2ban system service

Fail2ban is installed and managed as a native Debian/Ubuntu system daemon, not as a Docker container. It reads authentication logs and uses the host firewall to temporarily block abusive source addresses. The task installs the distribution package, writes a managed jail drop-in, and enables the daemon.

## Server role integration

Fail2ban complements the server role's host firewall and [OpenSSH server](server-examples.md#openssh-server) configuration. Review the [server role guide](server-examples.md) and add trusted management addresses before enabling the SSH jail.

## Enable and configure

```python
fail2ban = {
    "enabled": True,  # Install and enable the native Fail2ban system service.
    "ignoreip": "127.0.0.1/8 ::1 192.0.2.10",  # Trusted admin source IPs/CIDRs excluded from bans; replace example address.
    "sshd_enabled": True,  # Enable the built-in SSH jail; verify sshd and systemd journal logging are active.
    "maxretry": 5,  # Failed logins allowed in the findtime window before ban.
    "findtime": "10m",  # Failed-login observation window (s, m, h, d or w).
    "bantime": "1h",  # Ban duration (s, m, h, d or w).
}
```

All settings are validated before deployment. Bans apply to port 22 and to the `Port` set in `server.ssh.options` or `portable_preferences.sshd`. If you change the SSH port outside the toolkit, set `port` for the `[sshd]` jail in a separate file whose name sorts after `pyinfra-toolkit.local` in `/etc/fail2ban/jail.d/`. `sshd_enabled` defaults to true when Fail2ban is enabled; configure trusted administrator addresses in `ignoreip` before applying an SSH jail to avoid locking yourself out. Fail2ban manages `/etc/fail2ban/jail.d/pyinfra-toolkit.local`; retain unrelated jail files. A changed jail drop-in triggers a daemon restart; unchanged configuration leaves the service running without restart.

## Operations

- Status: `sudo systemctl status fail2ban`
- Logs: `sudo journalctl -u fail2ban`
- Jail status: `sudo fail2ban-client status`
- SSH jail: `sudo fail2ban-client status sshd`
- Unban address: `sudo fail2ban-client set sshd unbanip <IP>`

The daemon applies host firewall rules and may block remote access. Review your trusted source IPs and ensure SSH log collection is available before enabling the SSH jail. See [Lockout recovery](lockout-recovery.md#fail2ban) if your address is banned.
