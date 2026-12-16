# pylint: disable=E0401
"""
Configure COSMIC custom keyboard shortcuts.

The custom shortcut map is supplied as a RON value to preserve COSMIC's
native key/action syntax and avoid imposing a generic shortcut layout.
"""

from pyinfra import host
from helpers.cosmic_config import deploy_cosmic_values
from helpers.cosmic_preferences import shortcuts_values

config = host.data.get("cosmic", {}).get("shortcuts", {})

if config.get("enabled", False):
    values = shortcuts_values(config)
    if values:
        deploy_cosmic_values("shortcuts", values)
