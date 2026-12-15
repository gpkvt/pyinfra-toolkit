"""Verify periodic storage health policy without touching physical disks."""

import json
import subprocess

import pytest

from helpers import storage_health


DEVICE = "/dev/disk/by-id/nvme-EXAMPLE"
ENTRY = {"device": DEVICE, "type": "nvme", "interval_minutes": 30, "failure_unit": "storage-alert.service"}


@pytest.mark.parametrize("entry", [{"device": "/dev/sda"}, {"device": DEVICE + "-part1"},
                                   {**ENTRY, "type": "unsafe"}, {**ENTRY, "interval_minutes": True},
                                   {**ENTRY, "interval_minutes": 4}, {**ENTRY, "failure_unit": "x.service\nExecStart=bad"}])
def test_invalid_policy(entry):
    with pytest.raises(ValueError):
        storage_health.normalize({"archive": entry})


def test_duplicate_device_refused():
    with pytest.raises(ValueError, match="distinct"):
        storage_health.normalize({"archive": ENTRY, "other": ENTRY})


@pytest.mark.parametrize("code,data,expected", [
    (0, {"smart_status": {"passed": True}}, 0),
    (0, {"smart_status": {"passed": False}}, 1),
    (0, {}, 2), (2, {}, 2), (8, {"smart_status": {"passed": False}}, 1),
    (4, {"smart_status": {"passed": True}}, 2), (-9, {}, 2),
])
def test_health_verdict(monkeypatch, code, data, expected):
    def run(command, **kwargs):
        assert command == ["/usr/sbin/smartctl", "-j", "-H", "-d", "nvme", DEVICE]
        assert kwargs["capture_output"] and not kwargs["check"] and kwargs["timeout"] == 90
        return subprocess.CompletedProcess(command, code, stdout=json.dumps(data).encode())
    monkeypatch.setattr(storage_health.subprocess, "run", run)
    assert storage_health.check(DEVICE, "nvme") == expected


def test_monitor_unavailable(monkeypatch):
    def run(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("smartctl", 90)
    monkeypatch.setattr(storage_health.subprocess, "run", run)
    assert storage_health.check(DEVICE, "nvme") == 2


def test_timer_only_and_change_gating(pyinfra_task_harness):
    harness = pyinfra_task_harness
    paths = {storage_health.SCRIPT, "/etc/systemd/system/pyinfra-storage-health-archive.service",
             "/etc/systemd/system/pyinfra-storage-health-archive.timer"}
    answers = {("File", path): None for path in paths}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("workstation/storage.py", {"storage": {"enabled": True, "health_checks": {"archive": ENTRY}}})
    puts = {kw["dest"]: (kw, result) for ns, op, kw, result in harness.operation_results
            if (ns, op) == ("files", "put")}
    assert set(puts) == paths
    service = puts["/etc/systemd/system/pyinfra-storage-health-archive.service"][0]["src"].getvalue()
    assert "OnFailure=storage-alert.service\n" in service
    assert "OnActiveSec=5min\nOnUnitActiveSec=30min\n" in puts["/etc/systemd/system/pyinfra-storage-health-archive.timer"][0]["src"].getvalue()
    assert all(kw["service"].endswith(".timer") for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service"))
    reload = next(kw for ns, op, kw in harness.calls if (ns, op) == ("systemd", "daemon_reload"))
    assert not reload["_if"]()
    puts["/etc/systemd/system/pyinfra-storage-health-archive.service"][1].changed = True
    assert reload["_if"]()


def test_refuse_unmanaged_and_disable_owned(pyinfra_task_harness):
    harness = pyinfra_task_harness
    timer = "/etc/systemd/system/pyinfra-storage-health-archive.timer"
    answers = {("File", timer): {"user": "root"}, ("FileContents", timer): ["unmanaged"]}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    config = {"storage": {"enabled": True, "health_checks": {"archive": False}}}
    with pytest.raises(ValueError, match="unmanaged"):
        harness.load("workstation/storage.py", config)
    assert not harness.calls
    answers["FileContents", timer] = [storage_health.MARKER]
    harness.load("workstation/storage.py", config)
    state = next(kw for ns, op, kw in harness.calls if (ns, op) == ("systemd", "service"))
    assert not state["enabled"] and not state["running"]
    assert not any(ns == "files" for ns, _, _ in harness.calls)
