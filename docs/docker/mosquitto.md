# Mosquitto MQTT broker

Eclipse Mosquitto is an MQTT 5 / 3.1.1 / 3.1 message broker for IoT and application messaging. This task uses the official `eclipse-mosquitto` image and requires username/password authentication; anonymous access is disabled.

## Enable and configure

Add to the local host data under `docker`:

```python
"mosquitto": {
    "image": "eclipse-mosquitto:2",  # Official Mosquitto image/tag.
    "port": 1883,  # Host TCP port; defaults to loopback only.
    "listen_address": "127.0.0.1",  # Host bind address; only loopback IPv4/IPv6 is accepted.
},
```

Required encrypted secrets at `hosts.<inventory-host>.docker.mosquitto`:

```json
{
    "username": "REPLACE_WITH_MQTT_USERNAME",
    "password": "REPLACE_WITH_AT_LEAST_20_RANDOM_CHARACTERS"
}
```

The password is supplied through the private mode-0600 Compose `.env`. At container startup, the official image's `mosquitto_passwd` utility regenerates a password file in persistent data and then starts the broker. The password is not embedded in Compose config or deployment logs.

## Endpoint and storage

- MQTT TCP: `127.0.0.1:1883` by default (host port configurable, loopback binding enforced).
- Configuration: `~/.docker/mosquitto/config/mosquitto.conf`
- Broker persistence/password file: `~/.docker/mosquitto/data/`
- Logs: `~/.docker/mosquitto/log/`

The generated configuration enables persistence, requires authentication and disables anonymous access. The default listener is not TLS-protected; keep it on loopback or a trusted private network. For remote clients, configure TLS and network access deliberately rather than opening this default port to the Internet. Back up the data directory and encrypted vault together.
