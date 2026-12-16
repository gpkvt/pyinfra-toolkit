# pylint: disable=E0401
"""
Configure COSMIC mouse and touchpad input settings.

RON values are supplied explicitly so hardware-specific acceleration and
scrolling preferences are never guessed by the deployment.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import input_values

config = host.data.get("cosmic", {}).get("input", {})

if config.get("enabled", False):
    values = input_values(config)
    if values:
        deploy_cosmic_values("input", values)
