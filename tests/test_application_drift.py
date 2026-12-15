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
