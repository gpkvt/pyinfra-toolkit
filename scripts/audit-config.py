#!/usr/bin/env python3
"""Inventory coverage audit: inspect local configuration metadata, never values."""

import argparse
import ast
import json
import stat
from fnmatch import fnmatchcase
from pathlib import Path

from sync_common import repository_root
from helpers.config_drift import audit as audit_drift

# A marker is a hint, not proof of customization or a desired state.
AREAS = (
    ('APT', 'managed', ('apt_packages', 'apt_sources'), ('/etc/apt/sources.list.d/*',)),
    ('Flatpak', 'partial', ('flatpak_packages', 'flatpak_remotes', 'flatpak_overrides'), ('~/.local/share/flatpak/overrides/*', '/var/lib/flatpak/overrides/*')),
    ('NetworkManager', 'partial', ('network_profiles',), ('/etc/NetworkManager/system-connections/*',)),
    ('systemd units', 'partial', ('cron_jobs', 'systemd_units'), ('/etc/systemd/system/*.service', '/etc/systemd/system/*.timer', '/etc/systemd/system/*.d/*', '~/.config/systemd/user/*')),
    ('Mounts', 'partial', ('mounts',), ('/etc/fstab',)),
    ('Desktop defaults', 'partial', ('desktop',), ('~/.config/mimeapps.list', '~/.local/share/applications/*.desktop', '~/.config/user-dirs.dirs', '~/.config/autostart/*.desktop', '/etc/xdg/autostart/*.desktop')),
    ('Audio', 'partial', ('mpd', 'portable_preferences'), ('~/.config/pipewire/*', '~/.config/wireplumber/*', '/etc/pipewire/*', '/etc/wireplumber/*')),
    ('User groups', 'partial', ('supplementary_groups',), ('/etc/group',)),
    ('Syncthing', 'partial', ('syncthing',), ('~/.local/state/syncthing/config.xml', '~/.config/syncthing/config.xml')),
    ('COSMIC', 'partial', ('cosmic',), ('~/.config/cosmic/*',)),
    ('Printing', 'partial', ('peripherals',), ('/etc/cups/printers.conf', '~/.cups/lpoptions')),
    ('Bluetooth', 'partial', ('portable_preferences',), ('/etc/bluetooth/main.conf',)),
    ('Login manager', 'partial', ('portable_preferences',), ('/etc/gdm3/*', '/etc/lightdm/*', '/etc/greetd/*')),
    ('SSH server', 'partial', ('ssh_authorized_keys', 'ssh_keys', 'portable_preferences'), ('/etc/ssh/sshd_config.d/*',)),
    ('GnuPG', 'partial', ('portable_preferences',), ('~/.gnupg/gpg.conf', '~/.gnupg/gpg-agent.conf')),
    ('Time synchronization', 'partial', ('systemd_settings',), ('/etc/systemd/timesyncd.conf.d/*', '/etc/chrony/conf.d/*')),
    ('Journal', 'partial', ('systemd_settings',), ('/etc/systemd/journald.conf.d/*',)),
    ('Bootloader', 'partial', ('portable_preferences',), ('/etc/default/grub', '/etc/default/grub.d/*.cfg', '/etc/kernel/cmdline')),
    ('Backup', 'partial', ('backup',), ('~/.config/borgmatic/*', '~/.config/restic/*')),
    ('Storage monitoring', 'partial', ('storage',), ('/etc/smartd.conf', '/etc/systemd/system/pyinfra-storage-health-*.timer')),
    ('Security updates and PAM', 'partial', ('apparmor_profiles', 'sudoers_rules', 'ufw', 'usbguard'), ('/etc/apt/apt.conf.d/*', '/etc/security/limits.d/*', '/etc/pam.d/*', '/etc/systemd/coredump.conf.d/*')),
    ('Power', 'partial', ('power', 'systemd_settings'), ('/etc/tlp.d/*', '/etc/systemd/sleep.conf.d/*', '/etc/systemd/logind.conf.d/*', '/etc/systemd/logind.conf')),
    ('VSCodium', 'partial', ('vscodium',), ('~/.config/VSCodium/User/keybindings.json', '~/.config/VSCodium/User/snippets/*', '~/.config/VSCodium/User/profiles/*')),
    ('Mullvad Browser', 'partial', ('mullvad_browser_prefs', 'mullvad_extensions'), ('~/.mullvad/mullvadbrowser/profiles.ini',)),
    ('Shell', 'partial', ('zsh', 'zshrc_imports', 'shell_preferences', 'tmux', 'tmux_settings'), ('~/.zshrc', '~/.bashrc', '~/.profile', '~/.tmux.conf', '~/.config/tmux/*.conf')),
    ('Fonts', 'partial', ('powerline_fonts', 'portable_preferences'), ('~/.config/fontconfig/*', '/etc/fonts/local.conf')),
    ('GTK appearance', 'partial', ('portable_preferences',), ('~/.config/gtk-3.0/settings.ini', '~/.config/gtk-4.0/settings.ini')),
    ('Rclone', 'partial', ('backup', 'portable_preferences'), ('~/.config/rclone/rclone.conf',)),
    ('KDE Connect', 'partial', ('portable_preferences',), ('~/.config/kdeconnect/*',)),
    ('Git', 'partial', ('git_settings',), ('~/.gitconfig', '~/.config/git/config')),
    ('Firewall', 'managed', ('ufw',), ('/etc/ufw/user.rules',)),
    ('USBGuard', 'managed', ('usbguard',), ('/etc/usbguard/rules.conf',)),
)


def inventory_keys(paths):
    """Inspect literal top-level assignments; never execute or print inventory."""
    keys = set()
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError('Inventory must be a regular file')
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                keys.update(target.id for target in node.targets if isinstance(target, ast.Name))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                keys.add(node.target.id)
    return keys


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
        rows.append({'area': name, 'coverage': coverage, 'declared': bool(keys.intersection(fields)), 'markers': observed})
    return rows


def main(argv=None):
    """Print fixed labels only, with optional machine-readable output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', action='append', type=Path, help='Inventory file to inspect; repeat for applicable groups')
    parser.add_argument('--drift', action='store_true', help='Compare supported literal settings against this local machine')
    parser.add_argument('--json', action='store_true', help='Emit JSON for diagnostics integrations')
    args = parser.parse_args(argv)
    paths = args.inventory or [path for name in ('@local.py', 'workstation.py')
                               if (path := repository_root() / 'group_data' / name).is_file()]
    try:
        if not paths:
            raise ValueError('No inventory files')
        rows = audit_drift(paths) if args.drift else audit(inventory_keys(paths), Path('/'), Path.home())
    except (OSError, ValueError, SyntaxError):
        parser.exit(1, 'Audit failed: select readable, valid inventory files.\n')
    if args.json:
        print(json.dumps(rows, indent=2))
    elif args.drift:
        print('Local drift only; unknown means unsupported, ambiguous, or unavailable.')
        for row in rows:
            print(f"{row['setting']}: {row['status']}")
    else:
        print('Coverage = toolkit capability; declared = key exists, not necessarily enabled.')
        print('Markers = configuration may exist; defaults and managed files also count.')
        for row in rows:
            print(f"{row['area']}: {row['coverage']}; declared={row['declared']}; markers={row['markers']}")
        print('Intentionally excluded: credentials, caches, runtime state and application data.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
