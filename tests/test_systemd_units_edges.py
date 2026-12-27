"""Cover systemd unit content, lifecycle policy and managed-file reconciliation."""

import pytest

from helpers import systemd_units


@pytest.mark.parametrize("unit", ["example.service", "backup.timer", "listener.socket", "watch.path",
                                  "user@1000.service", "foo-bar_1.service"])
def test_normalize_accepts_supported_unit_names_and_reviewed_content(unit):
    section = unit.rsplit(".", 1)[1].capitalize()
    result = systemd_units.normalize({"system": {unit: {"content": f"[Unit]\nDescription=Fixture\n[{section}]\n"}}})
    assert result["system"][unit]["content"] == f"[Unit]\nDescription=Fixture\n[{section}]\n"


@pytest.mark.parametrize("unit", ["", "../escape.service", "bad name.service", ".hidden.service",
                                  "example.target", "example.mount", "x" * 190 + ".service"])
def test_normalize_rejects_unsupported_unit_names(unit):
    with pytest.raises(ValueError):
        systemd_units.normalize({"system": {unit: {"content": "[Unit]\nDescription=Fixture\n"}}})


@pytest.mark.parametrize("text", [
    "", "plain text", "[Unit]\nDescription=secret token=abc123\n",
    "[Unit]\nEnvironment=PASSWORD=fixture-secret\n",
    "[Service]\nSetCredential=token:secret\n",
    "[Service]\nSetCredentialEncrypted=token\n",
    "[Unit]\nDescription=Bearer secret-token\n",
    "[Unit]\nExecStart=/bin/sh -c\\\n",
    "[Unit]\nDescription=nonprintable\x00",
    "[Unit]\n" + "x" * 65537,
])
def test_validate_content_rejects_sensitive_malformed_or_oversized_content(text):
    with pytest.raises(ValueError):
        systemd_units.validate_content(text)


def test_validate_content_accepts_comments_and_normalizes_managed_marker():
    text = "# Managed by pyinfra-toolkit\n[Unit]\n# reviewed\nDescription=Fixture\n"
    assert systemd_units.validate_content(text) == "[Unit]\n# reviewed\nDescription=Fixture\n"


@pytest.mark.parametrize("entry", [
    {"content": "[Unit]\nDescription=Fixture\n", "enabled": "yes"},
    {"content": "[Unit]\nDescription=Fixture\n", "running": 1},
    {"content": "[Unit]\nDescription=Fixture\n", "restart_on_change": "true"},
    {"content": "[Unit]\nDescription=Fixture\n", "extra": True},
    {"content": "[Unit]\nDescription=Fixture\n", "running": False, "restart_on_change": True},
    {"content": "[Unit]\nDescription=Fixture\n", "dropins": {"../unsafe.conf": "[Service]\n"}},
    {"content": "[Unit]\nDescription=Fixture\n", "dropins": {"bad name.conf": "[Service]\n"}},
    {"content": "[Unit]\nDescription=Fixture\n", "dropins": "not-a-map"},
    {},
])
def test_normalize_rejects_invalid_lifecycle_or_dropin_settings(entry):
    with pytest.raises(ValueError):
        systemd_units.normalize({"system": {"example.service": entry}})


def test_normalize_rejects_template_unit_lifecycle_settings():
    with pytest.raises(ValueError, match="Template unit lifecycle"):
        systemd_units.normalize({"system": {"worker@.service": {
            "content": "[Unit]\nDescription=Fixture\n", "enabled": True}}})


def test_normalize_accepts_user_scope_and_multiple_dropins():
    result = systemd_units.normalize({"user": {"example.service": {
        "dropins": {"override.conf": "[Service]\nRestart=on-failure\n",
                    "limits.conf": "[Service]\nLimitNOFILE=4096\n"}}}})
    assert set(result["user"]["example.service"]["dropins"]) == {"override.conf", "limits.conf"}


def test_desired_files_renders_main_unit_and_dropins_with_ownership_marker():
    entry = {"content": "[Unit]\nDescription=Fixture\n",
             "dropins": {"override.conf": "[Service]\nRestart=on-failure\n"}}
    files = systemd_units.desired_files("example.service", entry)
    assert files["example.service"].startswith(systemd_units.MARKER + "\n")
    assert files["example.service.d/override.conf"].endswith("Restart=on-failure\n")


def test_reconcile_adopts_identical_file_and_replaces_owned_content():
    desired = systemd_units.MARKER + "\n[Unit]\nDescription=New\n"
    assert systemd_units.reconcile(desired, desired) is None
    old = systemd_units.MARKER + "\n[Unit]\nDescription=Old\n"
    assert systemd_units.reconcile(old, desired) == desired


def test_reconcile_refuses_unmanaged_file_and_invalid_owned_content():
    desired = systemd_units.MARKER + "\n[Unit]\nDescription=New\n"
    with pytest.raises(ValueError, match="unmanaged"):
        systemd_units.reconcile("[Unit]\nDescription=User content\n", desired)
    with pytest.raises(ValueError):
        systemd_units.reconcile(systemd_units.MARKER + "\nmalformed", desired)


def test_reconcile_adopts_exact_unmarked_content_without_overwriting_user_file():
    desired = systemd_units.MARKER + "\n[Unit]\nDescription=Fixture\n"
    assert systemd_units.reconcile("[Unit]\nDescription=Fixture\n", desired) == desired
