"""Verify literal TLP import and preservation of manager selection."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.tlp_preferences import discover


def test_discover():
    assert discover(["# comment", "START_CHARGE_THRESH_BAT0=40", "STOP_CHARGE_THRESH_BAT0=80",
                     'WIFI_PWR_ON_BAT="on" # comment', "UNRELATED=1"]) == {
        "START_CHARGE_THRESH_BAT0": 40, "STOP_CHARGE_THRESH_BAT0": 80, "WIFI_PWR_ON_BAT": "on"}


@pytest.mark.parametrize("lines", [["CPU_BOOST_ON_BAT=0", "CPU_BOOST_ON_BAT=1"],
                                   ["START_CHARGE_THRESH_BAT0=40"], ["WIFI_PWR_ON_BAT=$(command)"]])
def test_invalid(lines):
    with pytest.raises(ValueError):
        discover(lines)


def test_import(tmp_path):
    module = load_module("scripts/sync-power.py", "power_collector")
    selected = tmp_path / "tlp.conf"
    selected.write_text("CPU_BOOST_ON_BAT=0\nWIFI_PWR_ON_BAT=on\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(tlp_file=[selected], verbose=False, diff=True)
    source = "power = {'enabled': False, 'manager': 'tlp', 'tlp_settings': {'CPU_BOOST_ON_BAT': 1}}\n"
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "power")[0] == {"enabled": False, "manager": "tlp",
                                               "tlp_settings": {"CPU_BOOST_ON_BAT": 1, "WIFI_PWR_ON_BAT": "on"}}
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
    with pytest.raises(ValueError, match="manager"):
        module.collect(tmp_path, inventory, "power = {'manager': 'power-profiles-daemon'}\n", args)
