#!/usr/bin/env python3
"""Install the bank-snapshot extension only into verified upstream sources."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


HELPER_HEADER = '<?php\nnamespace App\\StepFunction;\n\n'
HELPER_MARKER = '__PYINFRA_BANK_HELPER__'


def git_blob_sha(source):
    """Use Git's blob identity to check the complete original file."""
    data = source.encode('utf-8')
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data, usedforsecurity=False).hexdigest()


def restore_source(source, spec, replacements, helper):
    """Reverse only exact patches and verify the resulting upstream blob."""
    original = source
    for old, new in reversed(replacements):
        new = new.replace(HELPER_MARKER, helper)
        if original.count(new) != 1:
            raise ValueError('Unrecognized source or previously installed experimental patch')
        original = original.replace(new, old, 1)
    if git_blob_sha(original) != spec['sha']:
        raise ValueError('Unrecognized source outside patched blocks')
    return original


def previous_helper(source, previous, helper):
    """Recover a previous helper only if its complete Git blob is known."""
    if 'helper_sha' not in previous:
        return helper
    start, end = previous['helper_start'], previous['helper_end']
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError('Unrecognized previous helper boundaries')
    first = source.index(start)
    last = source.index(end, first)
    old_helper = source[first:last]
    known = previous['helper_sha']
    if isinstance(known, str):
        known = [known]
    if git_blob_sha(HELPER_HEADER + old_helper + '\n') not in known:
        raise ValueError('Unrecognized previous helper contents')
    return old_helper


def patch_source(source, spec, helper):
    """Accept verified original, current or explicitly supported previous patches."""
    replacements = spec['replacements']
    original = source
    if git_blob_sha(source) != spec['sha']:
        try:
            restore_source(source, spec, replacements, helper)
        except ValueError:
            previous = spec.get('previous', [])
            if isinstance(previous, dict):
                previous = [previous]
            for candidate in previous:
                try:
                    original = restore_source(source, spec, candidate.get('replacements', replacements),
                                              previous_helper(source, candidate, helper))
                except ValueError:
                    continue
                break
            else:
                raise
        else:
            return source, 'unchanged'
    desired = original
    for old, new in replacements:
        if desired.count(old) != 1:
            raise ValueError('Non-unique original anchor')
        desired = desired.replace(old, new.replace(HELPER_MARKER, helper), 1)
    return desired, 'needed'


def main():
    """Preview without writes; validate all targets before applying changes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('container')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).parent
    specs = json.loads((root / 'fints-bank-patches.json').read_text(encoding='utf-8'))
    helper = (root / 'fints-bank-snapshot.php').read_text(encoding='utf-8')
    if not helper.startswith(HELPER_HEADER):
        raise ValueError('Invalid PHP helper header')
    helper = helper[len(HELPER_HEADER):].rstrip('\n')
    with tempfile.TemporaryDirectory() as directory:
        changes = []
        for index, (target, spec) in enumerate(specs.items()):
            path = Path(directory) / str(index)
            remote = f'{args.container}:{target}'
            subprocess.run(['docker', 'cp', remote, str(path)], check=True)
            try:
                desired, status = patch_source(path.read_bytes().decode('utf-8'), spec, helper)
            except ValueError as error:
                print(f'FinTS bank snapshot: {target}: {error}', file=sys.stderr)
                print('unsupported')
                if args.apply:
                    raise SystemExit(1) from error
                return
            if status == 'needed':
                changes.append((path, remote, desired))
        if not changes:
            print('unchanged')
            return
        if not args.apply:
            print('needed')
            return
        # Install the helper-containing file first; all source files were checked above.
        changes.sort(key=lambda change: not change[1].endswith('/RunImportBatched.php'))
        for path, remote, desired in changes:
            path.write_bytes(desired.encode('utf-8'))
            subprocess.run(['docker', 'cp', str(path), remote], check=True)
        print('patched')


if __name__ == '__main__':
    main()
