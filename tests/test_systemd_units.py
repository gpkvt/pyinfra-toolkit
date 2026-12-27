"""Test reviewed custom systemd units without running system services."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.systemd_units import MARKER, desired_files, normalize, reconcile

BODY = "[Service]\nType=oneshot\nExecStart=/usr/bin/true\n"
SETTINGS = {"system": {"example.service": {"content": BODY}}}
DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": [], "systemd_settings": {}, "mounts": {}})


def test_unit_adoption_preserves_unmanaged_files():
    content = desired_files("example.service", normalize(SETTINGS)["system"]["example.service"])["example.service"]
    assert content == MARKER + "\n" + BODY
    assert reconcile(None, content) == content
    assert reconcile(content, content) is None
    assert reconcile(BODY, content) == content
    with pytest.raises(ValueError, match="unmanaged"):
        reconcile("[Service]\nExecStart=/usr/bin/false\n", content)


@pytest.mark.parametrize("entry", [
    {"content": "[Service]\nEnvironment=PASSWORD=SYNTHETIC\n"},
    {"content": "[Timer]\nOnCalendar=daily\n"},
    {"content": BODY, "running": False, "restart_on_change": True},
    {"content": BODY, "dropins": {"../unsafe.conf": "[Service]\nNice=5\n"}},
])
def test_invalid_unit(entry):
    with pytest.raises(ValueError):
        normalize({"system": {"example.service": entry}})


def test_new_unit_reload_only_if_file_changed(pyinfra_task_harness):
    harness = pyinfra_task_harness
    answers = {("File", "/etc/systemd/system/example.service"): None}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("system.py", {**DEFAULTS, "systemd_units": SETTINGS})
    assert [(namespace, name) for namespace, name, _ in harness.calls] == [
        ("files", "put"), ("systemd", "daemon_reload"),
    ]
    assert not harness.calls[1][2]["_if"]()
    harness.operation_results[0][3].changed = True
    assert harness.calls[1][2]["_if"]()


def test_unchanged_unit_no_operations(pyinfra_task_harness):
    harness = pyinfra_task_harness
    path = "/etc/systemd/system/example.service"
    answers = {("File", path): {"user": "root", "group": "root", "mode": 644},
               ("FileContents", path): (MARKER + "\n" + BODY).splitlines()}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("system.py", {**DEFAULTS, "systemd_units": SETTINGS})
    assert not harness.calls


def test_import_selected_unit_without_lifecycle(tmp_path):
    module = load_module("scripts/sync-systemd.py", "unit_collector")
    unit = tmp_path / "example.service"
    unit.write_text(BODY, encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(systemd_config_file=[], system_unit_file=[unit], user_unit_file=[], verbose=False, diff=True)
    source = "# preserved\n"
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "systemd_units")[0] == SETTINGS
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


@pytest.mark.parametrize("text", [
    None,
    "",
    "   ",
    "x" * 65537,
    "[Service]\\nPassword=SYNTHETIC_PRIVATE_VALUE\\n",
    "[Service]\\nEnvironment=TOKEN=SYNTHETIC_TOKEN_VALUE\\n",
    "[Service]\\nSetCredential=api-key:SYNTHETIC\\n",
    "[Service]\\nSetCredentialEncrypted=secret:SYNTHETIC\\n",
])
def test_validate_content_rejects_empty_oversized_and_sensitive_values(text):
    from helpers.systemd_units import validate_content

    with pytest.raises(ValueError, match="Invalid or potentially sensitive"):
        validate_content(text)


@pytest.mark.parametrize(("text", "message"), [
    ("[Service]\\nExecStart=/bin/true\\x00\\n", "control character"),
    ("ExecStart=/bin/true\\n", "Malformed systemd directive"),
    ("[Service]\\nExecStart\\n", "Malformed systemd directive"),
    ("[Service]\\nExecStart\\\\\\n", "Continued systemd directives"),
    ("[1Service]\\nExecStart=/bin/true\\n", "Malformed systemd directive"),
    ("[Service]\\nEnvironment=SAFE=value\\n", "Inline environment"),
    ("[Service]\\nSetCredential=credential:value\\n", "Inline environment"),
])
def test_validate_content_rejects_unsafe_directives(text, message):
    from helpers.systemd_units import validate_content

    with pytest.raises(ValueError, match=message):
        validate_content(text)


def test_validate_content_accepts_comments_tabs_and_normalizes_managed_marker():
    from helpers.systemd_units import validate_content

    source = MARKER + "\\n# reviewed\\n[Service]\\n\\tType=oneshot\\n"
    assert validate_content(source, "example.service") == "# reviewed\\n[Service]\\n\\tType=oneshot\\n"
    assert validate_content("; comment only\\n[Service]\\nExecStart=/bin/true\\n")


@pytest.mark.parametrize("unit,entry", [
    ("../example.service", {"content": BODY}),
    ("example.service", []),
    ("example.service", {"content": BODY, "unknown": True}),
    ("example.service", {"content": BODY, "enabled": "yes"}),
    ("example@.service", {"content": BODY, "running": True}),
    ("example.service", {"content": BODY, "running": False, "restart_on_change": True}),
    ("example.service", {"content": BODY, "dropins": []}),
    ("example.service", {"content": BODY, "dropins": {"../override.conf": "[Service]\\nNice=5\\n"}}),
    ("example.service", {}),
])
def test_normalize_rejects_invalid_unit_definitions(unit, entry):
    with pytest.raises(ValueError):
        normalize({"system": {unit: entry}})


@pytest.mark.parametrize("settings", [
    None,
    [],
    {"system": []},
    {"global": {}},
])
def test_normalize_rejects_invalid_scopes(settings):
    with pytest.raises(ValueError):
        normalize(settings)


def test_normalize_template_units_and_dropins_without_lifecycle():
    value = normalize({"user": {
        "worker@.service": {"dropins": {"10-local.conf": "[Service]\\nNice=5\\n"}},
    }})
    assert value["user"]["worker@.service"]["dropins"] == {"10-local.conf": "[Service]\\nNice=5\\n"}
    assert desired_files("worker@.service", value["user"]["worker@.service"]) == {
        "worker@.service.d/10-local.conf": MARKER + "\\n[Service]\\nNice=5\\n"
    }


def test_reconcile_requires_valid_managed_content_and_preserves_unmanaged_identical():
    desired = MARKER + "\\n" + BODY
    assert reconcile(BODY, desired) == desired
    with pytest.raises(ValueError, match="Malformed systemd directive"):
        reconcile(MARKER + "\\nnot a directive\\n", desired)
