#!/usr/bin/env python3
"""Report local configuration drift in Nagios plugin format."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


STATUSES = ('current', 'drift', 'unknown', 'not-declared', 'not-managed')
ROOT = Path(__file__).resolve().parents[1]
REASONS = {
    'unresolved-declaration', 'unresolved-selector', 'account-mismatch-or-unresolved',
    'permission-denied', 'query-timeout', 'file-or-command-unavailable', 'query-failed',
    'read-failed', 'invalid-or-unsupported-data', 'incomplete-evidence', 'privileged-pass-failed',
}


# Keep this allowlist independent of helper imports so the monitor needs only
# the standard library. The elevated child enforces the same restriction.
PRIVILEGED_FIELDS = frozenset({'sudoers_rules', 'usbguard', 'apparmor_profiles', 'ufw',
                              'wireguard_config', 'samba', 'mpd', 'mullvad_browser_prefs',
                              'docker_power_save', 'docker_power_monitor'})


class PluginParser(argparse.ArgumentParser):
    """Use the monitoring protocol even for invalid command-line arguments."""

    def error(self, message):
        print('UNKNOWN - invalid arguments; use --help')
        self.exit(3)


def summarize(rows, verbose=False):
    """Validate the audit protocol and summarize only fixed setting identifiers."""
    groups = {status: [] for status in STATUSES}
    seen = set()
    if not isinstance(rows, list) or not rows:
        raise ValueError('Empty or invalid audit report')
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Invalid audit row')
        expected = {'setting', 'status'}
        if verbose and row.get('status') == 'unknown':
            expected.add('reason')
            if not isinstance(row.get('reason'), str) or row['reason'] not in REASONS:
                raise ValueError('Invalid audit reason')
        if set(row) != expected:
            raise ValueError('Invalid audit row')
        setting, status = row['setting'], row['status']
        if (not isinstance(setting, str) or not re.fullmatch(r'[a-z][a-z0-9_]*', setting)
                or setting in seen or not isinstance(status, str) or status not in groups):
            raise ValueError('Invalid audit setting or status')
        seen.add(setting)
        groups[status].append(setting)
    if groups['drift']:
        code, label = 2, 'CRITICAL'
    elif groups['current'] and groups['unknown']:
        code, label = 1, 'WARNING'
    elif groups['unknown'] or not groups['current']:
        code, label = 3, 'UNKNOWN'
    else:
        code, label = 0, 'OK'
    counts = {status.replace('-', '_'): len(settings) for status, settings in groups.items()}
    summary = ', '.join(f'{counts[status]} {status}' for status in ('current', 'drift', 'unknown'))
    if not any(counts[status] for status in ('current', 'drift', 'unknown')):
        summary += '; no managed settings verified'
    for status in ('drift', 'unknown'):
        if groups[status]:
            summary += f'; {status}: {", ".join(groups[status][:10])}'
            if len(groups[status]) > 10:
                summary += f' (+{len(groups[status]) - 10} more)'
    metrics = ' '.join(f'{name}={count};;;;' for name, count in counts.items())
    output = f'{label} - {summary} | {metrics}'
    if verbose:
        details = [
            f"{row['setting']}: {row['status']}" + (f" ({row['reason']})" if 'reason' in row else '')
            for row in rows if row['status'] in {'drift', 'unknown'}
        ]
        if details:
            output += '\n' + '\n'.join(details)
    return code, output


def privileged_report(rows, command, timeout):
    """Retry only permission failures, preserving other unprivileged results."""
    selected = {row['setting'] for row in rows
                if row['status'] == 'unknown' and row.get('reason') == 'permission-denied'
                and row['setting'] in PRIVILEGED_FIELDS}
    if not selected:
        return rows
    elevated = ['/usr/bin/sudo', '-n', '--', '/usr/bin/python3', '-E', '-s', '-B', *command[1:]]
    for field in sorted(selected):
        elevated.extend(('--privileged-field', field))
    try:
        result = subprocess.run(elevated, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                                check=True, encoding='utf-8', timeout=timeout)
        replacements = json.loads(result.stdout)
        summarize(replacements, verbose=True)
        if {row['setting'] for row in replacements} != selected:
            raise ValueError('Unexpected privileged report')
        # An independently changed declaration is not verification of the
        # original permission failure. Keep the original result in that case.
        verified = {row['setting']: row for row in replacements
                    if row['status'] in {'current', 'drift', 'unknown'}}
        return [verified.get(row['setting'], row) for row in rows]
    except (OSError, ValueError, subprocess.SubprocessError):
        return [{**row, 'reason': 'privileged-pass-failed'} if row['setting'] in selected else row
                for row in rows]


def main(argv=None):
    """Run the existing read-only audit with a bounded overall timeout."""
    parser = PluginParser(description=__doc__)
    parser.add_argument('--inventory', action='append', type=Path, help='Applicable inventory file; repeat as needed')
    parser.add_argument('--deep', action='store_true', help='Enable extended local drift checks')
    parser.add_argument('--privileged', action='store_true',
                        help='Explicitly retry restricted system checks with cached sudo authorization; trusted checkout only')
    parser.add_argument('--timeout', type=int, default=60, help='Overall audit timeout in seconds (1–86400; default: 60)')
    parser.add_argument('--verbose', action='store_true', help='Append all problem settings and sanitized reason codes')
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 86400:
        parser.error('Timeout must be 1–86400 seconds')
    if args.privileged and os.geteuid() == 0:
        parser.error('Run as your normal account with cached sudo authorization')
    command = [sys.executable, str(ROOT / 'scripts/audit-config.py'), '--drift', '--json']
    for path in args.inventory or []:
        command.extend(('--inventory', str(path.absolute())))
    if args.deep:
        command.append('--deep')
    if args.verbose or args.privileged:
        command.append('--explain')
    try:
        result = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                                check=True, encoding='utf-8', timeout=args.timeout)
        rows = json.loads(result.stdout)
        if args.privileged:
            summarize(rows, verbose=True)
            rows = privileged_report(rows, command, args.timeout)
            if not args.verbose:
                rows = [{key: value for key, value in row.items() if key != 'reason'} for row in rows]
        code, output = summarize(rows, verbose=args.verbose)
    except subprocess.TimeoutExpired:
        code, output = 3, 'UNKNOWN - configuration audit timed out'
    except (OSError, ValueError, subprocess.CalledProcessError):
        code, output = 3, 'UNKNOWN - configuration audit failed or returned invalid data'
    print(output)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
