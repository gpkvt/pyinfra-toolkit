"""Regression tests for the combined inventory sync command."""

from pathlib import Path
import subprocess

import pytest

from conftest import load_module


@pytest.fixture(name="runner")
def sync_runner(monkeypatch, tmp_path):
    module = load_module("scripts/sync-all.py", "tested_sync_all")
    group = tmp_path / "group_data"
    group.mkdir()
    for name in ("@local.py", "workstation.py"):
        (group / name).write_text("apt_packages = []\n", encoding="utf-8")
    monkeypatch.setattr(module, "repository_root", lambda: tmp_path)
    monkeypatch.setattr(module.os, "getuid", lambda: 1000)
    return module


def test_preview_runs_all_inventory_collectors(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **kwargs: calls.append((command, kwargs))
                        or subprocess.CompletedProcess(command, 0))
    inventory = tmp_path / "group_data/@local.py"
    before = inventory.read_bytes(), inventory.stat().st_mtime_ns
    assert runner.main([]) == 0
    scripts = {Path(command[1]).stem for command, _ in calls}
    expected = {path.stem for path in Path(runner.__file__).parent.glob("sync-*.py")}
    assert scripts == expected - {"sync-all", "sync-linkwarden"}
    for command, kwargs in calls:
        assert "--dry-run" in command and "--write" not in command
        assert "--diff" in command and "--verbose" in command
        expected_inventory = inventory.with_name("workstation.py") if Path(command[1]).stem in {"sync-cosmic", "sync-desktop", "sync-cups", "sync-scanners", "sync-power", "sync-storage"} else inventory
        assert command[command.index("--inventory") + 1] == str(expected_inventory)
        assert kwargs == {"check": False}
    assert (inventory.read_bytes(), inventory.stat().st_mtime_ns) == before


def test_selected_collectors_forward_only_relevant_arguments(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command)
                        or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "udev", "--target", "workstation",
                        "--write", "--no-diff", "--no-verbose", "--sync-sources",
                        "--rule-file", "/etc/udev/rules.d/90-test.rules"]) == 0
    assert [Path(command[1]).stem for command in calls] == ["sync-apt", "sync-udev"]
    for command in calls:
        assert "--write" in command and "--dry-run" not in command
        assert "--no-diff" in command and "--no-verbose" in command
        assert command[command.index("--inventory") + 1] == str(tmp_path / "group_data/workstation.py")
    assert "--sync-sources" in calls[0] and "--rule-file" not in calls[0]
    assert "--sync-sources" not in calls[1] and "--rule-file" in calls[1]


@pytest.mark.parametrize("mode,expected", [("--dry-run", ["apt", "flatpak", "system"]),
                                           ("--write", ["apt", "flatpak"])])
def test_failure_reporting(runner, monkeypatch, capsys, mode, expected):
    calls = []

    def execute(command, **_kwargs):
        name = Path(command[1]).stem.removeprefix("sync-")
        calls.append(name)
        return subprocess.CompletedProcess(command, int(name == "flatpak"))

    monkeypatch.setattr(runner.subprocess, "run", execute)
    assert runner.main(["--only", "apt", "--only", "flatpak", "--only", "system", mode]) == 1
    assert calls == expected
    captured = capsys.readouterr()
    assert "flatpak: failed" in captured.err
    assert "1 failed" in captured.out
    if mode == "--write":
        assert "Not run: system" in captured.out
        assert "may already have updated inventory" in captured.out


def test_invalid_destination_and_conflicting_modes_do_not_run_collectors(runner, monkeypatch, tmp_path):
    def unexpected(*_args, **_kwargs):
        pytest.fail("No collector should run")

    monkeypatch.setattr(runner.subprocess, "run", unexpected)
    with pytest.raises(SystemExit) as exc:
        runner.main(["--inventory", str(tmp_path / "missing.py")])
    assert exc.value.code == 1
    with pytest.raises(SystemExit) as exc:
        runner.main(["--write", "--dry-run"])
    assert exc.value.code == 2


def test_skip_custom_destination_and_explicit_secret_flag(runner, monkeypatch, tmp_path):
    calls = []
    inventory = tmp_path / "custom.py"
    inventory.write_text("apt_packages = []\n", encoding="utf-8")
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command)
                        or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--inventory", str(inventory), "--skip", "ufw", "--show-secrets"]) == 0
    assert calls and all(Path(command[1]).stem != "sync-ufw" for command in calls)
    assert all("--show-secrets" in command and str(inventory) in command for command in calls)


def test_root_is_refused(runner, monkeypatch):
    monkeypatch.setattr(runner.os, "getuid", lambda: 0)
    with pytest.raises(SystemExit) as exc:
        runner.main([])
    assert exc.value.code == 1


def test_explicit_local_target_overrides_cosmic_default(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command)
                        or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "cosmic", "--target", "local"]) == 0
    assert calls[0][calls[0].index("--inventory") + 1] == str(tmp_path / "group_data/@local.py")


def test_missing_default_destination_prevents_all_writes(runner, monkeypatch, tmp_path):
    (tmp_path / "group_data/workstation.py").unlink()
    monkeypatch.setattr(runner.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected collector"))
    with pytest.raises(SystemExit) as exc:
        runner.main(["--only", "apt", "--only", "cosmic", "--write"])
    assert exc.value.code == 1


def test_cups_flags_only_reach_cups_collector(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command)
                        or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "cups", "--printer-queue", "office",
                        "--printer-queue", "lab", "--printer-user-options"]) == 0
    assert len(calls) == 2
    apt = calls[0]
    cups = calls[1]
    assert "--queue" not in apt and "--user-options" not in apt
    assert [cups[index + 1] for index, value in enumerate(cups) if value == "--queue"] == ["office", "lab"]
    assert "--user-options" in cups and "--dry-run" in cups
    assert cups[cups.index("--inventory") + 1] == str(tmp_path / "group_data/workstation.py")


def test_syncthing_flags_only_reach_syncthing(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command)
                        or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "syncthing", "--syncthing-device", "peer",
                        "--syncthing-folder", "docs"]) == 0
    assert len(calls) == 2
    assert "--device" not in calls[0] and "--folder" not in calls[0]
    command = calls[1]
    assert command[command.index("--device") + 1] == "peer"
    assert command[command.index("--folder") + 1] == "docs"
    assert command[command.index("--inventory") + 1] == str(tmp_path / "group_data/@local.py")
    assert "--dry-run" in command


def test_desktop_launcher_flag_only_reaches_desktop(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command)
                        or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "desktop", "--desktop-launcher", "example.desktop"]) == 0
    assert len(calls) == 2
    assert "--launcher" not in calls[0]
    command = calls[1]
    assert command[command.index("--launcher") + 1] == "example.desktop"
    assert command[command.index("--inventory") + 1] == str(tmp_path / "group_data/workstation.py")
    assert "--dry-run" in command


def test_shell_file_forwarding(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "shell", "--shell-file", "/tmp/reviewed.zsh"]) == 0
    assert "--shell-file" not in calls[0]
    assert calls[1][calls[1].index("--shell-file") + 1] == "/tmp/reviewed.zsh"


def test_tlp_file_forwarding(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "power", "--tlp-file", "/etc/tlp.conf"]) == 0
    assert "--tlp-file" not in calls[0]
    assert calls[1][calls[1].index("--tlp-file") + 1] == "/etc/tlp.conf"
    assert calls[1][calls[1].index("--inventory") + 1] == str(tmp_path / "group_data/workstation.py")


def test_cosmic_display_file_requires_explicit_target(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    with pytest.raises(SystemExit):
        runner.main(["--only", "cosmic", "--cosmic-display-file", "/tmp/outputs.ron"])
    assert not calls
    assert runner.main(["--only", "cosmic", "--target", "local", "--cosmic-display-file", "/tmp/outputs.ron"]) == 0
    assert calls[0][calls[0].index("--display-file") + 1] == "/tmp/outputs.ron"


def test_editor_profile_flags_only_reach_editor_profiles(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "editor-profiles", "--editor-keybindings",
                        "--editor-profile", "Development", "--editor-snippet", "python.json"]) == 0
    assert "--editor-keybindings" not in calls[0]
    assert "--editor-keybindings" in calls[1]
    assert calls[1][calls[1].index("--editor-profile") + 1] == "Development"
    assert calls[1][calls[1].index("--editor-snippet") + 1] == "python.json"


def test_browser_resource_flags_only_reach_collector(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "browser-resources", "--browser-profile", "/tmp/profile",
                        "--bookmark-folder", "Docs", "--search-engine", "Example"]) == 0
    assert "--browser-profile" not in calls[0]
    assert calls[1][calls[1].index("--browser-profile") + 1] == "/tmp/profile"
    assert calls[1][calls[1].index("--bookmark-folder") + 1] == "Docs"
    assert calls[1][calls[1].index("--search-engine") + 1] == "Example"


def test_desktop_autostart_flag_only_reaches_desktop(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "desktop", "--desktop-autostart", "example.desktop"]) == 0
    assert "--autostart" not in calls[0]
    assert calls[1][calls[1].index("--autostart") + 1] == "example.desktop"
    assert "--dry-run" in calls[1]


def test_tmux_file_forwarding(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "shell", "--tmux-file", "/tmp/options.conf"]) == 0
    assert "--tmux-file" not in calls[0]
    assert calls[1][calls[1].index("--tmux-file") + 1] == "/tmp/options.conf"
    assert "--dry-run" in calls[1]


def test_mpd_and_storage_flags_only_reach_selected_collectors(runner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "mpd", "--only", "storage",
                        "--mpd-config", "/tmp/mpd.conf", "--storage-check", "first",
                        "--storage-check", "second", "--storage-unit-dir", "/tmp/units"]) == 0
    assert len(calls) == 3
    apt, mpd, storage = calls[0], calls[1], calls[2]
    assert "--mpd-config" not in apt and "--storage-check" not in apt
    assert mpd[mpd.index("--mpd-config") + 1] == "/tmp/mpd.conf"
    assert "--storage-check" not in mpd and "--storage-unit-dir" not in mpd
    assert "--mpd-config" not in storage
    assert [storage[index + 1] for index, value in enumerate(storage) if value == "--storage-check"] == ["first", "second"]
    assert storage[storage.index("--storage-unit-dir") + 1] == "/tmp/units"
    assert mpd[mpd.index("--inventory") + 1] == str(tmp_path / "group_data/@local.py")
    assert storage[storage.index("--inventory") + 1] == str(tmp_path / "group_data/workstation.py")


def test_preference_discovery_flags_only_reach_preferences(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **_kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0))
    assert runner.main(["--only", "apt", "--only", "preferences", "--no-discover-preferences",
                        "--preference-family", "gtk3", "--exclude-preference-family", "mc",
                        "--discover-kdeconnect", "--discover-bluetooth"]) == 0
    assert len(calls) == 2
    for flag in ("--no-discover-preferences", "--preference-family", "--exclude-preference-family",
                 "--discover-kdeconnect", "--discover-bluetooth"):
        assert flag not in calls[0] and flag in calls[1]
    assert calls[1][calls[1].index("--preference-family") + 1] == "gtk3"
    assert calls[1][calls[1].index("--exclude-preference-family") + 1] == "mc"
