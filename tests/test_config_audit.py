"""Exercise local audit discovery without inspecting the real workstation."""

import importlib.util
import json
from pathlib import Path

import pytest


def load_audit():
    spec = importlib.util.spec_from_file_location('config_audit', Path(__file__).resolve().parents[1] / 'scripts/audit-config.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_audit_never_executes_inventory_or_reads_profile_values(tmp_path, monkeypatch, capsys):
    module = load_audit()
    inventory = tmp_path / 'inventory.py'
    inventory.write_text("raise RuntimeError('must never execute')\nflatpak_packages = []\nsecret = 'synthetic-private-value'\n", encoding='utf-8')
    root = tmp_path / 'root'
    home = tmp_path / 'home'
    profile = home / '.config/mimeapps.list'
    profile.parent.mkdir(parents=True)
    profile.write_text('synthetic-private-value', encoding='utf-8')
    keys = module.inventory_keys([inventory])
    rows = {row['area']: row for row in module.audit(keys, root, home)}
    assert rows['Flatpak']['declared'] is True
    assert rows['Desktop defaults']['coverage'] == 'unmanaged'
    assert rows['Desktop defaults']['markers'] == 'present'
    assert rows['Mounts']['markers'] == 'absent'
    monkeypatch.setattr(module, 'audit', lambda *_args: list(rows.values()))
    before = inventory.read_bytes(), profile.read_bytes()
    assert module.main(['--inventory', str(inventory), '--json']) == 0
    output = capsys.readouterr().out
    assert 'synthetic-private-value' not in output
    assert json.loads(output) == list(rows.values())
    assert (inventory.read_bytes(), profile.read_bytes()) == before


def test_unreadable_marker_and_invalid_inventory(tmp_path, monkeypatch):
    module = load_audit()
    def denied(_path, **_kwargs):
        raise PermissionError('synthetic-private-value')
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'stat', denied)
        result = module.marker_state('/etc/fstab', tmp_path, tmp_path)
    assert result == 'unknown'


def test_inventory_symlink_refused(tmp_path):
    module = load_audit()
    source = tmp_path / 'source.py'
    source.write_text('apt_packages = []\n', encoding='utf-8')
    link = tmp_path / 'link.py'
    link.symlink_to(source)
    with pytest.raises(ValueError):
        module.inventory_keys([link])
