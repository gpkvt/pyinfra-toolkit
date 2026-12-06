"""Regression tests for the mandatory, read-only configuration preflight."""

from types import SimpleNamespace

import pytest

from tasks.config_preflight import configuration_conflicts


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
