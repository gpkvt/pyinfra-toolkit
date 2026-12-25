"""Regression tests for the mandatory, read-only configuration preflight."""

from types import SimpleNamespace

import pytest

from tasks.config_preflight import (
    configuration_conflicts, deployment_inventory_error, feature_errors, obsolete_errors,
)


def inventory_for(targets, groups, defaults=None, host_data=None):
    """Strict fixture: only explicitly listed groups and hosts may be inspected."""
    inline = host_data if host_data is not None else {target.name: {} for target in targets}
    return SimpleNamespace(
        get_active_hosts=lambda: targets,
        get_data=lambda: defaults if defaults is not None else {},
        get_group_data=groups.__getitem__,
        get_host_data=inline.__getitem__,
    )


def test_disjoint_sources_are_accepted_even_when_inactive_groups_overlap():
    target = SimpleNamespace(name="@local", groups=["@local", "workstation", "all", "@local"])
    inventory = inventory_for(
        [target], {"@local": {"backup": {"enabled": False}}, "workstation": {"cosmic": {"enabled": True}}},
        defaults={"locale": "C.UTF-8"}, host_data={"@local": {"_sudo": True}},
    )
    assert not configuration_conflicts(inventory)


def test_deployment_preflight_reuses_success_and_validates_new_active_targets():
    """A later host must run preflight again if the active inventory grows."""
    first = SimpleNamespace(name="first", groups=[], data={})
    second = SimpleNamespace(name="second", groups=["shared"], data={})
    targets = [first]
    inventory = inventory_for(
        targets, {"shared": {"timezone": "Etc/UTC"}},
        host_data={"first": {}, "second": {"timezone": "Europe/Amsterdam"}},
    )
    inventory.state = SimpleNamespace(active_hosts={"first"})
    reads = []
    get_data = inventory.get_data

    def read_defaults():
        reads.append(None)
        return get_data()

    inventory.get_data = read_defaults
    assert deployment_inventory_error(inventory) is None
    successful_reads = len(reads)
    assert successful_reads > 0
    assert deployment_inventory_error(inventory) is None
    assert len(reads) == successful_reads

    targets.append(second)
    inventory.state.active_hosts.add("second")
    for _ in range(2):
        assert "duplicate key 'timezone'" in deployment_inventory_error(inventory)


@pytest.mark.parametrize("local, shared", [(None, None), (False, False), ({}, {}), ([], []), ("same", "same"), (False, True)])
def test_duplicate_is_rejected_regardless_of_value(local, shared):
    target = SimpleNamespace(name="@local", groups=["workstation", "@local"])
    inventory = inventory_for(
        [target], {"@local": {"backup": local}, "workstation": {"backup": shared}},
    )
    conflicts = configuration_conflicts(inventory)
    assert len(conflicts) == 1
    assert "'@local'" in conflicts[0]
    assert "'backup'" in conflicts[0]
    assert "group_data/@local.py" in conflicts[0]
    assert "group_data/workstation.py" in conflicts[0]


def test_all_group_and_inline_host_data_conflicts_include_all_origins():
    target = SimpleNamespace(name="node", groups=["workstation", "servers"])
    inventory = inventory_for(
        [target], {"workstation": {"power": {}}, "servers": {"power": {}}},
        defaults={"power": {}}, host_data={"node": {"power": {}}},
    )
    conflicts = configuration_conflicts(inventory)
    assert len(conflicts) == 1
    message = conflicts[0]
    for origin in ("group_data/all.py", "group_data/workstation.py",
                   "group_data/servers.py", "inventory host data"):
        assert origin in message


def test_separate_targets_can_use_the_same_key():
    targets = [
        SimpleNamespace(name="workstation1", groups=["workstation"]),
        SimpleNamespace(name="server1", groups=["servers"]),
    ]
    groups = {"workstation": {"backup": {}}, "servers": {"backup": {}}}
    assert not configuration_conflicts(inventory_for(targets, groups))


def test_conflicts_are_complete_deterministic_and_do_not_render_values():
    class PrivateValue:
        """Any attempt to inspect or render a value is a test failure."""

        def __repr__(self):
            raise AssertionError("Configuration values must not be rendered")

        def __eq__(self, _other):
            raise AssertionError("Configuration values must not be compared")

    target = SimpleNamespace(name="node\x1b[31m", groups=["b", "a"])
    secret = "synthetic-credential-never-print-9417"
    groups = {
        "a": {"z": PrivateValue(), "a": secret},
        "b": {"a": secret, "z": PrivateValue()},
    }
    inventory = inventory_for([target], groups)
    conflicts = configuration_conflicts(inventory)
    assert len(conflicts) == 2
    assert "'a'" in conflicts[0]
    assert "'z'" in conflicts[1]
    assert secret not in "\n".join(conflicts)
    assert "\x1b" not in "\n".join(conflicts)
    assert conflicts == configuration_conflicts(inventory)


def test_no_active_hosts_is_a_noop():
    assert not configuration_conflicts(inventory_for([], {}))


@pytest.mark.parametrize("feature", ["backup", "power", "hardware", "storage", "peripherals",
                                     "desktop", "maintenance", "limusic", "cosmic"])
def test_feature_tuple_is_rejected(feature):
    target = SimpleNamespace(name="@local", data={feature: ({"enabled": True},)})
    errors = feature_errors(inventory_for([target], {}))
    assert len(errors) == 1
    assert f"{feature}: expected dictionary, got tuple" in errors[0]
    assert "trailing comma" in errors[0]


def test_feature_errors_are_safe_and_cover_nested_components():
    secret = "synthetic-secret-92631"
    target = SimpleNamespace(name="node", data={
        "power": {"enabled": secret},
        "cosmic": {"enabled": False, "panel": [], "config_files": None},
    })
    errors = feature_errors(inventory_for([target], {}))
    assert len(errors) == 3
    assert any("power.enabled: expected bool, got str" in error for error in errors)
    assert any("cosmic.panel: expected dictionary, got list" in error for error in errors)
    assert any("cosmic.config_files: expected dictionary, got NoneType" in error for error in errors)
    assert secret not in "\n".join(errors)


def test_separate_cosmic_files_requires_attachment():
    mapping = {"panel": {"src": "files/panel", "dest": ".config/panel"}}
    target = SimpleNamespace(name="node", data={"cosmic_config_files": mapping})
    inventory = inventory_for([target], {})
    assert any("not a standalone setting" in error for error in feature_errors(inventory))
    target.data["cosmic"] = {"config_files": mapping}
    assert not feature_errors(inventory)


def test_missing_and_disabled_features_are_valid():
    target = SimpleNamespace(name="node", data={"backup": {}, "cosmic": {"enabled": False}})
    assert not feature_errors(inventory_for([target], {}))
    assert not feature_errors(inventory_for([], {}))


@pytest.mark.parametrize("data, key, guidance", [
    ({"workstation": None}, "workstation", "independent top-level"),
    ({"dehydrated_domains": []}, "dehydrated_domains", "dehydrated_zones"),
    ({"proton": {"drive_cll_version": ""}}, "proton.drive_cll_version", "proton.drive_cli_version"),
    ({"docker": {"firefly-iii": {"import_pending_transactions": False}}},
     "docker.firefly-iii.import_pending_transactions", "fints_bank_sync"),
    ({"docker": {"firefly-iii": {"fints_reconcile_balance": None}}},
     "docker.firefly-iii.fints_reconcile_balance", "Remove"),
    ({"docker": {"firefly-iii": {"fints_auto_adjust_balance": False}}},
     "docker.firefly-iii.fints_auto_adjust_balance", "Remove"),
])
def test_obsolete_keys_are_rejected_even_when_disabled(data, key, guidance):
    target = SimpleNamespace(name="node", groups=["workstation"])
    errors = obsolete_errors(inventory_for([target], {"workstation": data}))
    assert len(errors) == 1
    assert key in errors[0]
    assert guidance in errors[0]
    assert "group_data/workstation.py" in errors[0]


def test_obsolete_keys_report_all_active_sources_without_values():
    target = SimpleNamespace(name="node\x1b", groups=["active", "active", "all"])
    secret = "synthetic-secret-98341"
    inventory = inventory_for(
        [target], {"active": {"dehydrated_domains": secret},
                   "inactive": {"workstation": {}}},
        defaults={"workstation": secret},
        host_data={target.name: {"proton": {"drive_cll_version": secret}}},
    )
    errors = obsolete_errors(inventory)
    assert len(errors) == 3
    for origin in ("group_data/all.py", "group_data/active.py", "inventory host data"):
        assert any(origin in error for error in errors)
    assert secret not in "\n".join(errors)
    assert "\x1b" not in "\n".join(errors)


def test_current_and_custom_keys_are_not_rejected():
    target = SimpleNamespace(name="node", groups=["active"])
    data = {"proton": {"drive_cli_version": "latest"},
            "docker": {"firefly-iii": {"fints_bank_sync": "off"},
                       "custom": {"fints_auto_adjust_balance": True}},
            "custom": {"workstation": {}}, "hostnames": {}}
    assert not obsolete_errors(inventory_for([target], {"active": data}))
    assert not obsolete_errors(inventory_for([], {}))


@pytest.mark.parametrize("config, message", [
    (None, "mpd: expected dictionary"),
    ({"server": []}, "mpd.server: expected dictionary"),
    ({"client": {"enabled": "true"}}, "mpd.client.enabled: expected bool"),
    ({"server": {"manage_acl": "yes"}}, "mpd.server.manage_acl: expected bool"),
    ({"server": {"mode": "pulse"}}, "mpd.server.mode: expected system or user"),
])
def test_invalid_mpd_mapping_is_rejected(config, message):
    target = SimpleNamespace(name="node", data={"mpd": config})
    errors = feature_errors(inventory_for([target], {}))
    assert len(errors) == 1
    assert message in errors[0]


def test_nested_cosmic_custom_file_alias_and_conflicts():
    mapping = {"panel": {"src": "files/panel", "dest": ".config/panel"}}
    cosmic = {"enabled": True, "cosmic_config_files": mapping}
    target = SimpleNamespace(name="node", data={"cosmic": cosmic})
    inventory = inventory_for([target], {})
    assert not feature_errors(inventory)
    cosmic["config_files"] = mapping
    assert not feature_errors(inventory)
    cosmic["config_files"] = {}
    assert any("Conflicting cosmic.config_files" in error for error in feature_errors(inventory))
    cosmic["cosmic_config_files"] = "synthetic-private-value"
    errors = feature_errors(inventory)
    assert any("must be a mapping" in error for error in errors)
    assert "synthetic-private-value" not in repr(errors)


@pytest.mark.parametrize("server, message", [
    (None, "server: expected dictionary"),
    ({"enabled": "yes"}, "server.enabled: expected bool"),
    ({"firewall": []}, "server.firewall: expected dictionary"),
    ({"vpn": {"enabled": "true"}}, "server.vpn.enabled: expected bool"),
    ({"ssh": {"options": []}}, "server.ssh.options: expected dictionary"),
    ({"nginx": {"sites": []}}, "server.nginx.sites: expected dictionary"),
    ({"firewall": {"rules": []}}, "server.firewall.rules: expected dictionary"),
])
def test_invalid_server_role_configuration_is_rejected(server, message):
    target = SimpleNamespace(name="node", data={"server": server})
    errors = feature_errors(inventory_for([target], {}))
    assert any(message in error for error in errors)


def test_missing_or_disabled_server_role_is_valid():
    target = SimpleNamespace(name="node", data={"server": {"enabled": False}})
    assert not feature_errors(inventory_for([target], {}))
    assert not feature_errors(inventory_for([], {}))


def test_invalid_server_ssh_policy_is_rejected_before_initialization():
    target = SimpleNamespace(name="node", data={
        "server": {"enabled": True, "ssh": {"enabled": True, "options": {"PasswordAuthentication": "yes"}}},
    })
    errors = feature_errors(inventory_for([target], {}))
    assert any("server.ssh.options: contains an unsupported" in error for error in errors)


def test_server_vpn_requires_nonempty_wireguard_configuration():
    target = SimpleNamespace(name="node", data={
        "server": {"enabled": True, "vpn": {"enabled": True}},
        "wireguard_config": {},
    })
    errors = feature_errors(inventory_for([target], {}))
    assert any("server.vpn.enabled requires wireguard_config" in error for error in errors)


def test_server_ssh_policy_conflict_is_rejected_during_preflight():
    target = SimpleNamespace(name="node", data={
        "server": {"enabled": True, "ssh": {"enabled": True}},
        "portable_preferences": {"sshd": {"Port": 22}},
    })
    errors = feature_errors(inventory_for([target], {}))
    assert any("server.ssh conflicts with portable_preferences.sshd" in error for error in errors)


def test_disabled_server_master_gate_ignores_nested_service_requirements():
    target = SimpleNamespace(name="node", data={
        "server": {
            "enabled": False,
            "vpn": {"enabled": True},
            "ssh": {"enabled": True, "options": {"PasswordAuthentication": "yes"}},
            "nginx": {"enabled": True, "sites": {"../unsafe": "not a server block"}},
        },
    })
    assert not feature_errors(inventory_for([target], {}))
