"""Exercise freedesktop preference merges, deployment and discovery."""

from pathlib import Path
from types import SimpleNamespace
import os

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.desktop_preferences import merge_mime, merge_directories, discover_mime, discover_directories, validate


def test_mime():
    lines = ["# preserved", "[Default Applications]", "text/plain=old.desktop;", "image/png=keep.desktop;",
             "[Added Associations]", "text/plain=keep.desktop;"]
    desired = {"text/plain": ["new.desktop", "fallback.desktop"], "video/mp4": ["video.desktop"]}
    result = merge_mime(lines, desired)
    assert result == ["# preserved", "[Default Applications]", "text/plain=new.desktop;fallback.desktop;",
                      "image/png=keep.desktop;", "video/mp4=video.desktop;", "[Added Associations]", "text/plain=keep.desktop;"]
    assert merge_mime(result, desired) == result
    assert discover_mime(result) == {**desired, "image/png": ["keep.desktop"]}


def test_dirs():
    lines = ["# comment", 'XDG_DOCUMENTS_DIR="$HOME/Documents"', 'XDG_DOWNLOAD_DIR="/external"']
    result = merge_directories(lines, {"MUSIC": "My Music", "DOCUMENTS": "."})
    assert result == ["# comment", 'XDG_DOCUMENTS_DIR="$HOME"', 'XDG_DOWNLOAD_DIR="/external"', 'XDG_MUSIC_DIR="$HOME/My Music"']
    assert discover_directories(result) == {"DOCUMENTS": ".", "MUSIC": "My Music"}
    assert merge_directories(result, {"MUSIC": "My Music", "DOCUMENTS": "."}) == result


@pytest.mark.parametrize("bad", ["../escape", "/absolute", "$(command)", "a\\b", "a\nb"])
def test_invalid(bad):
    with pytest.raises(ValueError):
        validate({}, {"MUSIC": bad})


def test_ambiguity():
    with pytest.raises(ValueError):
        merge_mime(["[Default Applications]", "[Default Applications]"], {"text/plain": ["app.desktop"]})
    with pytest.raises(ValueError):
        merge_directories(['XDG_MUSIC_DIR="$HOME/a"', 'XDG_MUSIC_DIR="$HOME/b"'], {"MUSIC": "c"})


@pytest.mark.parametrize("previous,changed", [("old.desktop", True), ("app.desktop", False)])
def test_deploy_updates_only_different_values(pyinfra_task_harness, previous, changed):
    harness = pyinfra_task_harness
    data = {"username": "tester", "usergroup": "tester", "homedir": "/home/tester",
            "desktop": {"enabled": True, "packages": [], "mime_defaults": {"text/plain": ["app.desktop"]}}}
    facts = {("File", "/home/tester/.config/mimeapps.list"): {"user": "tester", "group": "tester", "mode": 640},
             ("FileContents", "/home/tester/.config/mimeapps.list"): ["[Default Applications]", f"text/plain={previous};", "image/png=keep.desktop;"]}
    harness.host.get_fact = lambda fact, path, **_kwargs: facts[(fact.__name__, path)]
    harness.load("workstation/desktop.py", data)
    if changed:
        _, _, kwargs = harness.calls[0]
        assert kwargs["src"].getvalue() == "[Default Applications]\ntext/plain=app.desktop;\nimage/png=keep.desktop;\n"
        assert kwargs["dest"] == "/home/tester/.config/mimeapps.list"
        assert kwargs["mode"] == "0640"
        assert kwargs["_sudo_user"] == "tester"
    else:
        assert not harness.calls


def test_deploy_rejects_nonregular_file(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.host.get_fact = lambda fact, path, **_kwargs: {("File", "/home/tester/.config/mimeapps.list"): False}[(fact.__name__, path)]
    with pytest.raises(ValueError, match="regular"):
        harness.load("workstation/desktop.py", {"username": "tester", "usergroup": "tester", "homedir": "/home/tester",
                     "desktop": {"enabled": True, "packages": [], "mime_defaults": {"text/plain": ["app.desktop"]}}})
    assert not harness.calls


def test_discovery_preserves_declared_preferences(tmp_path, monkeypatch):
    module = load_module("scripts/sync-desktop.py", "desktop_collector")
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    folder = tmp_path / ".config"
    folder.mkdir()
    (folder / "mimeapps.list").write_text("[Default Applications]\ntext/plain=old.desktop;\nimage/png=image.desktop;\n", encoding="utf-8")
    (folder / "user-dirs.dirs").write_text('XDG_MUSIC_DIR="$HOME/Music"\nXDG_DOWNLOAD_DIR="/external"\n', encoding="utf-8")
    source = "desktop = {'enabled': False, 'mime_defaults': {'text/plain': ['app.desktop']}}\n"
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    assert assignment(updated, "desktop")[0] == {
        "enabled": False, "mime_defaults": {"text/plain": ["app.desktop"], "image/png": ["image.desktop"]},
        "user_dirs": {"MUSIC": "Music"},
    }
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


def test_launcher_task_checks_as_owner(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    desired = {"example.desktop": {"Name": "Example", "Exec": "example %F"}}
    def read(command, **kwargs):
        assert " status /home/tester/.local/share/applications" in command
        assert kwargs["_sudo"] and kwargs["_sudo_user"] == "tester"
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout="needed")
    harness.host.run_shell_command = read
    harness.load("workstation/desktop.py", {"username": "tester", "homedir": "/home/tester",
                 "desktop": {"enabled": True, "packages": [], "launchers": desired}})
    kwargs = next(kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell"))
    assert kwargs["_if"]()
    assert kwargs["_sudo_user"] == "tester"
    assert not harness.fact_requests


def test_launcher_task_unchanged_is_noop(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.host.run_shell_command = lambda *_args, **_kwargs: (True, SimpleNamespace(stdout="current"))
    harness.load("workstation/desktop.py", {"username": "tester", "homedir": "/home/tester",
                 "desktop": {"enabled": True, "packages": [], "launchers": {"example.desktop": {"Name": "Example", "Exec": "example"}}}})
    assert not harness.calls and not harness.fact_requests


def test_launcher_discovery_is_additive(tmp_path, monkeypatch):
    module = load_module("scripts/sync-desktop.py", "desktop_launcher_collector")
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    answers = {
        tmp_path / ".local/share/applications/example.desktop": b"[Desktop Entry]\nName=Example\nExec=example %F\n",
        tmp_path / ".local/share/applications/existing.desktop": b"[Desktop Entry]\nName=Other\nExec=other\n",
    }
    monkeypatch.setattr(module, "read_launcher", lambda path: (None, answers[path]))
    source = "desktop = {'enabled': False, 'launchers': {'existing.desktop': {'Name': 'Existing', 'Exec': 'existing'}}}\n"
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(launcher=["example.desktop", "existing.desktop"], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    result = assignment(updated, "desktop")[0]
    assert not result["enabled"]
    assert result["launchers"]["existing.desktop"]["Name"] == "Existing"
    assert result["launchers"]["example.desktop"]["Exec"] == "example %F"
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()


@pytest.mark.parametrize("status", ["needed", "current"])
def test_autostart_task_checks_private_owner_and_scope(pyinfra_task_harness, status):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    def read(command, **kwargs):
        assert " status /home/tester/.config/autostart autostart" in command
        assert kwargs["_sudo"] and kwargs["_sudo_user"] == "tester"
        assert not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout=status)
    harness.host.run_shell_command = read
    harness.load("workstation/desktop.py", {"username": "tester", "homedir": "/home/tester",
                 "desktop": {"enabled": True, "packages": [], "autostart": {"vendor.desktop": {"Hidden": "true"}}}})
    assert bool(harness.calls) is (status == "needed")
    if status == "needed":
        _, _, kwargs = harness.calls[0]
        assert " apply /home/tester/.config/autostart autostart" in kwargs["commands"][0]
        assert kwargs["_if"]()
    assert not harness.fact_requests


def test_autostart_discovery_preserves_existing_and_never_activates(tmp_path, monkeypatch):
    module = load_module("scripts/sync-desktop.py", "desktop_autostart_collector")
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    answers = {
        tmp_path / ".config/autostart/mask.desktop": b"[Desktop Entry]\nHidden=true\n",
        tmp_path / ".config/autostart/existing.desktop": b"[Desktop Entry]\nName=Other\nExec=other\n",
    }
    monkeypatch.setattr(module, "read_launcher", lambda path: (None, answers[path]))
    source = "desktop = {'enabled': False, 'autostart': {'existing.desktop': {'Name': 'Existing', 'Exec': 'existing'}}}\n"
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(autostart=["mask.desktop", "existing.desktop"], verbose=False, diff=True)
    updated = module.collect(tmp_path, inventory, source, args)
    result = assignment(updated, "desktop")[0]
    assert not result["enabled"]
    assert result["autostart"]["existing.desktop"]["Exec"] == "existing"
    assert result["autostart"]["mask.desktop"] == {"Type": "Application", "Hidden": "true"}
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
