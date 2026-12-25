# DNSCrypt Proxy

DNSCrypt Proxy is a local DNS resolver that encrypts and authenticates upstream DNS traffic using DNSCrypt and/or DNS-over-HTTPS, depending on the image's bundled resolver configuration. The task uses the multi-architecture `klutchell/dnscrypt-proxy` image.

## Enable and configure

Add to local host data under `docker`:

```python
"dnscrypt_proxy": {
    "image": "klutchell/dnscrypt-proxy:latest",  # DNSCrypt Proxy image/tag.
    "port": 5353,  # Alternate host resolver port; container listens on 5053 TCP and UDP.
    "listen_address": "127.0.0.1",  # Loopback only; prevents an open recursive resolver.
    "timezone": "UTC",  # IANA timezone.
},
```

## Endpoint and use

- DNS TCP/UDP: `127.0.0.1:5353` by default, mapped to container port 5053.
- Configure a local client or resolver forwarder to use this endpoint explicitly; it does not automatically replace system DNS or change DHCP settings.
- Host port 53 is intentionally not claimed by default. Change the port only after checking host resolver services and DNS listeners.

The resolver's upstream/server selection is provided by the image. Review upstream image configuration and privacy policy before relying on it; use an explicit image tag for controlled updates. DNS requests are sent to selected upstream encrypted-DNS providers, so resolver choice and query metadata remain a privacy consideration. This service has no durable query database; no Docker-managed volume is used.
