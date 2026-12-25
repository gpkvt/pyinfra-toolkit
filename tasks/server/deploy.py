"""Prepare the opt-in server role before shared system preferences are applied."""

from pyinfra import host
from pyinfra.operations import apt

from helpers.portable_preferences import normalize as normalize_preferences

config = host.data.get("server", {})
if config.get("enabled", False):
    ssh = config.get("ssh", {})
    if ssh.get("enabled", False):
        options = {
            "PermitRootLogin": "no",
            "PasswordAuthentication": "no",
            "KbdInteractiveAuthentication": "no",
            "PubkeyAuthentication": "yes",
            "PermitEmptyPasswords": "no",
            "X11Forwarding": "no",
            "AllowTcpForwarding": "no",
            **ssh.get("options", {}),
        }
        portable = dict(host.data.get("portable_preferences", {}))
        if "sshd" in portable:
            raise ValueError(
                "server.ssh.options conflicts with portable_preferences.sshd; "
                "configure SSH server policy in server.ssh only"
            )
        normalize_preferences({"sshd": options})
        apt.packages(name="Install OpenSSH server", packages=["openssh-server"])
        portable["sshd"] = options
        host.data["portable_preferences"] = portable
