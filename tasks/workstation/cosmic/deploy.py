"""
Deploy host-specific COSMIC desktop configuration using pyinfra.

Only explicitly managed COSMIC settings are deployed. Display/output settings
are intentionally excluded because they vary between workstation setups.
"""

import os

from pyinfra import host, local

cosmic = host.data.get("cosmic", {})

selection = os.environ.get("PYINFRA_TOOLKIT_TASKS")
selected = set(selection.split(",")) if selection is not None else None


def wanted(path):
    """Filter child tasks while preserving the COSMIC feature gate."""
    return selected is None or "tasks/workstation/cosmic/deploy.py" in selected or path in selected


if cosmic.get("enabled", False):
    if wanted("tasks/workstation/cosmic/appearance.py"):
        local.include("tasks/workstation/cosmic/appearance.py")
    if wanted("tasks/workstation/cosmic/window_management.py"):
        local.include("tasks/workstation/cosmic/window_management.py")
    if wanted("tasks/workstation/cosmic/input.py"):
        local.include("tasks/workstation/cosmic/input.py")
    if wanted("tasks/workstation/cosmic/shortcuts.py"):
        local.include("tasks/workstation/cosmic/shortcuts.py")
    if wanted("tasks/workstation/cosmic/panel.py"):
        local.include("tasks/workstation/cosmic/panel.py")
    if wanted("tasks/workstation/cosmic/dock.py"):
        local.include("tasks/workstation/cosmic/dock.py")
    if wanted("tasks/workstation/cosmic/workspaces.py"):
        local.include("tasks/workstation/cosmic/workspaces.py")
    if wanted("tasks/workstation/cosmic/config_files.py"):
        local.include("tasks/workstation/cosmic/config_files.py")
