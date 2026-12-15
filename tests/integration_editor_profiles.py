"""Exercise real VSCodium profile creation in a disposable unprivileged session."""

import os

from helpers import editor_profiles as editor


def test_create_profile_with_packaged_application(tmp_path, monkeypatch):
    assert os.getuid() != 0
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    root = home / ".config/VSCodium/User"
    wanted = {"create_profiles": True, "profiles": {"Integration": {"settings": {"editor.fontSize": 14}}}}
    assert editor.reconcile(root, wanted)
    assert not root.exists()
    assert editor.reconcile(root, wanted, apply=True)
    profile = editor.profile_directory(root, "Integration", {"settings"})
    assert editor.parse_jsonc((profile / "settings.json").read_text(encoding="utf-8"))["editor.fontSize"] == 14
    registry = root / "globalStorage/storage.json"
    before = registry.read_bytes(), (profile / "settings.json").read_bytes()
    assert not editor.reconcile(root, wanted, apply=True)
    assert (registry.read_bytes(), (profile / "settings.json").read_bytes()) == before
