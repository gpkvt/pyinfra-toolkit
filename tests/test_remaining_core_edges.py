"""Verify validated configuration reaches only the intended deployment operations."""

import json
import shlex

import pytest


@pytest.mark.parametrize("hostnames", [[], {"127.0.0.1": "localhost"}, {"127.0.0.1": [""]}])
def test_hosts_reject_invalid_configuration_before_operations(pyinfra_task_harness, hostnames):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="hostnames"):
        harness.load("hosts.py", {"hostnames": hostnames})
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize("shared_ip", [True, False])
def test_docker_hosts_preserve_manual_mappings_and_check_only_generated_block(pyinfra_task_harness, shared_ip):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    address = "127.0.0.1" if shared_ip else "192.0.2.1"
    hostnames = {"127.0.0.1": ["localhost"], "192.0.2.2": []}
    harness.load("hosts.py", {"hostnames": hostnames, "docker_hostname_ip": address,
                              "docker": {"grav": {"domain": "grav.example.test"}}})
    entries = {kwargs["ip"]: kwargs for namespace, name, kwargs in harness.calls
               if (namespace, name) == ("server", "etc_hosts")}
    assert entries["127.0.0.1"]["hostnames"] == (
        ["localhost", "grav.example.test"] if shared_ip else ["localhost"]
    )
    assert entries["192.0.2.2"]["present"] is False
    operation = next(kwargs for namespace, name, kwargs in harness.calls
                     if (namespace, name) == ("server", "shell"))
    command = operation["commands"][0]
    assert json.loads(shlex.split(command)[-2]) == ({} if shared_ip else {address: ["grav.example.test"]})
    assert not harness.fact_requests
    check = command.removesuffix(" apply") + " check"
    harness.explicit_facts[("Command", check)] = ""
    assert not operation["_if"]()
    harness.explicit_facts[("Command", check)] = "change"
    assert operation["_if"]()
    assert hostnames == {"127.0.0.1": ["localhost"], "192.0.2.2": []}


def test_empty_usbguard_and_udev_configuration_is_noop(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("system.py", {**dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor")),
                               "keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}})
    assert not harness.calls
    # The record of deployed settings is the only read.
    assert harness.fact_requests == [("FileContents", None)]


@pytest.mark.parametrize("settings", [[], {1: "invalid"}])
def test_vscodium_rejects_nonmapping_or_nonstring_settings_keys(pyinfra_task_harness, settings):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="dictionary with string keys"):
        harness.load("vscodium.py", {"username": "tester", "vscodium": {"settings": settings}})
    assert not harness.calls
    assert not harness.fact_requests
