"""Shared sync CLI and safety regression tests."""

import argparse

import pytest

from sync_common import (add_sync_arguments, destination, finish, inventory_mapping, report_extensions,
                         report_mapping, report_inventory_changes, report_sensitive, sensitive_changes,
                         contains_secret, report_discovery, report_detail)


def test_sync_common_cli_and_atomic_write(tmp_path, capsys):
    """Preview is safe; writes preserve mode and reject stale destinations."""
    parser = argparse.ArgumentParser()
    add_sync_arguments(parser)
    directory = tmp_path / "group_data"
    directory.mkdir()
    path = directory / "@local.py"
    path.write_text("old\n", encoding="utf-8")
    path.chmod(0o640)
    args = parser.parse_args([])
    assert destination(args, tmp_path) == path
    finish(path, "old\n", "new\n", args.write)
    assert path.read_text() == "old\n"
    assert "Preview only" in capsys.readouterr().out
    finish(path, "old\n", "new\n", parser.parse_args(["--write"]).write)
    assert path.read_text() == "new\n"
    assert path.stat().st_mode & 0o777 == 0o640
    before = path.stat().st_mtime_ns
    finish(path, "new\n", "new\n", True)
    assert path.stat().st_mtime_ns == before
    with pytest.raises(ValueError, match="changed"):
        finish(path, "old\n", "other\n", True)
    with pytest.raises(SystemExit):
        parser.parse_args(["--write", "--dry-run"])
    link = directory / "workstation.py"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        destination(parser.parse_args(["--target", "workstation"]), tmp_path)


def test_sync_reporting_hides_values_and_reports_ids(tmp_path, capsys):
    """Report real differences, including commented-out and normalized IDs."""
    source = 'other = undefined()\nvscodium = {"extensions": ["Vendor.Tool", # "vendor.other"\n]}\n'
    before = inventory_mapping(source, "vscodium")
    report_extensions(before["extensions"], ["vendor.tool", "vendor.other"],
                      installed=2, normalize=True)
    report_mapping("Settings", {"private": "secret", "same": 1},
                   {"private": "new-secret", "added": 2, "same": 1})
    path = tmp_path / "@local.py"
    finish(path, source, source, False)
    output = capsys.readouterr().out
    assert "Add: vendor.other" in output
    assert "2 installed, 1 configured, 2 proposed, 1 added, 0 removed" in output
    assert "Normalize capitalization: 1" in output
    assert "Settings: 1 added, 0 removed, 1 changed, 1 unchanged." in output
    assert str(path) in output and "No changes." in output
    assert "secret" not in output and "private" not in output
    report_mapping("Preferences", {"browser.old": 1, "browser.update": "secret"},
                   {"browser.new": True, "browser.update": "new-secret"}, show_keys=True)
    output = capsys.readouterr().out
    assert "Add: browser.new" in output
    assert "Remove: browser.old" in output
    assert "Update: browser.update" in output
    assert "secret" not in output


def test_sync_semantic_report_redacts_and_lists_changes(tmp_path, capsys):
    """Show safe values, ordered rule positions and redacted secrets in both modes."""
    path = tmp_path / "@local.py"
    original = (
        "unrelated = secret_function()\n"
        "mullvad_browser_prefs = {'browser.tabs.minWidth': 90, 'browser.private.token': 'secret-old'}\n"
        "usbguard = {'rules': ['allow password=secret-device-a', 'block password=secret-device-b']}\n"
        "vscodium = {'settings': {'editor.fontSize': 12, 'other': 'secret-url'}}\n"
    )
    updated = original.replace("90,", "110,").replace("secret-old", "secret-new").replace(
        "['allow password=secret-device-a', 'block password=secret-device-b']",
        "['block password=secret-device-b', 'allow password=secret-device-a']",
    ).replace("'editor.fontSize': 12", "'editor.fontSize': 14")
    path.write_text(original)
    report_inventory_changes(original, updated)
    output = capsys.readouterr().out
    assert "mullvad_browser_prefs: 2 changed" in output
    assert "vscodium: 1 changed" in output
    assert "usbguard:" in output
    assert "90 -> 110" not in output
    assert "secret-" not in output and "secret_function" not in output
    assert path.read_text() == original
    report_inventory_changes(original, updated, diff=True)
    output = capsys.readouterr().out
    assert "browser.tabs.minWidth: 90 -> 110" in output
    assert "editor.fontSize: 12 -> 14" in output
    assert "rules.[1]" in output or "rules.[2]" in output
    assert "browser.private.token: changed (value hidden)" in output
    assert "[redacted] -> [redacted]" not in output
    assert "secret-" not in output
    assert path.read_text() == original
    finish(path, original, original, True, diff=True)
    assert "No changes." in capsys.readouterr().out


def test_sync_sensitive_values_never_written(tmp_path, capsys, monkeypatch):
    """Sensitive output is opt-in and does not permit plaintext or vault writes."""
    path = tmp_path / "@local.py"
    original = "vscodium = {'settings': {}}\n"
    proposed = "vscodium = {'settings': {'example.apiToken': 'test-credential-123'}}\n"
    path.write_text(original)
    assert contains_secret({"apiToken": "test-credential-123"})
    assert sensitive_changes(original, proposed)
    with pytest.raises(ValueError, match="Sensitive"):
        finish(path, original, proposed, True)
    assert "test-credential-123" not in capsys.readouterr().out
    assert path.read_text() == original
    with pytest.raises(ValueError, match="Sensitive"):
        finish(path, original, proposed, True, show_secrets=True)
    output = capsys.readouterr().out
    assert "test-credential-123" in output and "gpg-vault edit" in output
    assert path.read_text() == original
    assert list(tmp_path.iterdir()) == [path]
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    report_sensitive({"example": "test-credential-123"})
    assert "test-credential-123" not in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _prompt: "yes")
    report_sensitive({"example": "test-credential-123"})
    assert "test-credential-123" in capsys.readouterr().out


def test_grouped_diff_ignores_package_and_mapping_order(capsys):
    original = "apt_packages = ['zsh', 'curl']\nkeyboard = {'layout': 'us', 'model': 'pc105'}\n"
    updated = "apt_packages = ['curl', 'zsh', 'zplug']\nkeyboard = {'model': 'pc105', 'layout': 'us'}\n"
    report_inventory_changes(original, updated, diff=True)
    assert capsys.readouterr().out == "apt_packages:\n  + 'zplug'\n"
    report_inventory_changes(original, updated)
    assert capsys.readouterr().out == "apt_packages: 1 added\n"


@pytest.mark.parametrize("flags,diff,summary,detail", [
    ([], True, True, True),
    (["--no-verbose"], True, False, False),
    (["--no-diff"], False, True, True),
    (["--no-diff", "--no-verbose"], False, True, False),
    (["--diff", "--verbose"], True, True, True),
])
def test_sync_reporting_modes(tmp_path, capsys, flags, diff, summary, detail):
    """Verbosity is independent of semantic changes and never writes inventory."""
    parser = argparse.ArgumentParser()
    add_sync_arguments(parser)
    args = parser.parse_args(flags)
    assert args.diff is diff
    assert args.verbose is detail
    path = tmp_path / "@local.py"
    source = "apt_packages = ['curl']\n"
    path.write_text(source)
    before = path.stat().st_mtime_ns
    report_discovery(args, "Discovery summary")
    report_detail(args, "Excluded package")
    finish(path, source, source, args.write, diff=args.diff, verbose=args.verbose)
    output = capsys.readouterr().out
    assert ("Discovery summary" in output) is summary
    assert ("Excluded package" in output) is detail
    if args.diff and not args.verbose:
        assert output == "No proposed inventory changes.\n"
    else:
        assert "No changes." in output
    assert path.read_text() == source
    assert path.stat().st_mtime_ns == before


@pytest.mark.parametrize("name,value,expected", [
    ("ssh_config", {"example": "    HostName example.invalid\\n    User alice"}, "HostName example.invalid"),
    ("usbguard", {"rules": ['allow id 1234:5678 serial "example"']}, "allow id 1234:5678"),
    ("cron_jobs", [{"command": "/usr/bin/true", "minute": "*/5"}], "/usr/bin/true"),
    ("udev", {"90-custom.rules": 'SUBSYSTEM=="usb", MODE="0660"'}, "0660"),
    ("mullvad_browser_prefs", {"browser.startup.homepage": "https://example.invalid"}, "https://example.invalid"),
    ("vscodium", {"settings": {"editor.fontFamily": "Example Mono"}}, "Example Mono"),
    ("cosmic", {"panel": {"size": "large"}}, "large"),
    ("mullvad_extensions", {"example": {"url": "https://example.invalid/addon.xpi"}}, "addon.xpi"),
])
def test_reviewable_configuration_diff(name, value, expected, capsys):
    """Ordinary configuration is visible without a category-specific allowlist."""
    report_inventory_changes("", f"{name} = {value!r}\n", diff=True)
    assert expected in capsys.readouterr().out


def test_credential_bearing_mapping_key_blocks_write(tmp_path, capsys):
    """Credential-bearing keys are never printed or written without protection."""
    path = tmp_path / "@local.py"
    original = "vscodium = {}\n"
    credential = "github_pat_SYNTHETIC_12345"
    proposed = f"vscodium = {{'settings': {{{credential!r}: True}}}}\n"
    path.write_text(original)
    report_inventory_changes(original, proposed, diff=True)
    assert credential not in capsys.readouterr().out
    with pytest.raises(ValueError, match="Sensitive"):
        finish(path, original, proposed, True)
    assert credential not in capsys.readouterr().out
    assert path.read_text() == original
