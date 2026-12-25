"""Validate native Dropbear SSH service configuration."""

import re


_PUBLIC_KEY = re.compile(
    r"(?:ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|"
    r"sk-ssh-ed25519@openssh.com|sk-ecdsa-sha2-nistp256@openssh.com) "
    r"[A-Za-z0-9+/]+={0,3}(?: [^\r\n]+)?"
)


def options(config):
    """Validate the port, password-authentication policy and public keys."""
    if not isinstance(config, dict):
        raise ValueError("Dropbear configuration must be a mapping")
    port = config.get("port", 2222)
    password_authentication = config.get("password_authentication", False)
    authorized_keys = config.get("authorized_keys", [])
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Dropbear port must be a valid TCP port")
    if not isinstance(password_authentication, bool):
        raise ValueError("Dropbear password_authentication must be boolean")
    if not isinstance(authorized_keys, list) or not authorized_keys or any(
        not isinstance(key, str) or not key.isprintable() or not _PUBLIC_KEY.fullmatch(key)
        or len(key.split()[1]) < 20 for key in authorized_keys
    ):
        raise ValueError("Dropbear requires a list of valid SSH public-key lines in authorized_keys")
    return {"port": port, "password_authentication": password_authentication,
            "authorized_keys": authorized_keys}
