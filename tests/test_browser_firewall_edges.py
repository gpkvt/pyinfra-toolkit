"""Exercise browser and firewall validation without real host operations."""
import builtins
import shlex
import sys
import types

import pytest


@pytest.mark.parametrize("data, message", [
    ({"vscodium": []}, "must be a dictionary"),
    ({"username": "", "vscodium": {"extensions": ["vendor.tool"]}}, "username must be configured"),
    ({"username": "not a user", "vscodium": {"extensions": ["vendor.tool"]}}, "Invalid VSCodium username"),
    ({"vscodium": {"extensions": "vendor.tool"}}, "must be a list"),
    ({"vscodium": {"settings": {"editor.fontSize": 12}, "settings_path": "relative.json"}}, "absolute settings path"),
], ids=["not-dict", "missing-user", "bad-user", "not-list", "relative-path"])
def test_invalid_vscodium_configuration_never_queries_or_mutates_target(pyinfra_task_harness, data, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("vscodium.py", {"username": "tester", **data})
    assert not harness.calls
    assert not harness.fact_requests


def test_vscodium_installed_extension_is_not_reinstalled(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts[("VSCodiumExtensions", None)] = {"example.tool"}
    harness.load("vscodium.py", {"username": "tester", "vscodium": {"extensions": ["Example.Tool@1.2.3",
                                                                                 "Example.Tool@1.2.3"]}})
    assert harness.fact_requests == [("VSCodiumExtensions", None)]
    assert not harness.calls


def test_vscodium_unknown_settings_state_fails_closed(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    requests = []

    def fact(fact_type, command, **kwargs):
        assert fact_type.__name__ == "Command"
        args = shlex.split(command)
        assert args[:2] == ["python3", "-c"]
        assert args[3:] == ["--settings-file", "/home/tester/.config/VSCodium/User/settings.json",
                            "--desired", '{"editor.fontSize": 12}', "--reconcile", "check"]
        assert kwargs == {"_sudo": True, "_sudo_user": "tester"}
        requests.append(command)
        return "unexpected"

    monkeypatch.setattr(harness.host, "get_fact", fact)
    with pytest.raises(RuntimeError, match="Unable to determine"):
        harness.load("vscodium.py", {"username": "tester", "homedir": "/home/tester",
                                     "vscodium": {"settings": {"editor.fontSize": 12}}})
    assert len(requests) == 1
    assert not harness.calls


@pytest.fixture(name="initialized_task")
def fixture_initialized_task(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    import common  # pylint: disable=import-outside-toplevel
    module = types.ModuleType("common")
    module.__dict__.update(vars(common))
    initialized = []

    def initialize(host, **kwargs):
        initialized.append((host, kwargs))
        monkeypatch.setattr(builtins, "homedir", host.data["homedir"], raising=False)

    module.initialize = initialize
    monkeypatch.setitem(sys.modules, "common", module)
    monkeypatch.delattr(builtins, "homedir", raising=False)
    return harness, initialized


@pytest.mark.parametrize("task, settings", [
    ("mullvad_extensions.py", {"mullvad_extensions": {}, "mullvad_browser_prefs": None}),
    ("ufw.py", {"ufw": {}}),
    ("hosts.py", {"hostnames": {"127.0.0.1": ["localhost"]}, "docker": {}}),
])
def test_standalone_task_initializes_before_scheduling(initialized_task, task, settings):
    harness, initialized = initialized_task
    harness.load(task, {"homedir": "/home/tester", **settings})
    assert initialized == [(harness.host, {})]
    assert harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize("extension, message", [
    ("not-a-mapping", "Invalid Mullvad extension configuration"),
    ({"id": None, "url": "https://example.test/extension.xpi"}, "Invalid Mullvad extension ID"),
    ({"id": "../unsafe", "url": "https://example.test/extension.xpi"}, "Invalid Mullvad extension ID"),
    ({"id": "safe@example.test", "url": "https://[invalid/xpi"}, "Invalid Mullvad extension URL"),
])
def test_mullvad_invalid_extension_does_not_query_or_download(pyinfra_task_harness, extension, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("mullvad_extensions.py", {"mullvad_extensions": {"example": extension}})
    assert not harness.fact_requests
    assert not any(name in {"download", "shell"} for _, name, _ in harness.calls)


def test_mullvad_ambiguous_profile_does_not_schedule_profile_rewrite(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    requests = []

    def fact(fact_type, command, **kwargs):
        assert fact_type.__name__ == "Command"
        args = shlex.split(command)
        assert args[:2] == ["python3", "-c"]
        assert args[3] == "/home/tester/.mullvad/mullvadbrowser"
        assert 'user_pref("browser.test", true);' in args[4]
        assert args[-1] == "check"
        assert kwargs == {"_sudo": True, "_sudo_user": "tester"}
        requests.append(command)
        return "ambiguous"

    monkeypatch.setattr(harness.host, "get_fact", fact)
    harness.load("mullvad_extensions.py", {"username": "tester", "homedir": "/home/tester",
                                           "mullvad_extensions": {}, "mullvad_browser_prefs": {"browser.test": True}})
    assert len(requests) == 1
    assert not any(name == "shell" for _, name, _ in harness.calls)
    preference = next(kwargs for namespace, name, kwargs in harness.calls
                      if (namespace, name) == ("files", "put") and kwargs["dest"].endswith("/user.js"))
    assert 'user_pref("browser.test", true);' in preference["src"].getvalue()


@pytest.mark.parametrize("config, message", [
    ({"": "Allow"}, "non-empty printable strings"),
    ({"bad\nname": "Allow"}, "non-empty printable strings"),
    ({"custom": {"action": "Unknown", "rule": "22/tcp"}}, "Invalid UFW action"),
    ({"custom": {"action": "Allow", "rule": "comment label"}}, "empty rule"),
])
def test_invalid_firewall_rule_is_not_scheduled(pyinfra_task_harness, config, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match=message):
        harness.load("ufw.py", {"ufw": config})
    assert not any(kwargs.get("name", "").startswith(("Allow ", "Deny ", "Enable UFW"))
                   for _, _, kwargs in harness.calls)
    assert not harness.fact_requests


def test_ufw_ignores_non_rule_status_lines_and_handles_missing_defaults(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("ufw.py", {"ufw": {}})
    rules = module.UfwRules().process(["Status: active", "To Action From", "--", "",
                                       "22/tcp ALLOW Anywhere", "80/tcp DENY Anywhere"])
    assert rules == {"22/tcp ALLOW Anywhere", "80/tcp DENY Anywhere"}
    harness.explicit_facts[("UfwRules", None)] = rules
    assert module.ufw_rule_exists("22/tcp")
    assert not module.ufw_rule_exists("80/tcp")
    assert not module.UfwDefaults().process(["Status: inactive"])
    harness.explicit_facts[("UfwAddedRules", None)] = {"ufw", "invalid allow 22/tcp",
                                                      "ufw allow from any to any port 22 proto tcp"}
    assert module.ufw_custom_rule_exists("Allow", "22/tcp")
    assert not module.ufw_custom_rule_exists("Deny", "22/tcp")
