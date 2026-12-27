"""Regression tests for VSCodium synchronization and settings reconciliation."""

from dataclasses import dataclass
import ast
import runpy
import subprocess
from pathlib import Path

import pytest

from conftest import ROOT


def load_sync():
    """Load the standalone utility without invoking its CLI."""
    return runpy.run_path(str(ROOT / "scripts/sync-vscodium.py"))


def test_vscodium_jsonc_filter_and_reconcile(tmp_path):
    sync = load_sync()
    path = tmp_path / "User" / "settings.json"
    path.parent.mkdir()
    original = b'''{
        // A comment
        "editor.fontSize": 12,
        "editor.fontFamily": "Mono",
        "editor.example": "https://private.invalid",
        "custom.apiKey": "private",
        "[python]": {"editor.tabSize": 4,},
    }'''
    path.write_bytes(original)
    path.chmod(0o640)
    settings = sync["parse_settings"](original.decode())
    assert sync["portable_settings"](settings) == {
        "editor.fontSize": 12, "editor.fontFamily": "Mono",
        "[python]": {"editor.tabSize": 4},
    }
    assert sync["portable_value"]({"token": "private"}) is False
    assert sync["reconcile"](path, {"editor.fontSize": 12}) is False
    assert sync["reconcile"](path, {"editor.fontSize": 14}) is True
    assert path.read_bytes() == original
    assert sync["reconcile"](path, {"editor.fontSize": 14}, apply=True) is True
    assert sync["parse_settings"](path.read_text()) == {**settings, "editor.fontSize": 14}
    assert path.stat().st_mode & 0o777 == 0o640
    before = path.stat().st_mtime_ns
    assert sync["reconcile"](path, {"editor.fontSize": 14}, apply=True) is False
    assert path.stat().st_mtime_ns == before


@pytest.mark.parametrize("source", ['{"a":1,"a":2}', '[]', '{"a":NaN}', '{broken'])
def test_vscodium_refuses_invalid_settings(source):
    with pytest.raises(ValueError):
        load_sync()["parse_settings"](source)


def _codium_extensions(command, **_kwargs):
    """Return a deterministic extension inventory for sync collector tests."""
    assert command == ["codium", "--list-extensions"]
    return subprocess.CompletedProcess(command, 0, stdout="Vendor.Tool\nvendor.tool\ngpkvt.pyinfra-gpg-vault\n")


@dataclass
class VSCodiumTestContext:
    sync: dict
    args: list
    inventory: Path
    original: str
    secret: str
    capsys: object


def _assert_vscodium_preview(context):
    """Verify default preview output, filtering and unchanged inventory."""
    context.sync["main"](context.args)
    captured = context.capsys.readouterr()
    assert "Preview only" in captured.out
    assert "+ extensions: 'vendor.tool'" in captured.out
    assert "+ settings.editor.fontSize: 14" in captured.out
    assert "Local extension: gpkvt.pyinfra-gpg-vault" in captured.out
    assert "Add: gpkvt.pyinfra-gpg-vault" not in captured.out
    assert "Settings excluded by portability filter: 1" in captured.out
    assert str(context.inventory) in captured.out and captured.err == ""
    assert context.secret not in captured.out and context.secret not in captured.err
    assert "vscodium.settings.custom.token" in captured.out
    assert context.inventory.read_text() == context.original


def _assert_vscodium_discovery_modes(sync, args, secret, capsys):
    """Verify concise, no-diff and explicit secret-display modes."""
    sync["main"]([*args, "--no-verbose"])
    detailed = capsys.readouterr().out
    assert "+ extensions: 'vendor.tool'" in detailed
    assert "+ settings.editor.fontSize: 14" in detailed
    assert secret not in detailed and "Repository-owned extensions excluded:" not in detailed
    sync["main"]([*args, "--no-diff", "--no-verbose"])
    concise = capsys.readouterr().out
    assert "vscodium: 2 added" in concise
    assert "vendor.tool" not in concise and "Local extension: gpkvt.pyinfra-gpg-vault" not in concise
    assert secret not in concise
    sync["main"]([*args, "--show-secrets"])
    assert secret in capsys.readouterr().out


def _assert_vscodium_write_modes(context):
    """Verify write-once/no-op behavior and stale-source refusal."""
    updated = context.sync["update_inventory"](context.original, ["vendor.tool"], {"editor.fontSize": 14})
    if context.inventory.stat().st_uid:
        context.sync["main"]([*context.args, "--write"])
        assert context.inventory.read_text() == updated
        before = context.inventory.stat().st_mtime_ns
        context.sync["main"]([*context.args, "--write"])
        assert context.inventory.stat().st_mtime_ns == before
    else:
        context.sync["atomic_write"](context.inventory, context.original.encode(), updated.encode())
    assert context.secret not in context.inventory.read_text() and context.secret not in context.capsys.readouterr().out
    assert updated.startswith("other = undefined()\n")
    mapping = ast.literal_eval(ast.parse(updated).body[1].value)
    assert mapping == {"custom": True, "extensions": ["vendor.tool"],
                       "settings": {"editor.fontSize": 14}}
    assert context.sync["update_inventory"](updated, ["vendor.tool"], {"editor.fontSize": 14}) == updated
    assert context.sync["installed_extensions"]() == ["gpkvt.pyinfra-gpg-vault", "vendor.tool"]
    with pytest.raises(ValueError):
        context.sync["atomic_write"](context.inventory, b"stale", b"new")
    with pytest.raises(ValueError):
        sync["update_inventory"]("vscodium = {}\nvscodium = {}\n".replace("\\n", "\n"), [], {})


def test_vscodium_inventory_preview_write_and_noop(tmp_path, monkeypatch, capsys):
    sync = load_sync()
    (tmp_path / "group_data").mkdir()
    (tmp_path / "deploy.py").touch()
    monkeypatch.chdir(tmp_path)
    assert sync["repository_root"]() == tmp_path
    inventory = tmp_path / "group_data/@local.py"
    original = 'other = undefined()\\nvscodium = {"custom": True}\\n'.replace("\\n", "\n")
    inventory.write_text(original)
    settings = tmp_path / "settings.json"
    secret = "TEST_CREDENTIAL_MUST_NOT_LEAK_83a6"
    settings.write_text('{"editor.fontSize": 14, "custom.token": "' + secret + '"}')
    monkeypatch.setattr(sync["main"].__globals__["os"], "getuid", lambda: inventory.stat().st_uid or 1000)
    monkeypatch.setattr(sync["main"].__globals__["subprocess"], "run", _codium_extensions)
    args = ["--settings-file", str(settings)]
    context = VSCodiumTestContext(sync, args, inventory, original, secret, capsys)
    _assert_vscodium_preview(context)
    _assert_vscodium_discovery_modes(sync, args, secret, capsys)
    assert inventory.read_text() == original
    monkeypatch.setattr(sync["main"].__globals__["os"], "getuid", lambda: inventory.stat().st_uid)
    _assert_vscodium_write_modes(context)


def test_vscodium_reconcile_missing_and_symlink(tmp_path):
    sync = load_sync()
    path = tmp_path / "User/settings.json"
    assert sync["reconcile"](path, {"editor.fontSize": 14})
    assert not path.parent.exists()
    assert sync["reconcile"](path, {"editor.fontSize": 14}, apply=True)
    assert path.stat().st_mode & 0o777 == 0o600
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        sync["reconcile"](link, {})


def test_vscodium_saved_settings_retries_concurrent_save(tmp_path, monkeypatch):
    """Read a complete new snapshot when a save replaces the original."""
    sync = load_sync()
    path = tmp_path / "settings.json"
    path.write_text('{"editor.fontSize": 12}')
    read_bytes = Path.read_bytes
    reads = []

    def concurrent_read(target):
        data = read_bytes(target)
        if target == path:
            reads.append(data)
            if len(reads) == 1:
                replacement = tmp_path / "replacement.json"
                replacement.write_text('{"editor.fontSize": 14}')
                replacement.replace(path)
        return data

    monkeypatch.setattr(Path, "read_bytes", concurrent_read)
    assert sync["read_saved_settings"](path) == {"editor.fontSize": 14}
    assert len(reads) == 2


def test_vscodium_unreadable_snapshot_preserves_inventory(tmp_path, monkeypatch, capsys):
    """A persistently incomplete settings file must never update inventory."""
    sync = load_sync()
    path = tmp_path / "settings.json"
    path.write_text('{"editor.fontSize":')
    inventory = tmp_path / "@local.py"
    original = "vscodium = {}\n"
    inventory.write_text(original)
    monkeypatch.setattr(sync["main"].__globals__["os"], "getuid", lambda: 1000)
    with pytest.raises(SystemExit) as exc:
        sync["main"](["--inventory", str(inventory), "--settings-file", str(path), "--write"])
    assert exc.value.code == 1
    assert inventory.read_text() == original
    assert "VSCodium sync failed" in capsys.readouterr().err


def test_repository_extension_discovery_and_filtering(tmp_path):
    """Discover future repository-owned extensions without hardcoded IDs."""
    sync = load_sync()
    manifest = tmp_path / "vscode/new-extension/package.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"publisher":"Example","name":"Local","engines":{"vscode":"*"}}')
    ids = sync["repository_extension_ids"](tmp_path)
    assert ids == {"example.local"}
    assert "gpkvt.pyinfra-gpg-vault" in sync["repository_extension_ids"](ROOT)
    original = 'vscodium = {"extensions": ["Example.Local@1.0", "vendor.tool"]}\n'
    result = sync["update_inventory"](original, ["vendor.tool"], {})
    assert "Example.Local" not in result
    assert sync["update_inventory"](result, ["vendor.tool"], {}) == result
