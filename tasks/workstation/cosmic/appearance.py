# pylint: disable=E0401
"""
Configure COSMIC appearance settings such as dark and light mode.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import appearance_values

config = host.data.get("cosmic", {}).get("appearance", {})

if config.get("enabled", False):
    values = appearance_values(config)
    if values:
        deploy_cosmic_values("appearance", values)
