"""Validate opt-in APT periodic scheduling without changing upgrade origins or reboot policy."""

import re

INTERVALS = {
    "UPDATE": ("update_package_lists_interval", "APT::Periodic::Update-Package-Lists"),
    "UPGRADE": ("unattended_upgrade_interval", "APT::Periodic::Unattended-Upgrade"),
}
QUERY = ("apt-config", "shell", *(part for label, (_, key) in INTERVALS.items() for part in (label, key)))


def interval(value):
    """Accept whole days (zero disables an action) or APT's always setting."""
    if value == "always" or isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 3650:
        return value
    raise ValueError("APT periodic intervals must be 0–3650 days or always")


def render(config):
    """Keep the existing daily defaults and prohibit automatic reboot in the managed file."""
    return "".join(f'{key} "{interval(config.get(field, 1))}";\n' for field, key in INTERVALS.values()) + (
        'Unattended-Upgrade::Automatic-Reboot "false";\n'
    )


def parse(output):
    """Read only the two requested values from apt-config shell without evaluating shell code."""
    result = {}
    for line in output.splitlines():
        match = re.fullmatch(r"(UPDATE|UPGRADE)='([0-9]{1,4}|always)'", line)
        if match is None:
            raise ValueError("Unsupported APT periodic configuration")
        label, raw = match.groups()
        field, _ = INTERVALS[label]
        if field in result:
            raise ValueError("Duplicate APT periodic configuration")
        result[field] = interval(raw if raw == "always" else int(raw))
    if set(result) != {field for field, _ in INTERVALS.values()}:
        raise ValueError("Incomplete APT periodic configuration")
    return result
