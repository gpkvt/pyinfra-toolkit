# pylint: disable=E0401
"""
Configure COSMIC workspace settings.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import workspaces_values

config = host.data.get("cosmic", {}).get("workspaces", {})

if config.get("enabled", False):
    values = workspaces_values(config)
    if values:
        deploy_cosmic_values("workspaces", values)
