# pylint: disable=E0401
"""
Configure COSMIC dock position, size, edge-gap behavior, autohide, and applets.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import dock_values

config = host.data.get("cosmic", {}).get("dock", {})

if config.get("enabled", False):
    values = dock_values(config)
    if values:
        deploy_cosmic_values("dock", values)
