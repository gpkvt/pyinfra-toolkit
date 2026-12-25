# Postfix outbound SMTP relay

This task deploys a Postfix relay for trusted application containers. It is not a full public mail server, does not provide end-user authenticated SMTP submission, and should not receive mail from arbitrary Internet hosts.

## Server role integration

Postfix is an optional outbound SMTP relay that can complement server-hosted applications. See the [server role guide](../server-examples.md) for host firewall, SSH, VPN and Nginx configuration; this relay remains separately configured under `docker.postfix`.

## Complete host configuration

```python
docker = {
    "postfix": {
        "image": "ghcr.io/bokysan/postfix:latest",  # Postfix relay image and tag.
        "port": 1587,  # Loopback SMTP host port mapped to container submission port 587.
        "hostname": "mailrelay.example.invalid",  # Fully qualified relay hostname.
        "relayhost": "smtp.example.invalid:587",  # Optional upstream SMTP host:port; empty attempts direct delivery.
        "allowed_sender_domains": "example.invalid",  # Space-separated allowed sender domains.
        "mynetworks": "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",  # Trusted source CIDRs; narrow to actual relay clients.
    },
}
```

## Encrypted secrets

Optional upstream authentication values belong in hosts.YOUR_HOST.docker.postfix:

```json
{
    "relayhost_username": "REPLACE_WITH_SMTP_USERNAME",
    "relayhost_password": "REPLACE_WITH_SMTP_PASSWORD"
}
```

Configure both values together. The relay uses the private mode-0600 Compose .env.

## Operations and maintenance

- SMTP submission: 127.0.0.1:1587 maps to container port 587.
- Queue/spool: ~/.docker/postfix/data/.
- The endpoint binds to loopback. Configure local applications to relay mail through it or attach it to a specifically trusted Docker network and narrow mynetworks.
- Align sender-domain restrictions and SPF/DKIM/DMARC with the upstream delivery path. Do not open SMTP ports to the Internet or use it for inbound public mail.

Setup wizard: ./scripts/docker/postfix.py. Review its preview, use --write to save host configuration/vault, then run a pyinfra dry run before deployment.
