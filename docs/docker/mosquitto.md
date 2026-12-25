# Mosquitto MQTT broker

Eclipse Mosquitto is an MQTT 5 / 3.1.1 / 3.1 message broker. The task uses the official image and requires username/password authentication; anonymous access is disabled.

## Complete host configuration

\`\`\`python
docker = {
    "mosquitto": {
        "image": "eclipse-mosquitto:2",  # Official Mosquitto image and tag.
        "port": 1883,  # Loopback MQTT TCP host port.
        "listen_address": "127.0.0.1",  # Host bind address; only loopback IPv4/IPv6 is accepted.
    },
}
\`\`\`

## Encrypted secrets

Store username and password at hosts.<inventory-host>.docker.mosquitto:

\`\`\`json
{
    "username": "REPLACE_WITH_MQTT_USERNAME",
    "password": "REPLACE_WITH_AT_LEAST_20_RANDOM_CHARACTERS"
}
\`\`\`

The password is injected through the private mode-0600 Compose .env. Startup regenerates the broker password file using mosquitto_passwd, then starts the broker. The secret is not embedded in Compose config or deployment logs.

## Operations and maintenance

- MQTT TCP: 127.0.0.1:1883 by default.
- Configuration: ~/.docker/mosquitto/config/mosquitto.conf; broker persistence/password file: ~/.docker/mosquitto/data/; logs: ~/.docker/mosquitto/log/.
- The generated config enables persistence, requires authentication and disables anonymous access.
- The default listener has no TLS. Keep it loopback-only or use a reviewed TLS/network setup for remote clients; do not open it to the Internet.
- Back up the data directory and encrypted vault together.

Setup wizard: ./scripts/docker/mosquitto.py. Review its preview, use --write to save host configuration/vault, then run a pyinfra dry run before deployment.
