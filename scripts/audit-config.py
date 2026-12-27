#!/usr/bin/env python3
"""Inventory coverage and explicit operational health reports; never print values."""

import argparse
import ast
import json
import socket
import stat
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

from sync_common import repository_root
from helpers import backup_verify
from helpers.inspection_inventory import UNKNOWN, declarations, query
from helpers.recorded_health import recorded_health
from helpers.vault_config import select_backup_secrets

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
    ('Git', 'partial', ('git_settings', 'github_repositories'), ('~/.gitconfig', '~/.config/git/config', '~/git/*/.git')),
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


def selected_backup_secrets(document, paths):
    """Resolve the local host and retain only backup verification credentials."""
    configured = declarations(paths)
    hostname = configured.get("hostname") or socket.gethostname()
    if hostname is UNKNOWN or not isinstance(hostname, str):
        raise ValueError("Cannot resolve vault host")
    return select_backup_secrets(document, hostname)


def audit_secrets(path, paths):
    """Honor configured GPG credentials while preventing interactive passphrase entry."""
    if path.suffix != ".gpg" or path.is_symlink() or any(parent.is_symlink() for parent in path.parents) or not path.is_file():
        raise ValueError("Select an existing encrypted vault")
    result = subprocess.run(["gpg", "--batch", "--no-tty", "--pinentry-mode", "loopback",
                             "--output", "-", "--decrypt", str(path.resolve())],
                            stdin=subprocess.DEVNULL, check=True, capture_output=True, timeout=30)
    return selected_backup_secrets(json.loads(result.stdout), paths)


def _parser():
    """Build the read-only inventory audit and explicit verification CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", action="append", type=Path, help="Inventory file to inspect; repeat for applicable groups")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--health", action="store_true", help="Inspect recorded managed backup and SMART job outcomes, without running jobs")
    modes.add_argument("--verify-backup", choices=backup_verify.MODES, help="Explicitly contact the selected backup repository and verify access, integrity or full data")
    parser.add_argument("--allow-remote", action="store_true", help="Permit explicit remote or ambiguous-mount backup repository access")
    parser.add_argument("--verify-timeout", type=int, default=300, help="Live verification timeout in seconds (1–86400; default: 300)")
    parser.add_argument("--json", action="store_true", help="Emit JSON for diagnostics integrations")
    parser.add_argument("--vault", type=Path, help="Explicitly unlock an encrypted GPG vault for live backup verification")
    return parser


def _validate_args(args, parser):
    """Validate mutually required verification inputs and bounded timeout."""
    if bool(args.verify_backup) != bool(args.vault):
        parser.error("--verify-backup requires --vault, and --vault requires --verify-backup")
    if args.allow_remote and not args.verify_backup:
        parser.error("--allow-remote requires --verify-backup")
    if not 1 <= args.verify_timeout <= 86400:
        parser.error("--verify-timeout must be 1–86400 seconds")


def _audit_rows(args, paths):
    """Run only the selected static, recorded-health or explicit live mode."""
    if args.verify_backup:
        return [backup_verify.verify(declarations(paths), audit_secrets(args.vault, paths),
                                     args.verify_backup, args.allow_remote, args.verify_timeout)]
    if args.health:
        return recorded_health(declarations(paths), Path("/"), query)
    return audit(inventory_keys(paths), Path("/"), Path.home())


def _report_rows(args, rows):
    """Render selected audit results as JSON or stable human-readable labels."""
    if args.json:
        print(json.dumps(rows, indent=2))
    elif args.verify_backup or args.health:
        print("Explicit live repository verification; a failed check does not necessarily mean corruption."
              if args.verify_backup else "Recorded job outcomes only; not a current repository or disk health check.")
        for row in rows:
            print(f"{row['setting']}: {row['status']}")
    else:
        print("Coverage = toolkit capability; declared = explicit key exists, not necessarily enabled; None = computed family unknown.")
        print("Markers = configuration may exist; defaults and managed files also count.")
        for row in rows:
            print(f"{row['area']}: {row['coverage']}; declared={row['declared']}; markers={row['markers']}")
        print("Intentionally excluded: credentials, caches, runtime state and application data.")


def main(argv=None):
    """Report coverage, recorded outcomes or explicitly requested repository verification."""
    parser = _parser()
    args = parser.parse_args(argv)
    _validate_args(args, parser)
    repository = repository_root()
    paths = args.inventory or [path for name in ("@local.py", "workstation.py")
                               if (path := repository / "group_data" / name).is_file()]
    try:
        if not paths:
            raise ValueError("No inventory files")
        rows = _audit_rows(args, paths)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError, subprocess.SubprocessError):
        parser.exit(1, "Audit failed: select readable, valid inventory files and available credentials.\n")
    _report_rows(args, rows)
    return 2 if args.verify_backup and rows[0]["status"] != "verified" else 0
if __name__ == "__main__":
    raise SystemExit(main())
