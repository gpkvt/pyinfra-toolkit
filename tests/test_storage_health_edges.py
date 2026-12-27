"""Cover storage-health policy validation and safe status reporting."""

import json
import subprocess

import pytest

from helpers import storage_health


@pytest.mark.parametrize("name,entry", [
    ("disk1", {"device": "/dev/disk/by-id/ata-disk_one", "type": "ata"}),
    ("disk-2", {"device": "/dev/disk/by-id/nvme-disk_2", "type": "nvme", "interval_minutes": 5}),
    ("sda", {"device": "/dev/disk/by-id/scsi-123", "interval_minutes": 10080}),
    ("disk", False),
])
def test_normalize_accepts_reviewed_disk_policy(name, entry):
    result = storage_health.normalize({name: entry})
    assert result[name] is entry if entry is False else result[name]["device"] == entry["device"]


@pytest.mark.parametrize("settings", [
    None, [], {"bad name": False}, {"disk": "enabled"}, {"disk": {"device": "/dev/sda"}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk-part1"}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "type": "unknown"}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "interval_minutes": 4}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "interval_minutes": 10081}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "interval_minutes": True}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "extra": True}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "failure_unit": "pyinfra-storage-health-other.service"}},
    {"disk": {"device": "/dev/disk/by-id/ata-disk", "failure_unit": "other@.service"}},
    {"one": {"device": "/dev/disk/by-id/same"}, "two": {"device": "/dev/disk/by-id/same"}},
])
def test_normalize_rejects_unsafe_or_ambiguous_policy(settings):
    with pytest.raises(ValueError):
        storage_health.normalize(settings)


def test_units_render_isolated_service_and_timer_with_optional_failure_handler():
    rendered = storage_health.units("disk1", {"device": "/dev/disk/by-id/ata-disk",
        "type": "ata", "interval_minutes": 30, "failure_unit": "smart-alert.service"})
    service = rendered["pyinfra-storage-health-disk1.service"]
    timer = rendered["pyinfra-storage-health-disk1.timer"]
    assert "OnFailure=smart-alert.service" in service
    assert "ExecStart=/usr/bin/python3 /etc/pyinfra-storage-health.py /dev/disk/by-id/ata-disk ata" in service
    assert "TimeoutStartSec=120" in service and "NoNewPrivileges=true" in service
    assert "OnUnitActiveSec=30min" in timer and "WantedBy=timers.target" in timer
    assert "OnFailure=" not in storage_health.units("disk2", {
        "device": "/dev/disk/by-id/nvme-disk", "type": "auto", "interval_minutes": 60,
        "failure_unit": None})["pyinfra-storage-health-disk2.service"]


@pytest.mark.parametrize("returncode,stdout,expected", [
    (0, {"smart_status": {"passed": True}}, 0),
    (0, {"smart_status": {"passed": False}}, 1),
    (1, {"smart_status": {"passed": True}}, 2),
    (2, {"smart_status": {"passed": True}}, 2),
    (4, {"smart_status": {"passed": False}}, 2),
    (8, {"smart_status": {"passed": False}}, 1),
    (0, {}, 2),
    (0, {"smart_status": {}}, 2),
])
def test_check_classifies_smartctl_exit_bits_and_health(monkeypatch, returncode, stdout, expected):
    monkeypatch.setattr(storage_health.subprocess, "run", lambda *args, **kwargs:
        type("Result", (), {"returncode": returncode, "stdout": json.dumps(stdout).encode()})())
    assert storage_health.check("/dev/disk/by-id/test-disk", "auto") == expected


@pytest.mark.parametrize("error", [OSError("missing smartctl"), subprocess.TimeoutExpired("smartctl", 90),
                                  ValueError("invalid JSON"), TypeError("invalid payload")])
def test_check_returns_unavailable_for_command_or_parse_errors(monkeypatch, error):
    monkeypatch.setattr(storage_health.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(error))
    assert storage_health.check("/dev/disk/by-id/test-disk", "auto") == 2


def test_main_emits_only_fixed_health_status(monkeypatch, capsys):
    monkeypatch.setattr(storage_health.sys, "argv", ["health-check", "/dev/disk/by-id/secret-disk", "auto"])
    monkeypatch.setattr(storage_health, "check", lambda *_: 0)
    assert storage_health.main() == 0
    assert capsys.readouterr().out == "SMART health check passed.\n"
    monkeypatch.setattr(storage_health, "check", lambda *_: 1)
    assert storage_health.main() == 1
    assert capsys.readouterr().err == "SMART health check reported a drive problem.\n"
    monkeypatch.setattr(storage_health, "check", lambda *_: 2)
    assert storage_health.main() == 2
    assert capsys.readouterr().err == "SMART health check unavailable.\n"


def test_main_rejects_invalid_device_without_exposing_it(monkeypatch, capsys):
    monkeypatch.setattr(storage_health.sys, "argv", ["health-check", "/dev/sda", "auto"])
    assert storage_health.main() == 2
    output = capsys.readouterr().err
    assert "Invalid storage monitoring policy." in output
    assert "/dev/sda" not in output
