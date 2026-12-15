"""Verify system and COSMIC sync parsing, entry points and no-op behavior."""

import os
import runpy
import subprocess
import sys

import pytest

from conftest import ROOT
import sync_inventory


def run_cli(name, monkeypatch, *args):
    path = ROOT / "scripts" / name
    monkeypatch.setattr(sys, "argv", [str(path), *map(str, args)])
    return runpy.run_path(str(path), run_name="__main__")


@pytest.fixture(name="checkout")
def fixture_checkout(tmp_path, monkeypatch):
    (tmp_path / "deploy.py").touch()
    (tmp_path / "group_data").mkdir()
    inventory = tmp_path / "group_data" / "@local.py"
    inventory.write_text("cosmic = {'enabled': False}\n", encoding="utf-8")
    (inventory.parent / "workstation.py").write_text("hostname = 'configured-workstation'\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return inventory


@pytest.mark.parametrize(("value", "kind", "expected"), [
    ("Left", "position", "left"), ("OnOverlap", "autohide", True), ("Never", "autohide", False),
    ("true", "bool", True), ("false", "bool", False), ("M", "dock-size", "normal"),
    ("XL", "panel-size", "xl"), ("Global", "behavior", "Global"), ("0", "integer", 0),
    ("42", "integer", 42),
])
def test_cosmic_supported_conversions(value, kind, expected):
    module = runpy.run_path(str(ROOT / "scripts/sync-cosmic.py"))
    assert module["convert_value"](value, kind) == expected


@pytest.mark.parametrize(("value", "kind"), [
    ("unsupported", "position"), ("unsupported", "autohide"), ("invalid", "bool"),
    ("invalid", "dock-size"), ("invalid", "panel-size"), ("invalid", "behavior"), ("-1", "integer"),
    ("not-an-integer", "integer"), ("unknown", "unknown"),
])
def test_cosmic_unsupported_conversions(value, kind):
    module = runpy.run_path(str(ROOT / "scripts/sync-cosmic.py"))
    with pytest.raises(ValueError):
        module["convert_value"](value, kind)


@pytest.mark.parametrize("value", ['[', '"not-list"', '[1]'])
def test_cosmic_rejects_malformed_applet_lists(value):
    module = runpy.run_path(str(ROOT / "scripts/sync-cosmic.py"))
    with pytest.raises(ValueError):
        module["parse_string_list"](value)


def test_cosmic_rejects_malformed_center_and_nonmapping_component():
    module = runpy.run_path(str(ROOT / "scripts/sync-cosmic.py"))
    with pytest.raises(ValueError):
        module["parse_center"]("None")
    with pytest.raises(ValueError):
        module["update_local_config"]("cosmic = {'dock': 1}\n", {"dock": {"position": "top"}})


@pytest.mark.parametrize(("script", "exists", "has_setting", "expected"), [
    ("sync-cosmic.py", False, False, 1),
    ("sync-cosmic.py", True, False, 0),
    ("export_cosmic_config.py", True, True, 0),
], ids=["missing", "empty", "compatibility"])
def test_cosmic_cli_never_writes_in_preview(checkout, monkeypatch, tmp_path, capsys, script, exists, has_setting, expected):
    config = tmp_path / "cosmic"
    if exists:
        config.mkdir()
    if has_setting:
        target = config / "com.system76.CosmicTheme.Mode/v1/is_dark"
        target.parent.mkdir(parents=True)
        target.write_text("true\n", encoding="utf-8")
    before = checkout.read_bytes()
    with pytest.raises(SystemExit) as exc:
        run_cli(script, monkeypatch, "--config-dir", config, "--inventory", checkout)
    assert exc.value.code == expected
    assert checkout.read_bytes() == before
    result = capsys.readouterr()
    if script == "export_cosmic_config.py":
        assert "Deprecated" in result.err
        assert "Preview only" in result.out


def test_system_cli_imports_persistent_settings_without_overwriting_existing(checkout, monkeypatch, tmp_path):
    etc = tmp_path / "etc"
    (etc / "default").mkdir(parents=True)
    (etc / "hostname").write_text("live-host\n", encoding="utf-8")
    (etc / "timezone").write_text("Europe/Berlin\n", encoding="utf-8")
    (etc / "default/locale").write_text('LANG="de_DE.UTF-8"\nOTHER=ignored\n', encoding="utf-8")
    (etc / "environment").write_text('EDITOR=vim\nVISUAL=nano\nIGNORED=value\n', encoding="utf-8")
    (etc / "default/keyboard").write_text('XKBLAYOUT=de\nXKBMODEL=pc105\n', encoding="utf-8")
    custom = etc / "custom.conf"
    custom.write_text("# comment\n\nkernel.test = 1 2 3\nkernel.other = -1 ; comment\n", encoding="utf-8")
    managed = etc / "99-local.conf"
    managed.write_text("kernel.managed=1\n", encoding="utf-8")
    checkout.write_text("timezone = 'UTC'\n", encoding="utf-8")
    args = ("--inventory", checkout, "--etc", etc, "--sysctl-file", managed, "--sysctl-file", custom, "--write")
    run_cli("sync-system.py", monkeypatch, *args)
    result = checkout.read_text(encoding="utf-8")
    values = {key: sync_inventory.assignment(result, key)[0] for key in
              ("hostname", "timezone", "locale", "editor", "visual_editor", "keyboard", "sysctl")}
    assert values == {
        "hostname": None, "timezone": "UTC", "locale": "de_DE.UTF-8", "editor": "vim",
        "visual_editor": "nano", "keyboard": {"layout": "de", "model": "pc105"},
        "sysctl": {"kernel.test": "1 2 3", "kernel.other": -1},
    }
    before = checkout.stat().st_mtime_ns
    run_cli("sync-system.py", monkeypatch, *args)
    assert checkout.stat().st_mtime_ns == before


@pytest.mark.parametrize("line", ["LANG=multiple tokens", "LANG="])
def test_system_rejects_nonliteral_assignments(tmp_path, line):
    module = runpy.run_path(str(ROOT / "scripts/sync-system.py"))
    path = tmp_path / "locale"
    path.write_text(line, encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported persistent setting"):
        module["read_fields"](path, {"LANG"})


@pytest.mark.parametrize("line", ["invalid", "bad key=1", "kernel.test=unsafe"])
def test_system_rejects_unsupported_sysctl_entries(tmp_path, line):
    module = runpy.run_path(str(ROOT / "scripts/sync-system.py"))
    path = tmp_path / "custom.conf"
    path.write_text(line, encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported sysctl"):
        module["read_sysctl"]([path])


def test_system_ignores_invalid_persistent_values(tmp_path):
    module = runpy.run_path(str(ROOT / "scripts/sync-system.py"))
    (tmp_path / "default").mkdir()
    (tmp_path / "hostname").write_text("invalid host", encoding="utf-8")
    (tmp_path / "default/locale").write_text("LANG=C", encoding="utf-8")
    (tmp_path / "environment").write_text("EDITOR='unsafe value'", encoding="utf-8")
    (tmp_path / "default/keyboard").write_text("XKBLAYOUT='invalid layout'", encoding="utf-8")
    assert not module["persistent_settings"](tmp_path)


def test_sync_all_cli_handles_process_start_failure_and_portability_option(checkout, monkeypatch):
    calls = []
    def run(command, **_kwargs):
        calls.append(command)
        if "sync-apt.py" in command[1]:
            raise OSError("synthetic execution failure")
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit) as exc:
        run_cli("sync-all.py", monkeypatch, "--inventory", checkout, "--only", "apt", "--only", "system", "--exclude-unverified")
    assert exc.value.code == 1
    assert len(calls) == 2
    assert "--exclude-unverified" in calls[0]
    assert "--exclude-unverified" not in calls[1]
    assert checkout.read_text(encoding="utf-8") == "cosmic = {'enabled': False}\n"


def test_sync_all_rejects_empty_selection(checkout, monkeypatch):
    module = runpy.run_path(str(ROOT / "scripts/sync-all.py"))
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected discovery"))
    args = ["--inventory", str(checkout)]
    for name in module["COLLECTORS"]:
        args.extend(("--skip", name))
    with pytest.raises(SystemExit) as exc:
        module["main"](args)
    assert exc.value.code == 2


def test_sync_apt_cli_excludes_baseline_and_managed_packages(checkout, monkeypatch, tmp_path):
    baseline = tmp_path / "baseline"
    baseline.write_text("baseline\n", encoding="utf-8")
    import apt_sources_sync  # pylint: disable=import-outside-toplevel
    monkeypatch.setattr(apt_sources_sync, "discover_sources", lambda: [])
    monkeypatch.setattr(apt_sources_sync, "local_distribution_indexes", set)
    def read(*command):
        if command[0] == "dpkg-query":
            return "managed\tno\tstandard\nmalformed\nmanual\tno\toptional\n"
        if command == ("apt-mark", "showmanual"):
            return "baseline managed manual"
        assert command[:3] == ("env", "LC_ALL=C", "apt-cache")
        assert command[-1:] == ("manual",)
        return "manual:\n  Candidate: 1.0\n"
    monkeypatch.setattr(sync_inventory, "read_command", read)
    run_cli("sync-apt.py", monkeypatch, "--inventory", checkout, "--baseline", baseline, "--write")
    assert sync_inventory.assignment(checkout.read_text(encoding="utf-8"), "apt_packages")[0] == ["manual"]


def test_apt_repository_candidates_without_index_filter(monkeypatch):
    module = runpy.run_path(str(ROOT / "scripts/sync-apt.py"))
    def read(*command):
        assert command[:3] == ("env", "LC_ALL=C", "apt-cache")
        return "manual:\n  Candidate: 1.0\n"
    monkeypatch.setitem(module["repository_candidates"].__globals__, "read_command", read)
    assert module["repository_candidates"]({"manual"}) == {"manual"}


def test_cosmic_empty_nonverbose_and_compatibility_import(checkout, monkeypatch, tmp_path, capsys):
    config = tmp_path / "empty-cosmic"
    config.mkdir()
    before = checkout.read_bytes()
    with pytest.raises(SystemExit) as exc:
        run_cli("sync-cosmic.py", monkeypatch, "--config-dir", config, "--inventory", checkout, "--no-verbose")
    assert exc.value.code == 0
    assert checkout.read_bytes() == before
    assert "No supported COSMIC settings found" not in capsys.readouterr().out
    runpy.run_path(str(ROOT / "scripts/export_cosmic_config.py"))
    assert "Deprecated" not in capsys.readouterr().err


def test_cosmic_literal_edit_preserves_unrelated_statements():
    module = runpy.run_path(str(ROOT / "scripts/sync-cosmic.py"))
    source = "cosmic = {}\nif False:\n    raise RuntimeError()\n"
    updated = module["update_local_config"](source, {"appearance": {"mode": "dark"}})
    assert updated.endswith("if False:\n    raise RuntimeError()\n")
    assert sync_inventory.assignment(updated, "cosmic")[0] == {"appearance": {"mode": "dark"}}


def test_apt_periodic_cli_preview_write_and_forwarding(checkout, monkeypatch, tmp_path, capsys):
    etc = tmp_path / "empty-etc"
    etc.mkdir()
    def read(*command):
        assert command == ("apt-config", "shell", "UPDATE", "APT::Periodic::Update-Package-Lists",
                           "UPGRADE", "APT::Periodic::Unattended-Upgrade")
        return "UPDATE='2'\nUPGRADE='7'\n"
    monkeypatch.setattr(sync_inventory, "read_command", read)
    args = ("--inventory", checkout, "--etc", etc, "--sync-apt-periodic")
    before = checkout.read_bytes()
    run_cli("sync-system.py", monkeypatch, *args)
    assert checkout.read_bytes() == before
    preview = capsys.readouterr().out
    assert "update_package_lists_interval" in preview and "unattended_upgrade_interval" in preview
    run_cli("sync-system.py", monkeypatch, *args, "--write")
    assert sync_inventory.assignment(checkout.read_text(encoding="utf-8"), "maintenance")[0] == {
        "enabled": False, "unattended_upgrades": False, "update_package_lists_interval": 2,
        "unattended_upgrade_interval": 7,
    }
    assert sync_inventory.assignment(checkout.read_text(encoding="utf-8"), "cosmic")[0] == {"enabled": False}
    before = checkout.stat().st_mtime_ns
    run_cli("sync-system.py", monkeypatch, *args, "--write")
    assert checkout.stat().st_mtime_ns == before
    module = runpy.run_path(str(ROOT / "scripts/sync-all.py"))
    options = module["parser_for_sync"]().parse_args(["--target", "local", "--sync-apt-periodic"])
    assert "--sync-apt-periodic" in module["collector_command"]("system", options, checkout)
    assert "--sync-apt-periodic" not in module["collector_command"]("apt", options, checkout)
