"""Test CUPS planning and discovery without connecting to real printers."""

import pytest

from helpers import cups_preferences


def test_queue_reconciliation_is_additive(tmp_path):
    settings = {"queues": {"office": "ipps://printer.example/ipp/print"}}
    calls = []
    def run(*args):
        calls.append(args)
        if args[0] == "lpstat":
            return "device for other: usb://existing\n"
        assert args == ("lpadmin", "-h", "localhost", "-p", "office", "-v",
                        "ipps://printer.example/ipp/print", "-m", "everywhere", "-E")
        return ""
    assert cups_preferences.reconcile(settings, "queues", tmp_path, run=run)
    assert len(calls) == 1
    assert cups_preferences.reconcile(settings, "queues", tmp_path, apply=True, run=run)
    assert calls[-1][0] == "lpadmin"
    assert not cups_preferences.reconcile(settings, "queues", tmp_path,
                                         run=lambda *_: "device for office: ipps://printer.example/ipp/print\n")
    with pytest.raises(ValueError, match="conflicts"):
        cups_preferences.reconcile(settings, "queues", tmp_path, apply=True,
                                   run=lambda *_: "device for office: ipp://other/ipp/print\n")


def test_user_preferences_only_change_selected_values(tmp_path):
    config = tmp_path / "lpoptions"
    original = "Default office media=A4 sides=one-sided private=synthetic-secret\nDest other media=Letter\n"
    config.write_text(original, encoding="utf-8")
    desired = {"default": "office", "options": {"office": {"media": "A4", "sides": "two-sided-long-edge"}}}
    calls = []
    def run(*args):
        calls.append(args)
        if args[0] == "lpstat":
            return "device for office: ipps://printer.example/ipp/print\n"
        return ""
    assert cups_preferences.reconcile(desired, "user", config, run=run)
    assert not calls
    assert cups_preferences.reconcile(desired, "user", config, apply=True, run=run)
    assert calls[-1] == ("lpoptions", "-h", "localhost", "-p", "office", "-o", "sides=two-sided-long-edge")
    assert config.read_text(encoding="utf-8") == original
    config.write_text(original.replace("one-sided", "two-sided-long-edge"), encoding="utf-8")
    calls.clear()
    assert not cups_preferences.reconcile(desired, "user", config, apply=True, run=run)
    assert not calls


@pytest.mark.parametrize("uri", ["ipp://user:pass@printer/ipp/print", "socket://printer", "ipps://printer/print?token=private"])
def test_unsupported_endpoints_refused(uri):
    with pytest.raises(ValueError):
        cups_preferences.normalize({"queues": {"office": uri}})
