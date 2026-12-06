"""Exercise the isolated bank ledger and the guarded container source patch."""

import json
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'files/docker/firefly-iii'
PATCH = runpy.run_path(str(ASSETS / 'patch-fints-bank.py'))


@pytest.mark.parametrize('state, apply, expected', [
    ('original', False, 'needed'), ('original', True, 'patched'),
    ('patched', True, 'unchanged'), ('modified', True, 'unsupported'),
])
def test_snapshot_patch_validates_all_sources_before_writes(monkeypatch, tmp_path, capsys, state, apply, expected):
    originals = {'/app/first.php': '<?php\nfunction original() {}\n',
                 '/app/RunImportBatched.php': '<?php\nfunction RunImport() {}\n'}
    desired = {'/app/first.php': '<?php\nfunction changed() {}\n',
               '/app/RunImportBatched.php': '<?php\nfunction helper() {}\nfunction RunImport() {}\n'}
    specs = {target: {'sha': PATCH['git_blob_sha'](source), 'replacements': [[source, desired[target]]]}
             for target, source in originals.items()}
    specs['/app/RunImportBatched.php']['replacements'][0][1] = desired['/app/RunImportBatched.php'].replace(
        'function helper() {}', PATCH['HELPER_MARKER'])
    (tmp_path / 'fints-bank-patches.json').write_text(json.dumps(specs), encoding='utf-8')
    (tmp_path / 'fints-bank-snapshot.php').write_text(PATCH['HELPER_HEADER'] + 'function helper() {}\n', encoding='utf-8')
    actual = dict(desired if state == 'patched' else originals)
    if state == 'modified':
        actual['/app/RunImportBatched.php'] += '// unexpected edit\n'
    initial = dict(actual)
    writes = []

    def docker_copy(command, **_kwargs):
        assert command[:2] == ['docker', 'cp']
        src, dest = command[2:]
        if src.startswith('fints:'):
            Path(dest).write_text(actual[src[6:]], encoding='utf-8')
        else:
            assert dest.startswith('fints:')
            actual[dest[6:]] = Path(src).read_text(encoding='utf-8')
            writes.append(dest[6:])

    monkeypatch.setattr(subprocess, 'run', docker_copy)
    monkeypatch.setitem(PATCH['main'].__globals__, '__file__', str(tmp_path / 'patch-fints-bank.py'))
    monkeypatch.setattr(sys, 'argv', ['patch-fints-bank.py', 'fints'] + (['--apply'] if apply else []))
    if state == 'modified':
        with pytest.raises(SystemExit, match='1'):
            PATCH['main']()
    else:
        PATCH['main']()
    assert capsys.readouterr().out.strip() == expected
    assert actual == (desired if expected == 'patched' else initial)
    assert set(writes) == (set(desired) if expected == 'patched' else set())


def test_snapshot_balance_and_provisional_lifecycle():
    """Execute the actual PHP implementation using a strict isolated ledger."""
    php = shutil.which('php')
    if php is None:
        pytest.skip('PHP CLI required for FinTS balance regression')
    helper = ASSETS / 'fints-bank-snapshot.php'
    fixture = Path(__file__).with_name('fixtures') / 'fints-bank-snapshot-test.php'
    subprocess.run([php, '-l', str(helper)], check=True, capture_output=True, text=True)
    subprocess.run([php, str(fixture), str(helper)], check=True, capture_output=True, text=True)
