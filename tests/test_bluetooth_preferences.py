"""Verify selected BlueZ device properties with simulated D-Bus responses."""

import json

import pytest

from helpers import portable_preferences as prefs

ADAPTER = "AA:BB:CC:DD:EE:01"
DEVICE = "AA:BB:CC:DD:EE:02"
ADAPTER_PATH = "/org/bluez/hci0"
DEVICE_PATH = ADAPTER_PATH + "/dev_AA_BB_CC_DD_EE_02"


def objects(paired=True):
    return {
        ADAPTER_PATH: {"org.bluez.Adapter1": {"Address": {"type": "s", "data": ADAPTER}}},
        DEVICE_PATH: {"org.bluez.Device1": {
            "Address": {"type": "s", "data": DEVICE},
            "Adapter": {"type": "o", "data": ADAPTER_PATH},
            "Paired": {"type": "b", "data": paired},
            "Alias": {"type": "s", "data": "Keyboard"},
            "Trusted": {"type": "b", "data": False},
        }},
    }


def test_bluetooth_preview_and_apply_only_drift(monkeypatch):
    state = objects()
    calls = []

    def call(*args):
        calls.append(args)
        if args[-1] == "GetManagedObjects":
            return json.dumps({"type": "a{oa{sa{sv}}}", "data": [state]})
        assert args == (DEVICE_PATH, "org.freedesktop.DBus.Properties", "Set", "ssv", "org.bluez.Device1",
                        "Alias", "s", "Work keyboard")
        state[DEVICE_PATH]["org.bluez.Device1"]["Alias"]["data"] = "Work keyboard"
        return ""

    monkeypatch.setattr(prefs, "bluez_call", call)
    wanted = {ADAPTER: {DEVICE: {"Alias": "Work keyboard", "Trusted": False}}}
    assert prefs.reconcile_bluetooth_devices(wanted)
    assert len(calls) == 1
    assert prefs.reconcile_bluetooth_devices(wanted, apply=True)
    assert prefs.discover_bluetooth_device(ADAPTER, DEVICE) == wanted
    assert not prefs.reconcile_bluetooth_devices(wanted, apply=True)
    assert sum("Set" in args for args in calls) == 1


@pytest.mark.parametrize("state", [objects(False), {}])
def test_unpaired_or_missing_device_refused(monkeypatch, state):
    monkeypatch.setattr(prefs, "bluez_objects", lambda: state)
    with pytest.raises(ValueError, match="paired"):
        prefs.reconcile_bluetooth_devices({ADAPTER: {DEVICE: {"Trusted": True}}}, apply=True)


@pytest.mark.parametrize("options", [{"Pair": True}, {"Trusted": "yes"}, {"Alias": "bad\nname"}, {"Alias": "ghp_SYNTHETIC_ABC123"}])
def test_invalid_bluetooth_preferences(options):
    with pytest.raises(ValueError):
        prefs.normalize({"bluetooth_devices": {ADAPTER: {DEVICE: options}}})


def test_bluez_never_auto_starts_service(monkeypatch):
    def run(command, **kwargs):
        assert "--auto-start=no" in command
        assert kwargs["capture_output"] and kwargs["check"]
        return prefs.subprocess.CompletedProcess(command, 0, stdout=json.dumps({
            "type": "a{oa{sa{sv}}}", "data": [objects()]}))
    monkeypatch.setattr(prefs.subprocess, "run", run)
    assert prefs.bluez_objects() == objects()
