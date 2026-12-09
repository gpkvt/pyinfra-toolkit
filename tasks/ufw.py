# pylint: disable=C0301, E0401, C0115, C0116, W0621

"""
Install, configure, and manage the UFW firewall using pyinfra.

This module installs UFW, configures default firewall policies,
manages application-specific firewall profiles and port-based
rules, and ensures the firewall is enabled.

Firewall rules are configured generically based on host.data.ufw.
Supported applications and services are mapped to their respective
UFW application profiles or network ports.

Configuration:

    host.data.ufw (dict):
        Defines which applications and services are allowed or
        denied by the firewall.

        Supported applications:
            chromecast-dlna (str): Chromecast/DLNA traffic.
            kdeconnect (str): KDE Connect traffic.
            localsend (str): LocalSend traffic.

        Supported services:
            ssh (str): SSH access on TCP port 22.

        Values:
            "Allow": Create an allow rule.
            "Deny": Create an explicit deny rule.

        Example:
            ufw = {
                "kdeconnect": "Allow",
                "localsend": "Allow",
                "chromecast-dlna": "Deny",
                "ssh": "Allow",
            }

Facts:

    UfwActive:
        Checks whether UFW is currently active using
        `ufw status`.

        Returns:
            bool: True if the firewall is active, otherwise False.

    UfwRules:
        Retrieves the currently configured UFW rules using
        `sudo ufw status` and filters out status and header lines.

        Returns:
            set[str]: Existing firewall rules.

    UfwDefaults:
        Retrieves the default incoming and outgoing firewall
        policies using `sudo ufw status verbose`.

        Returns:
            dict: Default firewall policies, such as incoming and
            outgoing actions.

Helper functions:

    ufw_rule_exists(rule, action="ALLOW", scope="Anywhere"):
        Checks whether a firewall rule matching the specified
        rule, action, and scope exists.

        Returns:
            bool: True if a matching rule exists, otherwise False.

Operations:

    1. Install UFW:
       - Install UFW using APT.

    2. Configure default firewall policies:
       - Deny incoming connections.
       - Allow outgoing connections.
       - Apply changes only when the current policies differ.

    3. Configure application profiles and port-based rules:
       - Iterate over the entries in host.data.ufw.
       - Reject unsupported configuration keys and invalid values before
         scheduling firewall operations.
       - Deploy application profiles for configured applications.
       - Configure allow or deny rules according to the specified
         action.
       - Support both UFW application profiles and explicit
         network port definitions.
       - Check existing rules before applying changes to avoid
         unnecessary operations.

    4. Enable firewall:
       - Enable UFW when it is not already active.
       - Configure all application and port-based rules before
         activating the firewall to prevent accidental loss of
         remote access.

Application profiles:

    Chromecast/DLNA:
        Profile: /etc/ufw/applications.d/chromecast-dlna
        UFW name: cast

    KDE Connect:
        Profile: /etc/ufw/applications.d/kdeconnect
        UFW name: kdeconnect

    LocalSend:
        Profile: /etc/ufw/applications.d/localsend
        UFW name: localsend

Port-based rules:

    SSH:
        Protocol: TCP
        Port: 22

File permissions:

    Application profiles:
        Owner: root
        Group: root
        Mode: 0640

Notes:

    - Firewall configuration commands require sudo.
    - Application profiles are deployed only when their
      corresponding configuration keys are present.
    - Port-based rules do not require application profiles.
    - Only explicitly supported applications and services are
      configured.
    - Unsupported configuration keys and invalid values raise ValueError
      instead of silently leaving the requested firewall rule unapplied.
    - Each inventory key is the authoritative UFW comment. Existing rules
      are relabelled in place; matching rules and comments are unchanged.
    - Allow and deny rules are managed independently.
    - Default incoming traffic is denied and outgoing traffic
      is allowed.
    - All configured rules are applied before firewall activation.
    - UFW is enabled non-interactively using `--force`.
"""

import shlex

from pyinfra.operations import apt, server, files
from pyinfra import host
from pyinfra.api import FactBase

if not hasattr(__import__('builtins'), 'homedir'):
    from common import initialize
    initialize(host)

class UfwActive(FactBase):
    command = "ufw status"

    def process(self, output):
        return bool(output and output[0] == "Status: active")

class UfwRules(FactBase):
    command = "sudo ufw status"

    def process(self, output):
        return {
            line.strip()
            for line in output
            if line.strip()
            and not line.strip().startswith(("Status:", "To ", "--"))
        }

def ufw_rule_exists(rule, action="ALLOW", scope="Anywhere"):
    return any(
        line.split()[0] == rule
        and action in line.split()
        and scope in line.split()
        for line in host.get_fact(UfwRules)
    )

class UfwAddedRules(FactBase):
    """Return rules from ufw show added for exact idempotence checks."""

    command = "sudo ufw show added"

    def process(self, output):
        return {
            line.strip()
            for line in output
            if line.strip().startswith("ufw ")
        }

def split_rule_comment(tokens):
    """Separate the trailing UFW comment from the firewall rule."""
    if len(tokens) >= 2 and tokens[-2] == "comment":
        return tokens[:-2], tokens[-1]
    return tokens, None


def rule_identity(action, tokens):
    """Normalize equivalent simple UFW rule forms for comment reconciliation."""
    tokens = list(tokens)
    if tokens[:1] == ["in"]:
        tokens.pop(0)
    if tokens[:2] == ["from", "any"]:
        tokens = tokens[2:]
    if tokens[:3] in (["to", "any", "port"], ["to", "any", "app"]):
        tokens = tokens[3:]
    if len(tokens) == 3 and tokens[1] == "proto" and tokens[2] in ("tcp", "udp"):
        tokens = [tokens[0] + "/" + tokens[2]]
    if len(tokens) == 1 and tokens[0].lower() in {"cast", "kdeconnect", "localsend"}:
        tokens[0] = tokens[0].lower()
    return action.lower(), tuple(tokens)


def ufw_custom_rule_exists(action, rule, comment=None):
    """Match the rule and, when requested, its authoritative inventory comment."""
    expected, _ = split_rule_comment(shlex.split(rule))
    identity = rule_identity(action, expected)
    matching_comments = set()
    for line in host.get_fact(UfwAddedRules) or ():
        tokens = shlex.split(line)
        if len(tokens) < 3 or tokens[0] != "ufw":
            continue
        arguments, existing_comment = split_rule_comment(tokens[2:])
        if rule_identity(tokens[1], arguments) == identity:
            matching_comments.add(existing_comment)
    return bool(matching_comments) if comment is None else matching_comments == {comment}


def schedule_rule(name, action, rule):
    """Add or relabel a rule in place using UFW's native comment update."""
    tokens, _ = split_rule_comment(shlex.split(rule))
    if not tokens:
        raise ValueError(f"Invalid UFW custom rule for {name}: empty rule")
    identity = rule_identity(action, tokens)
    if identity in configured_identities:
        raise ValueError(f"Duplicate UFW rule for {name}: comments require unique rule identities")
    configured_identities.add(identity)
    arguments = shlex.join(tokens)
    server.shell(
        name=f"{action} {name}",
        commands=[f"ufw {action.lower()} {arguments} comment {shlex.quote(name)}"],
        _sudo=True,
        _if=lambda: not ufw_custom_rule_exists(action, arguments, name),
    )


class UfwDefaults(FactBase):
    command = "sudo ufw status verbose"

    def process(self, output):
        for line in output:
            if line.strip().startswith("Default:"):
                parts = line.split(":", 1)[1].split(",")
                return {
                    item.strip().split()[1].strip("()"):
                    item.strip().split()[0]
                    for item in parts
                }

        return {}

# Install UFW
apt.packages(
    name="Install UFW",
    packages=["ufw"],
)

# Configure default policies
server.shell(
    name="Configure UFW defaults",
    commands=[
        "ufw default deny incoming",
        "ufw default allow outgoing",
    ],
    _sudo=True,
    _if=lambda: (
        (defaults := host.get_fact(UfwDefaults)).get("incoming") != "deny"
        or defaults.get("outgoing") != "allow"
    )
)

# Configure application profiles and port rules
ufw = host.data.get("ufw", {})

ufw_applications = {
    "chromecast-dlna": "cast",
    "kdeconnect": "kdeconnect",
    "localsend": "localsend",
}

ufw_ports = {
    "ssh": "22/tcp",
}

if not isinstance(ufw, dict):
    raise ValueError("ufw configuration must be a dictionary")

configured_identities = set()

for app, action in ufw.items():
    if not isinstance(app, str) or not app.strip() or not app.isprintable():
        raise ValueError("UFW rule names must be non-empty printable strings")

    if isinstance(action, dict):
        unknown_options = set(action) - {"action", "rule"}
        if unknown_options:
            raise ValueError(
                f"Unsupported UFW custom rule options for {app}: "
                f"{', '.join(sorted(unknown_options))}"
            )
        custom_action = action.get("action")
        custom_rule = action.get("rule")
        if custom_action not in ("Allow", "Deny"):
            raise ValueError(
                f"Invalid UFW action for {app}: expected 'Allow' or 'Deny'"
            )
        if not isinstance(custom_rule, str) or not custom_rule.strip():
            raise ValueError(f"UFW custom rule for {app} must be a non-empty string")
        try:
            rule_tokens = shlex.split(custom_rule)
        except ValueError as error:
            raise ValueError(f"Invalid UFW custom rule for {app}: {error}") from error
        if not rule_tokens:
            raise ValueError(f"UFW custom rule for {app} must not be empty")
        schedule_rule(app, custom_action, custom_rule)
        continue

    if action not in ("Allow", "Deny"):
        raise ValueError(
            f"Invalid UFW action for {app}: expected 'Allow' or 'Deny'"
        )

    if app in ufw_applications:
        application = ufw_applications[app]

        # Deploy application profile
        files.put(
            name=f"Configure {app}",
            src=f"files/ufw/{app}",
            dest=f"/etc/ufw/applications.d/{app}",
            user="root",
            group="root",
            mode="640",
            _sudo=True,
        )

        rule = application

    elif app in ufw_ports:
        rule = ufw_ports[app]

    else:
        raise ValueError(f"Unsupported UFW rule name: {app}")

    schedule_rule(app, action, rule)

# Enable firewall
server.shell(
    name="Enable UFW",
    commands=["ufw --force enable"],
    _sudo=True,
    _if=lambda: not host.get_fact(UfwActive),
)
