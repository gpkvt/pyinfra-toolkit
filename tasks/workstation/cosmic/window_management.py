# pylint: disable=E0401
"""
Configure COSMIC window-management behavior.

This module deliberately excludes output/display configuration.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import window_management_values

config = host.data.get("cosmic", {}).get("window_management", {})

if config.get("enabled", False):
    values = window_management_values(config)
    if values:
        deploy_cosmic_values("window management", values)
