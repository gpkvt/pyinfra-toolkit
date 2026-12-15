"""Validate and discover portable TLP settings without executing shell syntax."""

import re

def tlp_policy(settings):
    """Render a limited set of portable TLP settings with validated thresholds."""
    allowed = {
        "CPU_ENERGY_PERF_POLICY_ON_AC": {"performance", "balance_performance", "default", "balance_power", "power"},
        "CPU_ENERGY_PERF_POLICY_ON_BAT": {"performance", "balance_performance", "default", "balance_power", "power"},
        "CPU_BOOST_ON_AC": {0, 1},
        "CPU_BOOST_ON_BAT": {0, 1},
        "WIFI_PWR_ON_AC": {"on", "off"},
        "WIFI_PWR_ON_BAT": {"on", "off"},
    }
    if not isinstance(settings, dict):
        raise ValueError("power.tlp_settings must be a mapping")
    remaining = dict(settings)
    for battery in ("BAT0", "BAT1"):
        start, stop = f"START_CHARGE_THRESH_{battery}", f"STOP_CHARGE_THRESH_{battery}"
        if start not in settings and stop not in settings:
            continue
        low, high = remaining.pop(start, None), remaining.pop(stop, None)
        if not (all(isinstance(item, int) and not isinstance(item, bool) for item in (low, high)) and 0 <= low < high <= 100):
            raise ValueError("TLP battery thresholds require an integer start/stop pair from 0 to 100")
    for key, value in remaining.items():
        if key not in allowed or not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ValueError("Unsupported TLP policy setting")
        if value not in allowed[key]:
            raise ValueError("Invalid TLP policy value")
    return "".join(f"{key}={value}\n" for key, value in sorted(settings.items()))

def discover(lines):
    """Import selected supported literal policy assignments, rejecting ambiguity."""
    settings = {}
    supported = {"CPU_ENERGY_PERF_POLICY_ON_AC", "CPU_ENERGY_PERF_POLICY_ON_BAT",
                 "CPU_BOOST_ON_AC", "CPU_BOOST_ON_BAT", "WIFI_PWR_ON_AC", "WIFI_PWR_ON_BAT",
                 "START_CHARGE_THRESH_BAT0", "STOP_CHARGE_THRESH_BAT0",
                 "START_CHARGE_THRESH_BAT1", "STOP_CHARGE_THRESH_BAT1"}
    for line in lines:
        match = re.fullmatch(r"\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*(?:\s+#.*)?", line)
        if not match or match[1] not in supported:
            continue
        name, raw = match.groups()
        if name in settings:
            raise ValueError("Duplicate TLP policy setting")
        if re.fullmatch(r'"[A-Za-z0-9_]+"|\'[A-Za-z0-9_]+\'', raw):
            raw = raw[1:-1]
        settings[name] = int(raw) if re.fullmatch(r"[0-9]+", raw) else raw
    tlp_policy(settings)
    return settings
