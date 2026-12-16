#!/usr/bin/env python3
"""Report local configuration drift in Nagios plugin format."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from audit_protocol import STATUSES, validate_rows


ROOT = Path(__file__).resolve().parents[1]


class PluginParser(argparse.ArgumentParser):
    """Use the monitoring protocol even for invalid command-line arguments."""

    def error(self, message):
        print('UNKNOWN - invalid arguments; use --help')
        self.exit(3)


def summarize(rows, verbose=False):
    """Validate the audit protocol and summarize only fixed setting identifiers."""
    groups = {status: [] for status in STATUSES}
    for row in validate_rows(rows, verbose):
        setting, status = row["setting"], row["status"]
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


def main(argv=None):
    """Run the existing read-only audit with a bounded overall timeout."""
    parser = PluginParser(description=__doc__)
    parser.add_argument('--inventory', action='append', type=Path, help='Applicable inventory file; repeat as needed')
    parser.add_argument('--deep', action='store_true', help='Enable extended local drift checks')
    parser.add_argument('--privileged', action='store_true',
                        help='Explicitly retry restricted system checks with cached sudo authorization; trusted checkout only')
    parser.add_argument('--vault', type=Path, help='Use the account's existing noninteractive GPG configuration; never prompt')
    parser.add_argument('--system-account', help='Root-managed split audit for the configured non-root account')
    parser.add_argument('--encrypted-credentials', type=Path, help='Root-owned machine-encrypted systemd audit credential')
    parser.add_argument('--timeout', type=int, default=60, help='Overall audit timeout in seconds (1–86400; default: 60)')
    parser.add_argument('--verbose', action='store_true', help='Append all problem settings and sanitized reason codes')
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 86400:
        parser.error('Timeout must be 1–86400 seconds')
    if args.system_account and (args.privileged or args.vault):
        parser.error('System audit does not use sudo or GPG')
    if args.encrypted_credentials and not args.system_account:
        parser.error('Encrypted audit credentials require --system-account')
    command = [sys.executable]
    if args.system_account:
        command.extend(('-E', '-s', '-B'))
    command.extend((str(ROOT / 'scripts/audit-config.py'), '--drift', '--json'))
    for path in args.inventory or []:
        command.extend(('--inventory', str(path.absolute())))
    if args.deep:
        command.append('--deep')
    if args.privileged:
        command.extend(('--privileged', '--privileged-timeout', str(args.timeout)))
    if args.vault:
        command.extend(('--vault', str(args.vault.absolute())))
    if args.system_account:
        command.extend(('--system-account', args.system_account, '--privileged-timeout', str(args.timeout)))
    if args.encrypted_credentials:
        command.extend(('--encrypted-credentials', str(args.encrypted_credentials.absolute())))
    if args.verbose:
        command.append('--explain')
    try:
        result = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                                check=True, encoding='utf-8', timeout=args.timeout)
        code, output = summarize(json.loads(result.stdout), verbose=args.verbose)
        if (args.vault or args.encrypted_credentials) and "Audit warning: vault-unavailable" in (result.stderr or "").splitlines():
            summary, separator, metrics = output.partition(" | ")
            if code == 0:
                code = 1
                summary = "WARNING" + summary[len("OK"):]
            output = summary + "; vault unavailable (credential checks not verified)" + separator + metrics
    except subprocess.TimeoutExpired:
        code, output = 3, 'UNKNOWN - configuration audit timed out'
    except (OSError, ValueError, subprocess.CalledProcessError):
        code, output = 3, 'UNKNOWN - configuration audit failed or returned invalid data'
    print(output)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
