# Dropbear lightweight SSH

Dropbear is a compact SSH server. This task deploys the `tozd/dropbear` container for an additional SSH endpoint; it does not replace or reconfigure the host's OpenSSH service.

## Enable and configure

Add to local host data under `docker`:

```python
"dropbear": {
    "image": "tozd/dropbear:alpine-322",  # Dropbear image/tag.
    "port": 2222,  # Host TCP port; defaults to loopback only.
    "listen_address": "127.0.0.1",  # Host bind address; only loopback IPv4/IPv6 is accepted.
    "authorized_keys": ["ssh-ed25519 AAAA_REPLACE_WITH_PUBLIC_KEY user@host"],  # Explicit SSH public keys; never put private keys here.
},
```

At least one valid public key is required. Password authentication is disabled by the generated `DROPBEAR_CONFIG=-R -s`; the image generates host keys on first start. Do not configure this service with an empty or shared key list.

## Endpoint and storage

- SSH TCP: `127.0.0.1:2222` by default, mapped to container port 22.
- Persistent host keys and authorized keys: `~/.docker/dropbear/`
- Authorized key file is managed from host data and mounted read-only into the container; host key directory remains persistent.

Use `ssh -p 2222 user@127.0.0.1` for local testing, adjusting the username to the container image's supported account. Publish the endpoint through a trusted VPN or explicit firewall policy if remote access is needed. Verify the image's account/permissions and SSH host-key fingerprint before production use; do not expose the container's SSH port publicly without a reviewed access policy.
