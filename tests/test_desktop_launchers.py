"""Exercise custom launcher management without touching the actual desktop."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from helpers.desktop_preferences import launcher_text, parse_launcher, reconcile_launchers, validate_launchers
from helpers.config_drift import desktop_current


ENTRY = {"Name": "Example", "Exec": "example %U", "Icon": "example", "Terminal": "false"}


def test_preview_create_and_noop(tmp_path):
    directory = tmp_path / ".local/share/applications"
    desired = {"example.desktop": ENTRY}
    assert reconcile_launchers(directory, desired)
    assert not directory.exists()
    assert reconcile_launchers(directory, desired, apply=True)
    path = directory / "example.desktop"
    assert parse_launcher(path.read_text(encoding="utf-8")) == {"Type": "Application", **ENTRY}
    before = path.stat().st_mtime_ns
    assert not reconcile_launchers(directory, desired, apply=True)
    assert path.stat().st_mtime_ns == before
    path.chmod(0o640)
    assert reconcile_launchers(directory, {"example.desktop": {**ENTRY, "Name": "Changed"}}, apply=True)
    assert path.stat().st_mode & 0o777 == 0o640
    assert parse_launcher(path.read_text(encoding="utf-8"))["Name"] == "Changed"
    assert not reconcile_launchers(directory, {}, apply=True)
    assert path.exists()


def test_unmanaged_conflict_is_never_overwritten(tmp_path):
    directory = tmp_path / ".local/share/applications"
    directory.mkdir(parents=True)
    path = directory / "example.desktop"
    original = launcher_text(ENTRY).split("\n", 1)[1]
    path.write_text(original, encoding="utf-8")
    assert not reconcile_launchers(directory, {"example.desktop": ENTRY}, apply=True)
    with pytest.raises(ValueError, match="unmanaged"):
        reconcile_launchers(directory, {"first.desktop": ENTRY, "example.desktop": {**ENTRY, "Name": "Changed"}}, apply=True)
    assert path.read_text(encoding="utf-8") == original
    assert not (directory / "first.desktop").exists()


def test_symlinks_refused(tmp_path):
    directory = tmp_path / ".local/share/applications"
    directory.mkdir(parents=True)
    target = tmp_path / "untouched"
    target.write_text("private", encoding="utf-8")
    (directory / "example.desktop").symlink_to(target)
    with pytest.raises(ValueError, match="Unsafe"):
        reconcile_launchers(directory, {"example.desktop": ENTRY}, apply=True)
    assert target.read_text(encoding="utf-8") == "private"


@pytest.mark.parametrize("identity,entry", [
    ("../escape.desktop", ENTRY), ("example.desktop", {**ENTRY, "Exec": "app --token=SYNTHETIC_ABC123"}),
    ("example.desktop", {**ENTRY, "Exec": "app\nHidden=true"}),
    ("example.desktop", {**ENTRY, "Exec": "app %X"}),
    ("example.desktop", {**ENTRY, "DBusActivatable": "true"}),
])
def test_invalid_launchers(identity, entry):
    with pytest.raises(ValueError) as error:
        validate_launchers({identity: entry})
    assert "SYNTHETIC_ABC123" not in str(error.value)


def test_ambiguous_entry_rejected():
    with pytest.raises(ValueError):
        parse_launcher("[Desktop Entry]\nName=First\nName=Second\nExec=example\n")


def test_literal_percent_field_code():
    entry = {**ENTRY, "Exec": "example %%x %U"}
    assert parse_launcher(launcher_text(entry))["Exec"] == entry["Exec"]


def test_drift_reports_missing_and_matching_launchers(tmp_path):
    directory = tmp_path / ".local/share/applications"
    desired = {"example.desktop": ENTRY}
    config = {"enabled": True, "launchers": desired}
    assert desktop_current(config, tmp_path) is False
    assert not directory.exists()
    reconcile_launchers(directory, desired, apply=True)
    assert desktop_current(config, tmp_path) is True


def test_autostart_mask_and_login_entry(tmp_path):
    directory = tmp_path / ".config/autostart"
    desired = {"example.desktop": ENTRY, "vendor.desktop": {"Hidden": "true"}}
    assert reconcile_launchers(directory, desired, autostart=True)
    assert not directory.exists()
    assert reconcile_launchers(directory, desired, apply=True, autostart=True)
    mask = directory / "vendor.desktop"
    assert parse_launcher(mask.read_text(encoding="utf-8"), autostart=True) == {"Type": "Application", "Hidden": "true"}
    before = mask.read_bytes(), mask.stat().st_mtime_ns
    assert not reconcile_launchers(directory, desired, apply=True, autostart=True)
    assert (mask.read_bytes(), mask.stat().st_mtime_ns) == before
    assert desktop_current({"enabled": True, "autostart": desired}, tmp_path) is True
    mask.unlink()
    assert desktop_current({"enabled": True, "autostart": desired}, tmp_path) is False
    assert not mask.exists()
    assert reconcile_launchers(directory, desired, apply=True, autostart=True)
    assert not reconcile_launchers(directory, {}, apply=True, autostart=True)
    assert mask.exists()


def test_autostart_preserves_unmanaged_mask_and_refuses_conflict(tmp_path):
    directory = tmp_path / ".config/autostart"
    directory.mkdir(parents=True)
    path = directory / "vendor.desktop"
    path.write_text("[Desktop Entry]\nHidden=true\n", encoding="utf-8")
    original = path.read_bytes()
    assert not reconcile_launchers(directory, {"vendor.desktop": {"Hidden": "true"}}, apply=True, autostart=True)
    with pytest.raises(ValueError, match="unmanaged"):
        reconcile_launchers(directory, {"vendor.desktop": ENTRY, "first.desktop": ENTRY}, apply=True, autostart=True)
    assert path.read_bytes() == original
    assert not (directory / "first.desktop").exists()


@pytest.mark.parametrize("entry", [
    {"Hidden": "false"}, {"Hidden": True}, {"Type": "Link", "Hidden": "true"},
    {**ENTRY, "OnlyShowIn": "COSMIC;", "NotShowIn": "GNOME;"},
    {**ENTRY, "Exec": "app --token=SYNTHETIC_ABC123"},
])
def test_invalid_autostart(entry):
    with pytest.raises(ValueError):
        validate_launchers({"example.desktop": entry}, autostart=True)
    with pytest.raises(ValueError):
        validate_launchers({"example.desktop": {"Hidden": "true"}})


def test_managed_autostart_mask_can_be_replaced(tmp_path):
    directory = tmp_path / ".config/autostart"
    assert reconcile_launchers(directory, {"example.desktop": {"Hidden": "true"}}, apply=True, autostart=True)
    path = directory / "example.desktop"
    path.chmod(0o640)
    assert reconcile_launchers(directory, {"example.desktop": ENTRY}, apply=True, autostart=True)
    assert parse_launcher(path.read_text(encoding="utf-8"), autostart=True) == {"Type": "Application", **ENTRY}
    assert path.stat().st_mode & 0o777 == 0o640


def test_autostart_protocol_never_executes_entry(tmp_path):
    directory = tmp_path / ".config/autostart"
    marker = tmp_path / "must-not-execute"
    payload = json.dumps({"example.desktop": {"Name": "Example", "Exec": f"touch {marker}"}})
    script = Path(__file__).resolve().parents[1] / "helpers/desktop_preferences.py"
    for mode, expected in (("status", "needed"), ("apply", "needed"), ("status", "current"), ("apply", "current")):
        result = subprocess.run([sys.executable, str(script), mode, str(directory), "autostart"],
                                input=payload, text=True, capture_output=True, check=True)
        assert result.stdout.strip() == expected
        assert not result.stderr and not marker.exists()
        if mode == "status" and expected == "needed":
            assert not directory.exists()
    assert (directory / "example.desktop").is_file()
