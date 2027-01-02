# Dropbear system service

Dropbear is a lightweight SSH server managed as a native Debian/Ubuntu system daemon, not as a Docker container. It provides an additional SSH endpoint and does not replace or reconfigure OpenSSH. The task installs the distribution package, writes a managed listener configuration, and installs explicitly configured public keys for root.

## Server role integration

The server role manages the primary [OpenSSH server](server-examples.md#openssh-server), firewall and VPN policy. Dropbear is an optional additional SSH endpoint and does not replace OpenSSH. See the [server role guide](server-examples.md) before exposing another SSH listener.

## Complete host configuration

```python
dropbear = {
    "enabled": True,  # Install and enable the native Dropbear SSH system service.
    "port": 2222,  # TCP listening port; use an alternate port if OpenSSH already listens on 22.
    "password_authentication": False,  # Allow password login only if explicitly required; public-key auth is the secure default.
    "authorized_keys": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 admin@host"],  # Root SSH public keys only; never put private keys here.
}
```

At least one valid public key is required when enabled. Password authentication is disabled by default using Dropbear's `-s` option. Keys are installed at `/root/.ssh/authorized_keys` with root ownership and mode 0600; the SSH endpoint therefore grants root access to listed keys. Dropbear host keys are generated and maintained by the distribution package. Review firewall rules and confirm the configured port is reachable only from intended networks before enabling the daemon.

## Operations and maintenance

- Status: `sudo systemctl status dropbear`
- Logs: `sudo journalctl -u dropbear`
- SSH: `ssh -p 2222 root@HOST`
- Authorized keys: `/root/.ssh/authorized_keys`
- Daemon config: `/etc/default/dropbear`

The task manages only its Dropbear defaults file and root authorized-key file; unrelated SSH configuration is preserved. A change to either managed file triggers a daemon restart; unchanged files do not. Disabling the feature stops future task configuration but does not automatically uninstall Dropbear or remove keys/configuration.

Setup is optional through the `dropbear.enabled` host/group setting. Review your firewall and keep a working alternative SSH session while changing remote SSH configuration. See [Lockout recovery](lockout-recovery.md).
