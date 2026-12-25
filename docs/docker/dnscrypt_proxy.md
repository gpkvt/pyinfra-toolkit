# DNSCrypt Proxy

DNSCrypt Proxy is an encrypted upstream DNS resolver. This task uses a multi-architecture DNSCrypt Proxy image and listens on an alternate local port rather than claiming host port 53.

## Complete host configuration

\`\`\`python
docker = {
    "dnscrypt_proxy": {
        "image": "klutchell/dnscrypt-proxy:latest",  # DNSCrypt Proxy multi-architecture image and tag.
        "port": 5353,  # Loopback resolver TCP/UDP host port; container listens on 5053.
        "listen_address": "127.0.0.1",  # Host bind address; only loopback IPv4/IPv6 is accepted.
        "timezone": "UTC",  # IANA timezone for resolver container.
    },
}
\`\`\`

## Operations and maintenance

- DNS TCP/UDP: 127.0.0.1:5353 by default, mapped to container port 5053.
- Configure a local client or DNS forwarder to use this endpoint explicitly; it does not change system DNS or DHCP settings.
- Host port 53 is not claimed by default. Change the port only after checking existing DNS listeners.
- Resolver/server selection comes from the image's bundled configuration. Review its upstream providers and privacy policy; DNS queries still expose metadata to the chosen encrypted-DNS provider.
- The resolver has no durable query database; no Docker-managed volume is used. Use an explicit image tag for controlled updates.

Setup wizard: ./scripts/docker/dnscrypt_proxy.py. Review its preview, use --write to save host configuration, then run a pyinfra dry run before deployment.
