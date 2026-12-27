"""Install native ZFS pool and filesystem administration tools.

This task installs the distribution ZFS utilities only. It never creates,
destroys, imports, exports, mounts, snapshots or scrubs a pool automatically.
Existing ZFS pool and dataset state is left to the administrator.
"""

from pyinfra import host
from pyinfra.operations import apt

config = host.data.get("zfs", {})
if config.get("enabled", False):
    apt.packages(
        name="Install ZFS administration utilities and event daemon",
        packages=["zfsutils-linux", "zfs-zed"],
        present=True,
        _sudo=True,
    )
