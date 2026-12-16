"""Shared Mullvad policy rendering."""

import hashlib
import json
import math
import re
from urllib.parse import urlsplit


def extension_entries(extensions, extensions_dir):
    """Validate the selected extension IDs and HTTPS sources exactly as deployment."""
    if not isinstance(extensions, dict):
        raise ValueError("mullvad_extensions must be a dictionary")
    extension_specs = []
    for name, extension in extensions.items():
        if not isinstance(extension, dict):
            raise ValueError(f"Invalid Mullvad extension configuration: {name}")
        extension_id = extension.get("id")
        url = extension.get("url")
        if (
            not isinstance(extension_id, str)
            or not re.fullmatch(
                r"(?:[A-Za-z0-9._@+-]+|\{[0-9A-Fa-f-]{36}\})",
                extension_id,
            )
        ):
            raise ValueError(f"Invalid Mullvad extension ID: {extension_id!r}")

        try:
            parsed_url = urlsplit(url) if isinstance(url, str) else None
            valid_url = (
                parsed_url is not None
                and parsed_url.scheme == "https"
                and bool(parsed_url.hostname)
                and not parsed_url.username
                and not parsed_url.password
            )
        except ValueError:
            valid_url = False

        if not valid_url:
            raise ValueError(f"Invalid Mullvad extension URL for {name!r}")

        if any(existing_id == extension_id for _, existing_id, *_ in extension_specs):
            raise ValueError(f"Duplicate Mullvad extension ID: {extension_id!r}")

        extension_path = f"{extensions_dir}/{extension_id}.xpi"
        source_marker = f"{extension_path}.source-sha256"
        source_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
        extension_specs.append(
            (name, extension_id, url, extension_path, source_marker, source_hash)
        )
    return extension_specs


def render_preferences(prefs):
    """Render the distribution preference file shared with deployment."""
    if not isinstance(prefs, dict):
        raise ValueError("mullvad_browser_prefs must be a dictionary")
    managed_prefs = {"extensions.installDistroAddons": True, **prefs}
    lines = ["// Managed Mullvad Browser user.js (pyinfra)"]
    for key, value in sorted(managed_prefs.items()):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", key):
            raise ValueError(f"Invalid Mullvad Browser preference name: {key!r}")
        if (
            not isinstance(value, (str, int, float, bool))
            or isinstance(value, float) and not math.isfinite(value)
        ):
            raise ValueError(f"Unsupported Mullvad Browser preference value: {key!r}")
        lines.append(f"user_pref({json.dumps(key)}, {json.dumps(value)});")
    return "\n".join(lines) + "\n"
