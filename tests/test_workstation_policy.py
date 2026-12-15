"""Exercise explicit workstation policies without touching hardware or services."""

import pytest


@pytest.mark.parametrize("settings", [
    {"START_CHARGE_THRESH_BAT0": 40},
    {"START_CHARGE_THRESH_BAT0": 90, "STOP_CHARGE_THRESH_BAT0": 80},
    {"CPU_BOOST_ON_BAT": True},
    {"WIFI_PWR_ON_BAT": "on\nOTHER=1"},
    {"UNKNOWN": "on"},
])
def test_invalid_tlp_policy_never_schedules_operations(pyinfra_task_harness, settings):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError):
        harness.load("workstation/power.py", {"power": {"enabled": True, "manager": "tlp", "tlp_settings": settings}})
    assert not harness.calls and not harness.fact_requests


def test_tlp_policy_has_deterministic_content(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("workstation/power.py", {"power": {"enabled": True, "manager": "tlp", "tlp_settings": {
        "STOP_CHARGE_THRESH_BAT0": 80, "START_CHARGE_THRESH_BAT0": 40, "CPU_BOOST_ON_BAT": 0,
    }}})
    put = next(kw for ns, op, kw in harness.calls if (ns, op) == ("files", "put"))
    assert put["dest"] == "/etc/tlp.d/90-pyinfra-toolkit.conf"
    assert put["src"].getvalue() == "CPU_BOOST_ON_BAT=0\nSTART_CHARGE_THRESH_BAT0=40\nSTOP_CHARGE_THRESH_BAT0=80\n"
    assert not any(kw.get("restarted") for _, _, kw in harness.calls)
    assert not harness.fact_requests


def test_tlp_settings_require_tlp(pyinfra_task_harness):
    harness = pyinfra_task_harness
    with pytest.raises(ValueError, match="requires manager"):
        harness.load("workstation/power.py", {"power": {"enabled": True, "tlp_settings": {"CPU_BOOST_ON_BAT": 0}}})
    assert not harness.calls


@pytest.mark.parametrize("enabled", [False, True])
def test_smartd_opt_in(pyinfra_task_harness, enabled):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("workstation/storage.py", {"storage": {"enabled": True, "smartd": enabled}})
    services = [kw for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service")]
    assert bool(services) is enabled
    if enabled:
        assert services[0]["service"] == "smartmontools.service"
        assert services[0]["enabled"] and services[0]["running"]
    assert not harness.fact_requests


@pytest.mark.parametrize("enabled", [False, True])
def test_unattended_upgrade_opt_in(pyinfra_task_harness, enabled):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("workstation/maintenance.py", {"maintenance": {"enabled": True, "unattended_upgrades": enabled}})
    packages = next(kw["packages"] for ns, op, kw in harness.calls if (ns, op) == ("apt", "packages"))
    assert ("unattended-upgrades" in packages) is enabled
    puts = [kw for ns, op, kw in harness.calls if (ns, op) == ("files", "put")]
    assert bool(puts) is enabled
    if enabled:
        assert 'Unattended-Upgrade::Automatic-Reboot "false";' in puts[0]["src"].getvalue()
    assert not any(ns == "server" for ns, _, _ in harness.calls)
    assert not harness.fact_requests


@pytest.mark.parametrize("feature,key", [("storage", "smartd"), ("maintenance", "unattended_upgrades")])
def test_non_boolean_policy_rejected(pyinfra_task_harness, feature, key):
    harness = pyinfra_task_harness
    with pytest.raises(ValueError):
        harness.load(f"workstation/{feature}.py", {feature: {"enabled": True, key: "false"}})
    assert not harness.calls


@pytest.mark.parametrize("value", [True, -1, 3651, "1", "1\nOther=yes", 1.5, None])
def test_invalid_apt_periodic_interval(pyinfra_task_harness, value):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError):
        harness.load("workstation/maintenance.py", {"maintenance": {
            "enabled": True, "unattended_upgrades": True, "unattended_upgrade_interval": value,
        }})
    assert not harness.calls and not harness.fact_requests


@pytest.mark.parametrize("refresh,upgrade", [(1, 1), (2, 7), (0, "always")])
def test_apt_periodic_interval_rendering(pyinfra_task_harness, refresh, upgrade):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("workstation/maintenance.py", {"maintenance": {
        "enabled": True, "unattended_upgrades": True, "update_package_lists_interval": refresh,
        "unattended_upgrade_interval": upgrade,
    }})
    put = next(kw for ns, op, kw in harness.calls if (ns, op) == ("files", "put"))
    assert put["dest"] == "/etc/apt/apt.conf.d/99-pyinfra-unattended-upgrades"
    assert put["src"].getvalue() == (
        f'APT::Periodic::Update-Package-Lists "{refresh}";\n'
        f'APT::Periodic::Unattended-Upgrade "{upgrade}";\n'
        'Unattended-Upgrade::Automatic-Reboot "false";\n'
    )
    assert not any(ns == "server" for ns, _, _ in harness.calls)
    assert not harness.fact_requests
