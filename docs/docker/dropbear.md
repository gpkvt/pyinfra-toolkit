# Dropbear lightweight SSH

Dropbear is a compact SSH server for an additional endpoint; it does not replace or reconfigure host OpenSSH.

## Server role integration

The server role includes a separate native [OpenSSH server](../server-examples.md#openssh-server). Dropbear is an optional additional SSH endpoint and does not replace OpenSSH. See the [server role guide](../server-examples.md) for the combined firewall, VPN, SSH and Nginx configuration.

## Complete host configuration

```python
docker = {
    "dropbear": {
        "image": "tozd/dropbear:alpine-322",  # Dropbear image and release tag.
        "port": 2222,  # Loopback SSH TCP host port mapped to container port 22.
        "listen_address": "127.0.0.1",  # Host bind address; only loopback IPv4/IPv6 is accepted.
        "authorized_keys": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdefghijklmnopqrstuvwxyz0123456789 user@host"],  # SSH public keys only; never paste private keys.
    },
}
```

At least one valid public key is required. Password authentication is disabled by the generated DROPBEAR_CONFIG=-R -s; the image generates host keys on first start. Do not configure this service with an empty/shared key list.

## Operations and maintenance

- SSH TCP: 127.0.0.1:2222 by default, mapped to container port 22.
- Persistent host keys and authorized keys: ~/.docker/dropbear/.
- The authorized-key file is rendered from host data and mounted read-only; the host key directory remains persistent.
- Test the image's supported account and permissions and verify its SSH host-key fingerprint before use. Publish only through a trusted VPN/firewall policy; do not expose this default endpoint publicly.

Setup wizard: ./scripts/docker/dropbear.py. Review its preview, use --write to save host configuration, then run a pyinfra dry run before deployment.
