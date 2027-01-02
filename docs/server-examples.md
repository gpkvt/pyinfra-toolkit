# Server role configuration samples

Add the target names to an inventory group named `server` (for example, `server = ["web01"]`), then copy
`group_data/server.py.example` to `group_data/server.py`. The role is
opt-in: set `server["enabled"] = True`, then enable only the services
required by that host. Keep host-specific values in its host data file.

## Related server services

The server role combines host-level access and network policy with optional service deployments. Use the role's [OpenSSH server](#openssh-server) for the primary SSH daemon, and review these related service guides before enabling additional endpoints or mail delivery:

- [Dropbear SSH](dropbear.md) — optional native lightweight secondary SSH daemon; it does not replace OpenSSH.
- [Fail2ban](fail2ban.md) — native host intrusion prevention for authentication logs; review trusted administrator addresses before enabling the SSH jail.
- [Postfix SMTP relay](docker/postfix.md) — loopback-only outbound relay for trusted applications, not a public inbound mail server.

The guides describe each service's own configuration and prerequisites. They are separate opt-in features; linking them here does not enable them automatically. Samba file exchange can also be selected through `server.samba.enabled`; it reuses the existing top-level `samba` settings.

## Firewall

The server firewall uses the existing UFW task. It denies unsolicited
incoming traffic, allows outgoing traffic and permits SSH by default before
activating UFW. When Nginx is enabled, TCP ports 80 and 443 are also allowed.
Additional rules use the same named UFW format as the general firewall
configuration:

```python
server["firewall"] = {
    "enabled": True,  # Install and enable UFW with deny-incoming defaults.
    "rules": {
        "admin-https": {"action": "Allow", "rule": "8443/tcp"},  # Permit an additional HTTPS listener.
    },  # Named rules are reconciled by the shared UFW task.
}
```

The default `ssh` rule follows `Port` in `server.ssh.options`. If one of your
rules already mentions that port, for example to restrict it to certain
addresses, the default rule stays at port 22. If SSH is not managed by the
role, replace the `ssh` rule yourself for a non-standard port. Changing the
port does not remove an old rule for the previous port. Review the effective UFW rules
and keep an existing management path available before deployment. See
[Lockout recovery](lockout-recovery.md) for a timed rollback and recovery steps.

## WireGuard VPN

Enable `server.vpn.enabled` and configure `wireguard_config` in the
applicable host data. Matching interface private keys and peer credentials
must be stored under `secrets.wireguard` in the encrypted vault. The role
deploys root-owned configuration files with mode 0640 and enables each
`wg-quick@INTERFACE` service at boot. It does not use the workstation VPN
logic that starts a client tunnel only when outside a local network.

Use the existing top-level `wireguard_config` mapping for server
interfaces. The role requires a non-empty interface mapping and matching
credentials in the encrypted vault:

```python
wireguard_config = {
    "wg0": {
        "interface": {
            "Address": ["10.80.0.1/24"],  # Server address on the private tunnel subnet.
            "ListenPort": 51820,  # UDP port exposed to VPN peers; also opened by the server firewall.
        },  # Written to /etc/wireguard/wg0.conf.
    },  # Interface names are limited to Linux WireGuard's 1-15 character format.
}
```

The encrypted vault contains the private key and peer records, not group data.
Place this entry under `shared` for all hosts or under `hosts.web01` for a
single host:

```json
{
  "shared": {
    "wireguard": {
      "wg0": {
        "privatekey": "<server-private-key>",
        "peers": [
          {
            "PublicKey": "<client-public-key>",
            "AllowedIPs": "10.80.0.2/32"
          }
        ]
      }
    }
  }
}
```

Use the client's public key and only the tunnel addresses/routes that peer
should reach. Add peer-specific keys such as `PresharedKey` only inside the
encrypted vault. Never commit real key material.

When a configured interface includes an integer `ListenPort`, the server
firewall automatically permits that UDP port. Review the resulting rule and
add custom rules for any additional VPN traffic or routing requirements. Keep endpoint addresses,
peer AllowedIPs, routing and DNS consistent with the intended topology.
Do not place private keys in group data. The role enables configured interfaces
but does not stop or remove unconfigured interfaces; retire old
`wg-quick@` services manually after verifying that they are role-managed.

## OpenSSH server

Enable `server.ssh.enabled` to install and start `openssh-server`. The
managed sshd drop-in defaults to public-key authentication, disables
password and keyboard-interactive authentication, denies root login,
disables empty passwords and X11 forwarding, and disables TCP forwarding.
Supported overrides are validated against the existing
`portable_preferences.sshd` schema (including `Port`, `MaxAuthTries`
and keepalive settings). Do not also define `portable_preferences.sshd` on the
same host: `server.ssh` owns that preference family and preflight rejects
ambiguous ownership.

**Before enabling this feature**, verify that the deployment account has a
working public-key login and that its key is present in
`ssh_authorized_keys`. The default policy can lock out password-only
accounts, and it denies root login, including for a deployment that connects
as `root`. If changing `Port`, keep the session open, verify
a login on the new port and then update `ssh_port` in the inventory. Where
systemd opens the SSH port (`ssh.socket`, such as Ubuntu 24.04), the role
updates the socket after the firewall. It stops before any change to the
socket if another program uses the new port.
The role does not remove existing users or authorized keys, but
`ssh_authorized_keys` removes unlisted keys of every configured user. Disabling a role
feature does not uninstall its package or stop a previously managed service.

## Nginx

Enable `server.nginx.enabled` to install and enable Nginx. Each key in
`server.nginx.sites` is a safe filename under
`/etc/nginx/sites-available/pyinfra-toolkit-*`; each value is the complete Nginx server-block
configuration text. The task creates a matching `pyinfra-toolkit-*` symlink in
`sites-enabled`, validates the resulting configuration with `nginx -t`,
and reloads Nginx only when a managed site file changes. It does not remove
the distribution's default site, unrelated virtual hosts or old site files whose
entries were removed from inventory.

```python
server["nginx"] = {
    "enabled": True,  # Install and enable Nginx.
    "sites": {
        "example": """server {
    listen 80;
    server_name example.test;
    location / {
        return 200 'managed by pyinfra-toolkit';
    }
}""",  # Complete Nginx server block; replace the example hostname and content.
    },  # Site names become files and symlinks; existing unrelated sites are preserved.
}
```

Do not put passwords, API tokens or private keys in site configuration.
Use protected files and application-specific secret mechanisms instead. If the
Docker Caddy reverse proxy is also enabled, disable it with
`caddy_enabled = False` or configure non-overlapping listen addresses/ports;
Nginx and Caddy cannot both bind the same public sockets.

## WG-Easy VPN management

WG-Easy is a Docker service and can be enabled as part of the server role with
`server.wg_easy.enabled`. The role adds the `wg-easy` service to the existing
Docker configuration and then uses the normal Docker installer, Sablier
lifecycle and service dispatcher. Existing `docker["wg-easy"]` options are
preserved; use them to customize the image or UI port. This does not enable
the host WireGuard role or alter existing `wireguard_config` interfaces.

```python
server["wg_easy"] = {
    "enabled": True,  # Enable the WG-Easy Docker VPN UI and its container lifecycle.
}
docker = {
    "wg-easy": {
        "image": "ghcr.io/wg-easy/wg-easy:15",  # Optional image override; pin a release for reproducible upgrades.
        "ui_port": 51821,  # Optional loopback-bound management UI port.
    },
}
```

WG-Easy publishes VPN traffic on UDP 51820 and its management UI on loopback
port 51821 by default. Configure the public endpoint and client networks in
the WG-Easy setup wizard, and expose UDP 51820 only where VPN clients need it.
Keep the UI behind trusted HTTPS proxy authentication or a VPN. Persistent
configuration remains in `~/.docker/wg-easy/`; role selection does not delete
data when disabled. See the [WG-Easy service guide](docker/wg-easy.md) for
backup and upgrade guidance.

## Preview and run

Preview the normal orchestrated deployment before applying it:

```bash
pyinfra inventory.py deploy.py --limit SERVER_HOST --dry --diff
pyinfra inventory.py deploy.py --limit SERVER_HOST --diff
```

Replace `SERVER_HOST` with an inventory target. Review firewall changes,
SSH access, VPN routing and Nginx syntax before applying. Direct task
invocation bypasses the role's configuration preflight and service gates;
use `deploy.py` for normal server-role deployment.

The role is additive and non-destructive: disabling a feature does not uninstall
its package, delete its UFW rules, stop an existing VPN interface or remove old
Nginx site files. Retire resources manually only after confirming ownership.
