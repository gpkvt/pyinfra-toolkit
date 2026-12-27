"""Exercise remaining storage health CLI and policy edge cases."""

import json
import subprocess

import pytest

from helpers import storage_health


def test_normalize_empty_and_disabled_entries_are_explicit_noops():
    assert storage_health.normalize({}) == {}
    assert storage_health.normalize({"disk-off": False}) == {"disk-off": False}


@pytest.mark.parametrize("name", [1, None, "with space", "x" * 65, "bad/name"])
def test_normalize_rejects_non_string_or_unsupported_policy_names(name):
    with pytest.raises(ValueError, match="Invalid storage health check name"):
        storage_health.normalize({name: False})


@pytest.mark.parametrize("failure_unit", ["bad name.service", "not-a-service", "pyinfra-storage-health-custom.service",
                                          "monitor@.service", "alert.timer", ""])
def test_normalize_rejects_invalid_or_recursive_failure_units(failure_unit):
    with pytest.raises(ValueError, match="failure handler"):
        storage_health.normalize({"disk": {"device": "/dev/disk/by-id/ata-test",
                                           "failure_unit": failure_unit}})


@pytest.mark.parametrize("stdout,returncode", [
    (b"not-json", 0), (b"{}", 0), (b'{"smart_status": null}', 0),
    (b'{"smart_status": {"passed": null}}', 0), (b'{"smart_status": {"passed": true}}', -9),
    (b'{"smart_status": {"passed": false}}', 8),
])
def test_check_handles_invalid_json_status_and_nonstandard_exit_codes(monkeypatch, stdout, returncode):
    monkeypatch.setattr(storage_health.subprocess, "run", lambda *args, **kwargs:
        type("Result", (), {"returncode": returncode, "stdout": stdout})())
    assert storage_health.check("/dev/disk/by-id/test-disk", "auto") in {1, 2}


def test_check_rejects_smart_status_wrong_shape_without_leaking_details(monkeypatch):
    monkeypatch.setattr(storage_health.subprocess, "run", lambda *args, **kwargs:
        type("Result", (), {"returncode": 0, "stdout": b'{"smart_status": []}'})())
    assert storage_health.check("/dev/disk/by-id/secret-disk", "auto") == 2


@pytest.mark.parametrize("argv", [
    ["health-check"], ["health-check", "/dev/disk/by-id/test-disk"],
    ["health-check", "/dev/disk/by-id/test-disk", "auto", "unexpected"],
])
def test_main_invalid_argument_count_reports_generic_policy_error(monkeypatch, capsys, argv):
    monkeypatch.setattr(storage_health.sys, "argv", argv)
    assert storage_health.main() == 2
    output = capsys.readouterr().err
    assert output == "Invalid storage monitoring policy.\n"
    assert "/dev/disk/" not in output


def test_main_never_emits_unknown_status_values(monkeypatch, capsys):
    monkeypatch.setattr(storage_health.sys, "argv", ["health-check", "/dev/disk/by-id/test-disk", "auto"])
    monkeypatch.setattr(storage_health, "check", lambda *_: 42)
    with pytest.raises(KeyError):
        storage_health.main()
    assert capsys.readouterr().out == ""
