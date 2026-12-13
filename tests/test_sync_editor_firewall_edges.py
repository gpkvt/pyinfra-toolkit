"""Verify VSCodium and UFW synchronization rejects ambiguous or unsafe inputs."""

import os
import runpy
import subprocess
import sys

import pytest

from conftest import ROOT


def load_sync(name):
    """Load an actual sync utility without invoking its CLI."""
    return runpy.run_path(str(ROOT / f"scripts/sync-{name}.py"))


@pytest.mark.parametrize("source, message", [
    ("vscodium = alias = {}", "standalone literal"),
    ("vscodium = []", "literal dictionary"),
    ("vscodium = {'settings': []}", "settings must be a dictionary"),
    ("vscodium = {}; unrelated = True", "Unexpected statement"),
])
def test_vscodium_refuses_ambiguous_inventory(source, message):
    with pytest.raises(ValueError, match=message):
        load_sync("vscodium")["update_inventory"](source, ["vendor.tool"], {"editor.fontSize": 12})


def test_vscodium_new_inventory_preserves_unrelated_statements():
    sync = load_sync("vscodium")
    original = "other = unknown()\n"
    result = sync["update_inventory"](original, ["vendor.tool"], {"editor.fontSize": 12})
    assert result.startswith(original)
    assert sync["inventory_mapping"](result, "vscodium") == {
        "extensions": ["vendor.tool"], "settings": {"editor.fontSize": 12},
    }
    assert sync["portable_value"](["Monospace", {"fontSize": 14}])
    assert not sync["portable_value"](["Monospace", "https://private.example/path"])


def test_vscodium_invalid_extension_listing_refuses_import(monkeypatch):
    def run(command, **_kwargs):
        assert command == ["codium", "--list-extensions"]
        return subprocess.CompletedProcess(command, 0, stdout="Vendor.Tool\ninvalid extension\n")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="Unexpected VSCodium"):
        load_sync("vscodium")["installed_extensions"]()


def test_vscodium_reconcile_entrypoint_checks_then_writes_only_managed_keys(tmp_path, monkeypatch, capsys):
    path = tmp_path / "settings.json"
    original = b'{"editor.fontSize": 12, "unrelated": true}\n'
    path.write_bytes(original)
    path.chmod(0o640)
    script = ROOT / "scripts/sync-vscodium.py"
    args = [str(script), "--settings-file", str(path), "--desired", '{"editor.fontSize":14}', "--reconcile"]
    monkeypatch.setattr(sys, "argv", [*args, "check"])
    runpy.run_path(str(script), run_name="__main__")
    assert capsys.readouterr().out.strip() == "drift"
    assert path.read_bytes() == original
    monkeypatch.setattr(sys, "argv", [*args, "apply"])
    runpy.run_path(str(script), run_name="__main__")
    assert capsys.readouterr().out.strip() == "drift"
    assert load_sync("vscodium")["parse_settings"](path.read_text(encoding="utf-8")) == {
        "editor.fontSize": 14, "unrelated": True,
    }
    assert path.stat().st_mode & 0o777 == 0o640
    before = path.stat().st_mtime_ns
    runpy.run_path(str(script), run_name="__main__")
    assert capsys.readouterr().out.strip() == "unchanged"
    assert path.stat().st_mtime_ns == before


def test_vscodium_root_cli_refuses_discovery_or_writes(tmp_path, monkeypatch):
    path = tmp_path / "inventory.py"
    path.write_text("vscodium = {}\n", encoding="utf-8")
    monkeypatch.setattr(os, "getuid", lambda: 0)
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected discovery"))
    with pytest.raises(SystemExit) as exc:
        load_sync("vscodium")["main"](["--inventory", str(path), "--write"])
    assert exc.value.code == 1
    assert path.read_text(encoding="utf-8") == "vscodium = {}\n"


@pytest.mark.parametrize("source", [
    "ufw = {}\nufw = {}",
    "ufw = []",
    "ufw = {}\nufw['ssh'] = 'Allow'",
])
def test_ufw_literal_config_refuses_ambiguous_or_modified_mapping(source):
    with pytest.raises(ValueError):
        load_sync("ufw")["literal_config"](source, "ufw")


def test_ufw_ignores_invalid_and_empty_rule_commands():
    sync = load_sync("ufw")
    rules = "ufw allow '\nufw allow comment label\nufw allow in on eth0 445/tcp\nufw allow to any app LocalSend"
    selected, counts = sync["select_rules"](rules, set(), {"localsend"})
    assert not selected
    assert counts == {"managed": 2, "unsupported": 2, "duplicate": 0}
    assert sync["rule_identity"]("Allow", "to any app LocalSend") == ("allow", ("localsend",))
    with pytest.raises(ValueError, match="Empty UFW rule"):
        sync["obsolete_rules"]("ufw = {'ssh': 'Allow'}",
                               "Added user rules (see 'ufw status' for running firewall):\nufw allow comment label")


def test_ufw_managed_discovery_respects_flags_and_rejects_unknown_rules(tmp_path):
    sync = load_sync("ufw")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    profiles = tmp_path / "files/ufw"
    profiles.mkdir(parents=True)
    (profiles / "ignored").mkdir()
    (profiles / "test").write_text("[Example]\nports=22/tcp\n", encoding="utf-8")
    source = "ufw = {'enabled': True, 'ssh': 'Allow'}"
    inventory.write_text(source, encoding="utf-8")
    reserved = set()
    assert sync["managed_rules"](tmp_path, inventory, source, reserved=reserved) == {("allow", ("22/tcp",))}
    assert reserved == {"enabled", "ssh"}
    assert sync["profile_names"](tmp_path) == {"example"}
    live = "Added user rules (see 'ufw status' for running firewall):\nNone"
    assert sync["obsolete_rules"](source, live) == {"ssh"}
    with pytest.raises(ValueError, match="Unsupported configured"):
        sync["managed_rules"](tmp_path, inventory, "ufw = {'unknown': 'Allow'}")


def test_ufw_generated_name_collision_never_overwrites_existing_rule():
    sync = load_sync("ufw")
    rule = {"action": "Allow", "rule": "12345/tcp"}
    initial = sync["update_inventory"]("ufw = {}", [rule])
    occupied, _ = sync["literal_config"](initial, "ufw")
    assert len(occupied) == 1
    with pytest.raises(ValueError, match="conflicts"):
        sync["update_inventory"](initial, [rule])


@pytest.mark.parametrize("remove", [False, True])
def test_ufw_cli_ambiguous_discovery_preserves_inventory(tmp_path, monkeypatch, capsys, remove):
    (tmp_path / "deploy.py").touch()
    (tmp_path / "files/ufw").mkdir(parents=True)
    (tmp_path / "group_data").mkdir()
    path = tmp_path / "group_data/@local.py"
    original = "ufw = {'ssh': 'Allow'}\n"
    path.write_text(original, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def run(command, **_kwargs):
        assert command == ["sudo", "--", "env", "LC_ALL=C", "ufw", "show", "added"]
        return subprocess.CompletedProcess(command, 0, stdout="unexpected discovery\n")

    monkeypatch.setattr(subprocess, "run", run)
    script = ROOT / "scripts/sync-ufw.py"
    monkeypatch.setattr(sys, "argv", [str(script), "--write", *(["--remove"] if remove else [])])
    if remove:
        with pytest.raises(SystemExit) as exc:
            runpy.run_path(str(script), run_name="__main__")
        assert exc.value.code == 1
        assert "UFW sync failed" in capsys.readouterr().err
    else:
        runpy.run_path(str(script), run_name="__main__")
        assert "no removals proposed" in capsys.readouterr().out
    assert path.read_text(encoding="utf-8") == original


def test_ufw_removal_verifier_rejects_unexpected_result(monkeypatch, tmp_path):
    """Fault injection: never return an edit that fails independent semantic verification."""
    sync = load_sync("ufw")
    original = "ufw = {'old': {'action': 'Allow', 'rule': '8080/tcp'}, 'ssh': 'Allow'}\n"
    path = tmp_path / "inventory.py"
    path.write_text(original, encoding="utf-8")
    parse = sync["literal_config"]
    checked = []

    def verify(source, name):
        mapping, node = parse(source, name)
        checked.append(mapping.copy())
        # Simulate the verification step observing an unexpected semantic result.
        if source != original:
            mapping = {}
        return mapping, node

    monkeypatch.setitem(sync["remove_inventory_rules"].__globals__, "literal_config", verify)
    with pytest.raises(ValueError, match="Unable to safely remove"):
        sync["remove_inventory_rules"](original, {"old"})
    assert checked[-1] == {"ssh": "Allow"}
    assert path.read_text(encoding="utf-8") == original
