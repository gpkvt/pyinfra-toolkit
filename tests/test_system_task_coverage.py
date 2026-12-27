"""Exercise system task orchestration without applying changes to real hosts."""

from types import SimpleNamespace

import pytest

UUID = "11111111-2222-3333-4444-555555555555"
BOOT = {"loader": {"timeout": 5}}
MOUNTS = {"/mnt/archive": {
    "source": "UUID=example", "fstype": "ext4", "options": ["defaults", "nofail"], "passno": 2,
}}
CRYPTTAB = {"archive": {"uuid": UUID}}
UNIT_CONTENT = "[Service]\nType=oneshot\nExecStart=/usr/bin/true\n"
USER_UNITS = {"user": {"example.service": {"content": UNIT_CONTENT, "running": True}}}




def system_config(**overrides):
    """Disable unrelated host features so each task fixture is explicit."""
    data = {
        "hostname": None, "timezone": None, "locale": None,
        "username": "tester", "usergroup": "users", "homedir": "/home/tester",
        "supplementary_groups": [], "portable_preferences": {}, "rclone_crypt": {},
        "systemd_settings": {}, "systemd_boot": {}, "systemd_units": {},
        "failure_notifications": {}, "network_profiles": {}, "mounts": {}, "crypttab": {},
        "editor": None, "visual_editor": None, "keyboard": {},
        "sysctl": {}, "udev": {}, "usbguard": {"enabled": False, "rules": []},
        "apparmor_profiles": [], "apt_packages": [], "apt_sources": {},
        "flatpak_packages": [], "flatpak_overrides": {}, "flatpak_remotes": {},
        "flatpak_package_remotes": {},
    }
    data.update(overrides)
    return data


def load_system(harness, data):
    return load_system(harness, system_config(**data))

def shell_status(harness, status, success=True):
    harness.host.run_shell_command = lambda *_args, **_kwargs: (
        success, SimpleNamespace(stdout=status, stderr="synthetic diagnostic"))


def operations(harness, namespace, name=None):
    return [kwargs for current, operation, kwargs in harness.calls
            if current == namespace and (name is None or operation == name)]


def test_supplementary_groups_only_adds_missing_existing_groups(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts[("Command", "id -Gn -- tester")] = "tester audio"
    harness.explicit_facts[("Command", "getent group video")] = "video:x:44:tester"
    harness.load("system.py", {"username": "tester", "supplementary_groups": ["audio", "video"]})
    scheduled = operations(harness, "server", "user")
    assert len(scheduled) == 1
    assert scheduled[0]["user"] == "tester"
    assert scheduled[0]["groups"] == ["video"]
    assert scheduled[0]["append"] is True
    assert scheduled[0]["ensure_home"] is False


def test_supplementary_groups_are_a_noop_when_memberships_are_current(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts[("Command", "id -Gn -- tester")] = "tester audio video"
    harness.load("system.py", {"username": "tester", "supplementary_groups": ["video", "audio"]})
    assert not operations(harness, "server", "user")
    assert not any(command.startswith("getent group") for _, command in harness.fact_requests)


@pytest.mark.parametrize(("username", "groups"), [
    ("bad user", ["audio"]),
    ("tester", ["bad/group"]),
    ("tester", "audio"),
    ("tester", [1]),
])
def test_supplementary_groups_reject_invalid_configuration_before_facts(pyinfra_task_harness, username, groups):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError):
        harness.load("system.py", {"username": username, "supplementary_groups": groups})
    assert not harness.fact_requests
    assert not harness.calls


def test_supplementary_groups_refuse_missing_group_or_unreadable_memberships(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts[("Command", "id -Gn -- tester")] = "tester"
    harness.explicit_facts[("Command", "getent group audio video")] = "audio:x:44:tester"
    with pytest.raises(ValueError, match="must already exist"):
        harness.load("system.py", {"username": "tester", "supplementary_groups": ["audio", "video"]})
    assert not operations(harness, "server", "user")

    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts[("Command", "id -Gn -- tester")] = ""
    with pytest.raises(ValueError, match="Cannot determine"):
        harness.load("system.py", {"username": "tester", "supplementary_groups": ["audio"]})
    assert not operations(harness, "server", "user")


def test_systemd_boot_current_policy_does_not_schedule_a_mutation(pyinfra_task_harness):
    harness = pyinfra_task_harness
    shell_status(harness, "current")
    harness.load("system.py", {"systemd_boot": BOOT})
    assert not operations(harness, "server", "shell")


def test_systemd_boot_needed_policy_is_staged_with_rechecked_condition(pyinfra_task_harness):
    harness = pyinfra_task_harness
    shell_status(harness, "needed")
    harness.load("system.py", {"systemd_boot": BOOT})
    scheduled = operations(harness, "server", "shell")
    assert len(scheduled) == 1
    assert scheduled[0]["name"] == "Stage reviewed systemd-boot policy"
    assert scheduled[0]["_if"]()
    assert scheduled[0]["commands"]


@pytest.mark.parametrize(("status", "success"), [("invalid", True), ("needed", False)])
def test_systemd_boot_unreliable_status_fails_closed(pyinfra_task_harness, status, success):
    harness = pyinfra_task_harness
    shell_status(harness, status, success=success)
    with pytest.raises(ValueError, match="Cannot safely inspect"):
        harness.load("system.py", {"systemd_boot": BOOT})
    assert not operations(harness, "server", "shell")


def test_systemd_boot_conflicts_with_selected_grub_and_empty_policy_is_noop(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.run_shell_command = lambda *_args, **_kwargs: pytest.fail("Empty boot policy must not probe")
    harness.load("system.py", {"systemd_boot": {}})
    assert not harness.calls
    with pytest.raises(ValueError, match="either systemd-boot or GRUB"):
        harness.load("system.py", {"systemd_boot": BOOT, "portable_preferences": {"grub": True}})
    assert not harness.calls


def mount_facts(harness, contents):
    harness.enable_strict_facts()
    harness.explicit_facts[("File", None)] = {"user": "root", "mode": "0644"}
    harness.explicit_facts[("FileContents", None)] = contents


def test_mount_orchestration_updates_only_fstab_and_never_activates_mounts(pyinfra_task_harness):
    harness = pyinfra_task_harness
    mount_facts(harness, ["# preserve", "UUID=root / ext4 defaults 0 1"])
    harness.load("system.py", {"mounts": MOUNTS})
    assert len(operations(harness, "files", "directory")) == 1
    edits = operations(harness, "files", "line")
    assert len(edits) == 1
    assert edits[0]["path"] == "/etc/fstab"
    assert edits[0]["replace"] == (
        "UUID=example\t/mnt/archive\text4\tdefaults,nofail\t0\t2"
    )
    assert not operations(harness, "server", "shell")
    assert not operations(harness, "systemd", "service")


def test_mount_orchestration_is_noop_for_current_fstab_and_rejects_unreadable_facts(pyinfra_task_harness):
    harness = pyinfra_task_harness
    mount_facts(harness, ["UUID=example /mnt/archive ext4 defaults,nofail 0 2"])
    harness.load("system.py", {"mounts": MOUNTS})
    assert len(operations(harness, "files", "directory")) == 1
    assert not operations(harness, "files", "line")

    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.explicit_facts[("File", None)] = None
    with pytest.raises(ValueError, match="existing regular /etc/fstab"):
        harness.load("system.py", {"mounts": MOUNTS})
    assert not harness.calls


def test_mount_orchestration_rejects_unreadable_fstab_contents_before_writes(pyinfra_task_harness):
    harness = pyinfra_task_harness
    mount_facts(harness, None)
    with pytest.raises(ValueError, match="Cannot read /etc/fstab"):
        harness.load("system.py", {"mounts": MOUNTS})
    assert not harness.calls


def test_crypttab_current_policy_is_noop_and_needed_policy_stages_only_reviewed_data(pyinfra_task_harness):
    harness = pyinfra_task_harness
    shell_status(harness, "current")
    harness.load("system.py", {"crypttab": CRYPTTAB})
    assert not operations(harness, "server", "shell")

    harness = pyinfra_task_harness
    shell_status(harness, "needed")
    harness.load("system.py", {"crypttab": CRYPTTAB})
    scheduled = operations(harness, "server", "shell")
    assert len(scheduled) == 1
    assert scheduled[0]["name"] == "Stage reviewed LUKS data mappings"
    assert scheduled[0]["_if"]()


def test_crypttab_fails_closed_for_unknown_status_and_missing_encrypted_key_reference(pyinfra_task_harness):
    harness = pyinfra_task_harness
    shell_status(harness, "unexpected")
    with pytest.raises(ValueError, match="Cannot safely inspect"):
        harness.load("system.py", {"crypttab": CRYPTTAB})
    assert not operations(harness, "server", "shell")

    harness = pyinfra_task_harness
    with pytest.raises(ValueError, match="keyfile reference"):
        harness.load("system.py", {"crypttab": {"archive": {"uuid": UUID, "keyfile": True}}})
    assert not operations(harness, "server", "shell")


def test_user_systemd_manager_unavailable_refuses_lifecycle_without_writes(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    manager_query = (
        "systemctl --user --machine=tester@.host show-environment >/dev/null 2>&1 "
        "&& printf ready || printf unavailable"
    )
    harness.explicit_facts[("Command", manager_query)] = "unavailable"
    with pytest.raises(ValueError, match="manager must be running"):
        harness.load("system.py", {
            "username": "tester", "usergroup": "users", "homedir": "/home/tester",
            "systemd_units": USER_UNITS,
        })
    assert not harness.calls


def test_user_systemd_units_without_lifecycle_can_be_staged_when_manager_is_unavailable(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    manager_query = (
        "systemctl --user --machine=tester@.host show-environment >/dev/null 2>&1 "
        "&& printf ready || printf unavailable"
    )
    harness.explicit_facts[("Command", manager_query)] = "unavailable"
    harness.explicit_facts[("File", None)] = None
    harness.load("system.py", {
        "username": "tester", "usergroup": "users", "homedir": "/home/tester",
        "systemd_units": {"user": {"example.service": {"content": UNIT_CONTENT}}},
    })
    puts = operations(harness, "files", "put")
    assert len(puts) == 1
    assert puts[0]["dest"] == "/home/tester/.config/systemd/user/example.service"
    assert not operations(harness, "systemd", "service")
    assert not operations(harness, "systemd", "daemon_reload")


def test_user_systemd_manager_validation_rejects_unsafe_account_home(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="valid account and absolute home"):
        harness.load("system.py", {
            "username": "bad user", "usergroup": "users", "homedir": "/home/tester",
            "systemd_units": {"user": {"example.service": {"content": UNIT_CONTENT}}},
        })
    assert not harness.fact_requests
    assert not harness.calls
