"""Exercise custom launcher management without touching the actual desktop."""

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
