#!/usr/bin/env python3
"""Inventory coverage audit: inspect local configuration metadata, never values."""

import argparse
import ast
import json
import os
import pwd
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
from fnmatch import fnmatchcase
from pathlib import Path

from sync_common import repository_root
from audit_system import decrypt_credentials, read_user_credentials, system_audit, trusted_path
from audit_protocol import validate_rows
from helpers import backup_verify
from helpers.config_drift import PRIVILEGED_FIELDS, UNKNOWN, audit as audit_drift, context_rows, declarations, query
from helpers.storage_drift import recorded_health
from helpers.vault_config import select_host_secrets

# A marker is a hint, not proof of customization or a desired state.
AREAS = (
    ('APT', 'managed', ('apt_packages', 'apt_sources'), ('/etc/apt/sources.list.d/*',)),
    ('Flatpak', 'partial', ('flatpak_packages', 'flatpak_remotes', 'flatpak_overrides'), ('~/.local/share/flatpak/overrides/*', '/var/lib/flatpak/overrides/*')),
    ('NetworkManager', 'partial', ('network_profiles',), ('/etc/NetworkManager/system-connections/*',)),
    ('systemd units', 'partial', ('cron_jobs', 'systemd_units'), ('/etc/systemd/system/*.service', '/etc/systemd/system/*.timer', '/etc/systemd/system/*.d/*', '~/.config/systemd/user/*')),
    ('Mounts', 'partial', ('mounts',), ('/etc/fstab',)),
    ('Encrypted volumes', 'partial', ('crypttab',), ('/etc/crypttab',)),
    ('Desktop defaults', 'partial', ('desktop',), ('~/.config/mimeapps.list', '~/.local/share/applications/*.desktop', '~/.config/user-dirs.dirs', '~/.config/autostart/*.desktop', '/etc/xdg/autostart/*.desktop')),
    ('Audio', 'partial', ('mpd', 'portable_preferences.pipewire', 'portable_preferences.wireplumber'), ('~/.config/pipewire/*', '~/.config/wireplumber/*', '/etc/pipewire/*', '/etc/wireplumber/*')),
    ('User groups', 'partial', ('supplementary_groups',), ('/etc/group',)),
    ('Syncthing', 'partial', ('syncthing',), ('~/.local/state/syncthing/config.xml', '~/.config/syncthing/config.xml')),
    ('COSMIC', 'partial', ('cosmic',), ('~/.config/cosmic/*', '~/.local/state/cosmic-comp/outputs.ron')),
    ('Printing', 'partial', ('peripherals.printing', 'peripherals.cups'), ('/etc/cups/printers.conf', '~/.cups/lpoptions')),
    ('Scanning', 'partial', ('peripherals.scanning',), ('/etc/sane.d/*', '~/.config/simple-scan/*')),
    ('Bluetooth', 'partial', ('portable_preferences.bluetooth', 'portable_preferences.bluetooth_devices'), ('/etc/bluetooth/main.conf',)),
    ('Login manager', 'partial', ('portable_preferences.gdm', 'portable_preferences.sddm', 'portable_preferences.greetd'), ('/etc/gdm3/*', '/etc/sddm.conf', '/etc/sddm.conf.d/*', '/etc/lightdm/*', '/etc/greetd/*')),
    ('SSH server', 'partial', ('ssh_authorized_keys', 'portable_preferences.sshd'), ('/etc/ssh/sshd_config.d/*',)),
    ('GnuPG', 'partial', ('portable_preferences.gpg', 'portable_preferences.gpg_agent'), ('~/.gnupg/gpg.conf', '~/.gnupg/gpg-agent.conf')),
    ('Time synchronization', 'partial', ('systemd_settings.timesyncd',), ('/etc/systemd/timesyncd.conf.d/*', '/etc/chrony/conf.d/*')),
    ('Journal', 'partial', ('systemd_settings.journald',), ('/etc/systemd/journald.conf.d/*',)),
    ('Bootloader', 'partial', ('portable_preferences.grub', 'systemd_boot'), ('/etc/default/grub', '/etc/default/grub.d/*.cfg', '/etc/kernel/cmdline', '/boot/loader/loader.conf', '/boot/efi/loader/loader.conf', '/efi/loader/loader.conf')),
    ('Backup', 'partial', ('backup',), ('~/.config/borgmatic/*', '~/.config/pyinfra-restic/run', '/etc/systemd/system/pyinfra-restic-*.timer')),
    ('Storage monitoring', 'partial', ('storage',), ('/etc/smartd.conf', '/etc/systemd/system/pyinfra-storage-health-*.timer')),
    ('Security updates and PAM', 'partial', ('apparmor_profiles', 'sudoers_rules', 'ufw', 'usbguard', 'maintenance.unattended_upgrades', 'portable_preferences.pam_limits', 'systemd_settings.coredump'), ('/etc/apt/apt.conf.d/*', '/etc/security/limits.d/*', '/etc/pam.d/*', '/etc/systemd/coredump.conf.d/*')),
    ('Power', 'partial', ('power', 'systemd_settings.sleep', 'systemd_settings.logind'), ('/etc/tlp.d/*', '/etc/systemd/sleep.conf.d/*', '/etc/systemd/logind.conf.d/*', '/etc/systemd/logind.conf')),
    ('VSCodium', 'partial', ('vscodium',), ('~/.config/VSCodium/User/keybindings.json', '~/.config/VSCodium/User/snippets/*', '~/.config/VSCodium/User/profiles/*')),
    ('Mullvad Browser', 'partial', ('mullvad_browser_prefs', 'mullvad_extensions', 'mullvad_resources'), ('~/.mullvad/mullvadbrowser/profiles.ini',)),
    ('Shell', 'partial', ('zsh', 'zshrc_imports', 'shell_preferences', 'tmux', 'tmux_settings'), ('~/.zshrc', '~/.bashrc', '~/.profile', '~/.tmux.conf', '~/.config/tmux/*.conf')),
    ('Fonts', 'partial', ('powerline_fonts', 'portable_preferences.fontconfig'), ('~/.config/fontconfig/*', '/etc/fonts/local.conf')),
    ('GTK appearance', 'partial', ('portable_preferences.gtk3', 'portable_preferences.gtk4'), ('~/.config/gtk-3.0/settings.ini', '~/.config/gtk-4.0/settings.ini')),
    ('Rclone', 'partial', ('backup.configure_rclone', 'portable_preferences.rclone', 'rclone_crypt'), ('~/.config/rclone/rclone.conf',)),
    ('KDE Connect', 'partial', ('portable_preferences.kdeconnect', 'portable_preferences.kdeconnect_plugins', 'portable_preferences.kdeconnect_plugin_settings'), ('~/.config/kdeconnect/*',)),
    ('Git', 'partial', ('git_settings',), ('~/.gitconfig', '~/.config/git/config')),
    ('Firewall', 'managed', ('ufw',), ('/etc/ufw/user.rules',)),
    ('USBGuard', 'managed', ('usbguard',), ('/etc/usbguard/rules.conf',)),
)


NESTED_ROOTS = {field.split('.', 1)[0] for _, _, fields, _ in AREAS for field in fields if '.' in field}
DECLARED_FIELDS = {field for _, _, fields, _ in AREAS for field in fields}


def record_mapping(keys, name, value):
    """Record only known literal family keys, not arbitrary names or values."""
    if name not in NESTED_ROOTS:
        return
    if not isinstance(value, ast.Dict):
        keys.add(name + '.*')
        return
    for key in value.keys:
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            keys.add(name + '.*')
            continue
        field = f'{name}.{key.value}'
        if field in DECLARED_FIELDS:
            keys.add(field)


def record_assignment(keys, target, value):
    """Recognize direct top-level assignments and literal family selections."""
    if isinstance(target, ast.Name):
        if target.id in DECLARED_FIELDS:
            keys.add(target.id)
        record_mapping(keys, target.id, value)
    elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id in NESTED_ROOTS:
        name = target.value.id
        if isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, str):
            field = f'{name}.{target.slice.value}'
            if field in DECLARED_FIELDS:
                keys.add(field)
        else:
            keys.add(name + '.*')


def inventory_keys(paths):
    """Inspect explicit top-level declarations; never execute or print inventory."""
    keys = set()
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError('Inventory must be a regular file')
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    record_assignment(keys, target, node.value)
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                record_assignment(keys, node.target, node.value)
    return keys


def declared_state(keys, fields):
    """Return unknown for unresolved computed families, not a false declaration."""
    if keys.intersection(fields):
        return True
    if any('.' in field and field.split('.', 1)[0] + '.*' in keys for field in fields):
        return None
    return False


def marker_state(pattern, root, home):
    """Probe existence only; treat inaccessible directories as unknown."""
    base, relative = (home, pattern[2:]) if pattern.startswith('~/') else (root, pattern.lstrip('/'))
    return probe(base, Path(relative).parts)


def probe(base, parts):
    """Expand wildcard components without swallowing permission errors."""
    try:
        if not parts:
            base.stat()
            return 'present'
        if not stat.S_ISDIR(base.stat().st_mode):
            return 'absent'
        if '*' not in parts[0]:
            return probe(base / parts[0], parts[1:])
        states = {probe(entry, parts[1:]) for entry in base.iterdir()
                  if fnmatchcase(entry.name, parts[0])}
        return 'present' if 'present' in states else 'unknown' if 'unknown' in states else 'absent'
    except (FileNotFoundError, NotADirectoryError):
        return 'absent'
    except OSError:
        return 'unknown'


def audit(keys, root, home):
    """Classify supported areas independently of observed markers."""
    rows = []
    for name, coverage, fields, patterns in AREAS:
        states = {marker_state(pattern, root, home) for pattern in patterns}
        observed = 'present' if 'present' in states else 'unknown' if 'unknown' in states else 'absent'
        rows.append({'area': name, 'coverage': coverage, 'declared': declared_state(keys, fields), 'markers': observed})
    return rows


def selected_audit_secrets(document, paths):
    """Resolve the local host and retain only supported audit credential families."""
    configured = declarations(paths)
    hostname = configured.get("hostname") or socket.gethostname()
    if hostname is UNKNOWN or not isinstance(hostname, str):
        raise ValueError("Cannot resolve vault host")
    selected = select_host_secrets(document, hostname, "@local")
    return {key: selected[key] for key in ("crypttab_secrets", "rclone_crypt_secrets", "wireguard", "backup_secrets", "notification_secrets", "docker") if key in selected}


def audit_secrets(path, paths):
    """Use an already available GPG key or agent cache; never request a passphrase."""
    if path.suffix != ".gpg" or path.is_symlink() or any(parent.is_symlink() for parent in path.parents) or not path.is_file():
        raise ValueError("Select an existing encrypted vault")
    result = subprocess.run(["gpg", "--no-options", "--batch", "--no-tty", "--pinentry-mode", "error",
                             "--decrypt", str(path.resolve())],
                            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30)
    return selected_audit_secrets(json.loads(result.stdout), paths)


def privileged_payload(selected, secrets):
    """Pass only explicitly unlocked credentials needed by the selected system checks."""
    payload = {}
    if isinstance(secrets, dict):
        for field, key in (("wireguard_config", "wireguard"), ("crypttab", "crypttab_secrets"),
                           ("failure_notifications", "notification_secrets")):
            if field in selected and isinstance(secrets.get(key), dict):
                payload[key] = secrets[key]
        if "backup" in selected and isinstance(secrets.get("backup_secrets"), dict):
            passphrase = secrets["backup_secrets"].get("borgmatic_passphrase")
            if isinstance(passphrase, str):
                payload["backup_secrets"] = {"borgmatic_passphrase": passphrase}
    return payload


MAX_PRIVILEGED_PAYLOAD = 16 * 1024 * 1024


def peer_uid(connection):
    """Authenticate the local Linux socket peer, not an asserted user identity."""
    credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", credentials)[1]


def remaining(deadline):
    """Bound connection setup, transfer and process collection together."""
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Privileged audit timed out")
    return seconds


def run_privileged(command, payload, timeout):
    """Keep decrypted values out of sudo command arguments, stdin and I/O logs."""
    if not payload:
        return subprocess.run(command, cwd=repository_root(), stdin=subprocess.DEVNULL,
                              check=True, capture_output=True, encoding="utf-8", timeout=timeout + 10)
    data = json.dumps(payload).encode("utf-8")
    if len(data) > MAX_PRIVILEGED_PAYLOAD:
        raise ValueError("Oversized privileged audit payload")
    deadline = time.monotonic() + timeout + 10
    with tempfile.TemporaryDirectory(prefix="pyinfra-audit-", dir="/tmp") as directory:
        path = str(Path(directory) / "credentials.sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(path)
            listener.listen(1)
            listener.settimeout(0.25)
            command = [*command, "--privileged-socket", path]
            with subprocess.Popen(command, cwd=repository_root(), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8") as child:
                try:
                    while True:
                        if child.poll() is not None:
                            raise subprocess.CalledProcessError(child.returncode or 1, command)
                        remaining(deadline)
                        try:
                            connection, _ = listener.accept()
                            break
                        except TimeoutError:
                            continue
                    with connection:
                        if peer_uid(connection) != 0:
                            raise ValueError("Unexpected privileged audit peer")
                        connection.settimeout(remaining(deadline))
                        connection.sendall(data)
                        connection.shutdown(socket.SHUT_WR)
                    stdout, stderr = child.communicate(timeout=remaining(deadline))
                    if child.returncode:
                        raise subprocess.CalledProcessError(child.returncode, command)
                    return subprocess.CompletedProcess(command, child.returncode, stdout, stderr)
                finally:
                    if child.poll() is None:
                        child.kill()


def privileged_retry(paths, rows, secrets, deep, timeout):
    """Retry permission failures only, without invoking GPG or a user service manager as root."""
    selected = {row["setting"] for row in rows
                if row["status"] == "unknown" and row.get("reason") == "permission-denied"
                and row["setting"] in PRIVILEGED_FIELDS}
    if not selected:
        return rows
    command = ["/usr/bin/sudo", "-n", "--", "/usr/bin/timeout", "--kill-after=5s", str(timeout),
               "/usr/bin/python3", "-E", "-s", "-B", str(Path(__file__).resolve()),
               "--drift", "--json", "--explain"]
    for path in paths:
        command.extend(("--inventory", str(path.absolute())))
    if deep:
        command.append("--deep")
    for field in sorted(selected):
        command.extend(("--privileged-field", field))
    try:
        result = run_privileged(command, privileged_payload(selected, secrets), timeout)
        replacements = validate_rows(json.loads(result.stdout), True, selected)
        verified = {row["setting"]: row for row in replacements
                    if row["status"] in {"current", "drift", "unknown"}}
        merged = [verified.get(row["setting"], row) for row in rows]
        return context_rows(merged, declarations(paths))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return [{**row, "reason": "privileged-pass-failed"} if row["setting"] in selected else row for row in rows]


def read_privileged_payload(path, selected, uid):
    """Read selected credentials from the authenticated originating account."""
    if path is None:
        return None
    if not path.is_absolute():
        raise ValueError("Invalid privileged socket path")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(15)
        connection.connect(str(path))
        if peer_uid(connection) != uid:
            raise ValueError("Unexpected credential sender")
        with connection.makefile("rb") as stream:
            raw = stream.read(MAX_PRIVILEGED_PAYLOAD + 1)
    if len(raw) > MAX_PRIVILEGED_PAYLOAD:
        raise ValueError("Oversized privileged audit payload")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload != privileged_payload(selected, payload):
        raise ValueError("Invalid privileged audit payload")
    return payload


def main(argv=None):
    """Print fixed labels only, with optional machine-readable output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', action='append', type=Path, help='Inventory file to inspect; repeat for applicable groups')
    parser.add_argument('--drift', action='store_true', help='Compare supported literal settings against this local machine')
    parser.add_argument('--health', action='store_true', help='Inspect recorded managed backup and SMART job outcomes, without running jobs')
    parser.add_argument('--verify-backup', choices=backup_verify.MODES, help='Explicitly contact the selected backup repository and verify access, integrity or full data')
    parser.add_argument('--allow-remote', action='store_true', help='Permit explicit remote or ambiguous-mount backup repository access')
    parser.add_argument('--verify-timeout', type=int, default=300, help='Live verification timeout in seconds (1–86400; default: 300)')
    parser.add_argument('--json', action='store_true', help='Emit JSON for diagnostics integrations')
    parser.add_argument('--vault', type=Path, help='Explicitly unlock an encrypted GPG vault for storage, WireGuard, backup, notification and Docker drift checks')
    parser.add_argument('--system-account', help='Root-managed split audit for the configured non-root account; no sudo or GPG')
    parser.add_argument('--encrypted-credentials', type=Path, help='Root-owned machine-encrypted systemd audit credential')
    parser.add_argument('--user-credential-stdin', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--deep', action='store_true', help='Opt in to bounded local-only Samba upload and MPD ACL inspection')
    parser.add_argument('--explain', action='store_true', help='Include fixed diagnostic reason codes for unknown drift results')
    parser.add_argument('--privileged', action='store_true', help='Retry restricted system checks using cached sudo authorization; trusted checkout only')
    parser.add_argument('--privileged-timeout', type=int, default=60, help='Bound the privileged retry in seconds (default: 60)')
    parser.add_argument('--privileged-field', action='append', choices=sorted(PRIVILEGED_FIELDS),
                        help=argparse.SUPPRESS)
    parser.add_argument('--privileged-socket', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.system_account and (not args.drift or os.geteuid() != 0 or args.vault or args.privileged
                                or args.privileged_field or args.user_credential_stdin):
        parser.error('System audit requires a root-managed drift invocation without sudo or GPG')
    if args.encrypted_credentials and not args.system_account:
        parser.error('Encrypted audit credentials require --system-account')
    if args.user_credential_stdin and (os.geteuid() == 0 or not all((args.drift, args.json, args.explain))
                                       or args.vault or args.privileged or args.privileged_field):
        parser.error('User audit credential input is reserved for the unprivileged audit process')
    if args.privileged_socket and not args.privileged_field:
        parser.error('Privileged socket requires selected privileged fields')
    if args.privileged and (not args.drift or os.geteuid() == 0):
        parser.error('Privileged retry requires --drift from the normal non-root account')
    if not 1 <= args.privileged_timeout <= 86400:
        parser.error('--privileged-timeout must be 1–86400 seconds')
    if args.privileged_field and (not all((args.drift, args.json, args.explain)) or args.vault
                                  or args.privileged or os.geteuid() != 0):
        parser.error('Privileged field inspection requires an explicit sudo audit without vault access')
    if args.explain and not args.drift:
        parser.error('--explain requires --drift')
    if args.deep and not args.drift:
        parser.error('--deep requires --drift')
    if sum(bool(value) for value in (args.health, args.drift, args.verify_backup)) > 1:
        parser.error('--health, --drift and --verify-backup are separate reports')
    if args.verify_backup and not args.vault:
        parser.error('--verify-backup requires --vault')
    if args.allow_remote and not args.verify_backup:
        parser.error('--allow-remote requires --verify-backup')
    if not 1 <= args.verify_timeout <= 86400:
        parser.error('--verify-timeout must be 1–86400 seconds')
    if args.vault and not (args.drift or args.verify_backup):
        parser.error('--vault requires --drift or --verify-backup')
    repository = Path(__file__).absolute().parents[1] if args.system_account else repository_root()
    paths = args.inventory or [path for name in ('@local.py', 'workstation.py')
                               if (path := repository / 'group_data' / name).is_file()]
    try:
        if not paths:
            raise ValueError('No inventory files')
        if args.system_account:
            paths = [trusted_path(path) for path in paths]
        if args.verify_backup:
            rows = [backup_verify.verify(declarations(paths), audit_secrets(args.vault, paths), args.verify_backup,
                                         args.allow_remote, args.verify_timeout)]
        elif args.health:
            rows = recorded_health(declarations(paths), Path('/'), query)
        elif args.drift:
            secrets = None
            if args.vault or args.encrypted_credentials:
                try:
                    if args.encrypted_credentials:
                        secrets = selected_audit_secrets(decrypt_credentials(args.encrypted_credentials), paths)
                    else:
                        secrets = audit_secrets(args.vault, paths)
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                    # A failed optional unlock must not discard independent local evidence.
                    print("Audit warning: vault-unavailable", file=sys.stderr)
            if args.user_credential_stdin:
                secrets = read_user_credentials()
            options = {'reasons': True} if args.explain or args.privileged else {}
            if args.privileged_field:
                uid = os.environ.get("SUDO_UID", "")
                if not uid.isascii() or not uid.isdecimal() or int(uid) <= 0:
                    raise ValueError("No originating non-root account")
                account = pwd.getpwuid(int(uid))
                options.update(home=Path(account.pw_dir), username=account.pw_name,
                               privileged_fields=args.privileged_field)
                secrets = read_privileged_payload(args.privileged_socket, set(args.privileged_field), int(uid))
            if args.system_account:
                rows = system_audit(paths, args.system_account, secrets, args.deep, args.privileged_timeout,
                                    repository, Path(__file__).absolute())
            else:
                rows = audit_drift(paths, secrets=secrets, repository=repository, deep=args.deep, **options)
            if args.privileged:
                rows = privileged_retry(paths, rows, secrets, args.deep, args.privileged_timeout)
            if args.privileged or args.system_account:
                for row in rows:
                    if not args.explain or row["status"] != "unknown":
                        row.pop("reason", None)
        else:
            rows = audit(inventory_keys(paths), Path('/'), Path.home())
    except (OSError, ValueError, KeyError, SyntaxError, subprocess.SubprocessError):
        parser.exit(1, 'Audit failed: select readable, valid inventory files.\n')
    if args.json:
        print(json.dumps(rows, indent=2))
    elif args.verify_backup:
        print('Explicit live repository verification; a failed check does not necessarily mean corruption.')
        for row in rows:
            print(f"{row['setting']}: {row['status']}")
    elif args.health:
        print('Recorded job outcomes only; not a current repository or disk health check.')
        for row in rows:
            print(f"{row['setting']}: {row['status']}")
    elif args.drift:
        print('Local drift only; unknown means unsupported, ambiguous, or unavailable.')
        for row in rows:
            reason = f" ({row['reason']})" if 'reason' in row else ''
            print(f"{row['setting']}: {row['status']}{reason}")
    else:
        print('Coverage = toolkit capability; declared = explicit key exists, not necessarily enabled; None = computed family unknown.')
        print('Markers = configuration may exist; defaults and managed files also count.')
        for row in rows:
            print(f"{row['area']}: {row['coverage']}; declared={row['declared']}; markers={row['markers']}")
        print('Intentionally excluded: credentials, caches, runtime state and application data.')
    if args.verify_backup and rows[0]['status'] != 'verified':
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
