# Postfix outbound SMTP relay

This task deploys [Bokysan's Postfix relay image](https://github.com/bokysan/docker-postfix) as a local outbound mail relay for trusted application containers. It is not a full public mail server, does not provide end-user authenticated SMTP submission, and should not receive mail from arbitrary Internet hosts.

## Enable and configure

Add to the local host data under `docker`:

```python
"postfix": {
    "image": "ghcr.io/bokysan/postfix:latest",  # Postfix relay image/tag.
    "port": 1587,  # Loopback host port mapped to container SMTP submission port 587.
    "hostname": "mailrelay.example.com",  # Fully qualified Postfix hostname.
    "relayhost": "smtp.example.com:587",  # Upstream SMTP relay; empty attempts direct delivery.
    "allowed_sender_domains": "example.com",  # Allowed sender domains.
    "mynetworks": "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",  # Trusted source CIDRs; narrow to your application networks.
},
```

Optional upstream credentials belong in encrypted `hosts.<inventory-host>.docker.postfix`:

```json
{
    "relayhost_username": "REPLACE_WITH_SMTP_USERNAME",
    "relayhost_password": "REPLACE_WITH_SMTP_PASSWORD"
}
```

Configure both values together. The shared helper writes them to the private mode-0600 Compose `.env`. Do not use a relay account with broader permissions than needed.

## Endpoint and storage

- SMTP submission: `127.0.0.1:1587` on the host maps to port 587 in the container.
- Queue/spool state: `~/.docker/postfix/data/`.

The host endpoint binds to loopback only. Configure local applications to send mail through the relay, or attach the relay to a specifically trusted Docker network and restrict `mynetworks` to that network's CIDR. Keep sender-domain restrictions and SPF/DKIM/DMARC aligned with the upstream delivery path. Do not open SMTP ports to the Internet or use this as a general inbound mail server.
