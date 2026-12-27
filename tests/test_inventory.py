"""Tests for inventory and workstation group data."""

import runpy

from conftest import ROOT


def test_workstation_group_contains_local_host():
    inventory = runpy.run_path(str(ROOT / "inventory.py"))

    assert inventory["workstation"] == ["@local"]
    assert any(hostname == "@local" for hostname, _options in inventory["production"])


def test_disabled_hosts_are_excluded_from_production():
    inventory = runpy.run_path(str(ROOT / "inventory.py"))

    production_hosts = {hostname for hostname, _options in inventory["production"]}
    assert production_hosts.isdisjoint(inventory["disabled_hosts"])


def test_workstation_group_data_has_expected_features_and_defaults():
    group_data = runpy.run_path(str(ROOT / "group_data/workstation.py.example"))
    workstation = {key: value for key, value in group_data.items() if not key.startswith("__")}

    expected_features = {
        "power", "hardware", "storage", "zfs",
        "peripherals", "desktop", "maintenance", "cosmic", "limusic",
    }
    assert set(workstation) == expected_features
    assert all(isinstance(config["enabled"], bool) for config in workstation.values())
    assert workstation["power"]["manager"] in {
        "power-profiles-daemon", "tlp",
    }
    assert workstation["hardware"]["cpu_vendor"] in {None, "intel", "amd"}
    assert workstation["zfs"]["enabled"] is False


def test_server_group_data_has_opt_in_service_defaults():
    group_data = runpy.run_path(str(ROOT / "group_data/server.py.example"))
    config = {key: value for key, value in group_data.items() if not key.startswith("__")}
    assert set(config) == {"server"}
    server = config["server"]
    assert server["enabled"] is False
    assert set(server) == {"enabled", "firewall", "vpn", "ssh", "nginx", "wg_easy", "samba"}
    assert all(feature["enabled"] is False for key, feature in server.items() if key != "enabled")
    assert server["firewall"]["rules"] == {}
    assert server["ssh"]["options"] == {}
    assert server["nginx"]["sites"] == {}
