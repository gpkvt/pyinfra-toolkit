"""Exercise read-only application and shell comparisons with isolated saved state."""

import json

import pytest

from helpers import application_drift, config_drift


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_default_editor_registry_and_repository_exclusions(tmp_path):
    home = tmp_path / "home"
    repository = tmp_path / "repository"
    write(repository, "vscode/local/package.json", json.dumps({
        "engines": {"vscode": "*"}, "publisher": "local", "name": "extension",
    }))
    inventory = write(tmp_path, "inventory.py", f"username = 'tester'\nhomedir = {str(home)!r}\n"
                      "vscodium = {'extensions': ['Example.Extension@1.2', 'local.extension']}\n")
    def status():
        rows = config_drift.audit([inventory], root=tmp_path, home=home, username="tester", repository=repository)
        assert "Example.Extension" not in json.dumps(rows)
        return {row["setting"]: row["status"] for row in rows}["vscodium"]
    assert status() == "unknown"
    index = write(home, ".vscode-oss/extensions/extensions.json", "[]")
    assert status() == "drift"
    index.write_text(json.dumps([{"identifier": {"id": "example.extension"}}]), encoding="utf-8")
    before = index.read_bytes(), index.stat().st_mtime_ns
    assert status() == "current"
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before


def test_shell_order_and_empty_selection(tmp_path):
    path = write(tmp_path, ".zshrc", "source ~/.dotfiles/zsh/aliases.zsh\nsource ~/.dotfiles/zsh/history.zsh\n")
    assert application_drift.shell_selection_current("zshrc_imports", ["aliases", "history"], tmp_path)
    assert not application_drift.shell_selection_current("zshrc_imports", ["history", "aliases"], tmp_path)
    assert not application_drift.shell_selection_current("zshrc_imports", [], tmp_path)
    assert path.read_text().startswith("source")
    write(tmp_path, ".dotfiles/zsh/zplug.zsh", "zplug 'example/plugin'\nzplug load\n")
    assert application_drift.shell_selection_current("zplug_plugins", ["'example/plugin'"], tmp_path)


@pytest.mark.parametrize("vendor,packages", [(None, ["fwupd"]), ("intel", ["fwupd", "intel-microcode"]),
                                              ("amd", ["fwupd", "amd64-microcode"])])
def test_hardware_package_state(vendor, packages):
    def installed(names):
        assert names == packages
        return True
    assert application_drift.hardware_current({"enabled": True, "cpu_vendor": vendor}, installed)
    assert application_drift.hardware_current({"enabled": False}, installed) is None


def test_proton_selected_packages_and_apps(tmp_path):
    config = {"mail": True, "bridge": False, "pass": False, "vpn": False, "drive_cli": False}
    replies = {("flatpak", "list", "--user", "--app", "--columns=application"): "me.proton.Mail\n",
               ("flatpak", "remote-list", "--user", "--columns=name"): "flathub\n"}
    def packages(names):
        assert names == ["flatpak"]
        return True
    assert application_drift.proton_current(config, tmp_path, packages, lambda *args: replies[args])
    replies[("flatpak", "list", "--user", "--app", "--columns=application")] = ""
    assert not application_drift.proton_current(config, tmp_path, packages, lambda *args: replies[args])


def test_static_resource_tree_is_additive(tmp_path):
    repository, home = tmp_path / "source", tmp_path / "home"
    write(repository, "files/theme/nested/item", "wanted")
    write(home, "themes/other", "unrelated")
    assert application_drift.static_tree_current(repository, home, "files/theme", "themes") is False
    path = write(home, "themes/nested/item", "wanted")
    assert application_drift.static_tree_current(repository, home, "files/theme", "themes") is True
    path.write_text("changed", encoding="utf-8")
    assert application_drift.static_tree_current(repository, home, "files/theme", "themes") is False


def test_standard_plugin_presence_and_custom_path(tmp_path, monkeypatch):
    monkeypatch.delenv("TMUX_PLUGIN_MANAGER_PATH", raising=False)
    monkeypatch.delenv("ZPLUG_HOME", raising=False)
    monkeypatch.delenv("ZPLUG_REPOS", raising=False)
    source = "set -g @plugin 'example/plugin'\n"
    assert application_drift.tmux_plugins_current(source, tmp_path) is None
    (tmp_path / ".tmux/plugins").mkdir(parents=True)
    assert application_drift.tmux_plugins_current(source, tmp_path) is False
    write(tmp_path, ".tmux/plugins/plugin/plugin.tmux", "never execute")
    assert application_drift.tmux_plugins_current(source, tmp_path) is True
    monkeypatch.setenv("TMUX_PLUGIN_MANAGER_PATH", "/other")
    assert application_drift.tmux_plugins_current(source, tmp_path) is None
    (tmp_path / ".zplug/repos").mkdir(parents=True)
    assert application_drift.zplug_presence(["'example/plugin'"], tmp_path) is False
    write(tmp_path, ".zplug/repos/example/plugin/init.zsh", "never execute")
    assert application_drift.zplug_presence(["'example/plugin'"], tmp_path) is True
    assert application_drift.zplug_presence(["'example/plugin', from:oh-my-zsh"], tmp_path) is None


def test_powerline_font_presence_from_saved_extraction(tmp_path):
    home = tmp_path / "home"
    assert application_drift.powerline_fonts_current(home, tmp_path) is None
    write(tmp_path, "tmp/powerline-fonts/fonts-master/family/test.ttf", "font")
    assert application_drift.powerline_fonts_current(home, tmp_path) is False
    write(home, ".local/share/fonts/test.ttf", "installed")
    assert application_drift.powerline_fonts_current(home, tmp_path) is None


def test_latest_proton_cli_checks_local_installation_not_upstream(tmp_path):
    desired = {"mail": False, "bridge": False, "vpn": False, "pass": False, "drive_cli": True}
    marker = write(tmp_path, "usr/local/share/pyinfra/proton-drive-version", "v1.2.3\n")
    executable = write(tmp_path, "usr/local/bin/proton-drive", "never execute")
    executable.chmod(0o755)

    def packages(names):
        assert names == ["curl", "libsecret-1-0"]
        return True

    def unexpected(*_args):
        pytest.fail("No live or upstream query required")

    assert application_drift.proton_current(desired, tmp_path, packages, unexpected) is True
    assert application_drift.proton_current({**desired, "drive_cli_version": "v2.0"}, tmp_path, packages, unexpected) is False
    marker.unlink()
    assert application_drift.proton_current(desired, tmp_path, packages, unexpected) is False


def test_limusic_local_artifacts(tmp_path):
    desired = {"enabled": True}
    image = write(tmp_path, ".local/opt/limusic/limusic.AppImage", "never execute")
    image.chmod(0o755)
    write(tmp_path, ".local/opt/limusic/.release", "v1.2.3\n")
    icon = write(tmp_path, ".local/share/icons/limusic.png", "")
    icon.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    launcher = write(tmp_path, ".local/share/applications/limusic.desktop",
                     f'[Desktop Entry]\nExec="{image}" %U\nTryExec={image}\nIcon={icon}\n')
    assert application_drift.limusic_current(desired, tmp_path) is True
    launcher.write_text("invalid", encoding="utf-8")
    assert application_drift.limusic_current(desired, tmp_path) is False
