# pylint: disable=E0401
"""
Configure COSMIC panel position, size, edge-gap behavior, autohide, and applets.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import panel_values

config = host.data.get("cosmic", {}).get("panel", {})

if config.get("enabled", False):
    values = panel_values(config)
    if values:
        deploy_cosmic_values("panel", values)
