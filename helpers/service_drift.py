"""Read-only local service configuration checks; never print configuration values."""

import http.client
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import xml.etree.ElementTree as ET

from helpers import apt_repository, cron_config, syncthing_config, ufw_config, wireguard_config
from helpers import failure_notifications, flatpak_config, systemd_units
from helpers.storage_drift import regular_bytes

SSH_BASELINE = "# Apply secure defaults to every destination. Keep this block first:\n# OpenSSH uses the first obtained value for each option, so later host\n# entries cannot accidentally weaken these baseline settings.\nHost *\n    HashKnownHosts yes\n    StrictHostKeyChecking accept-new\n    UpdateHostKeys yes\n    PubkeyAuthentication yes\n    IdentitiesOnly yes\n    ForwardAgent no\n    ForwardX11 no\n    PermitLocalCommand no\n    ClearAllForwardings yes\n    ConnectTimeout 15\n    ServerAliveInterval 60\n    ServerAliveCountMax 3\n\n"
UFW_PROFILES = {
    "chromecast-dlna": "[cast]\ntitle=\"Chromecast/DLNA\"\ndescription=\"Allow chromecast and DLNA casts\"\nports=32768:65535/udp|3500,3339,1900,5001,2869/udp|8009,3500/tcp\n\n[Multicast-wlan0]\ntitle=Multicast Discovery on wlan0\ndescription=Allow IGMP, mDNS and SSDP multicast traffic\nports=5353/udp|1800/udp|1900/udp\n\n# You will also need the following rules, which are not possible to set in app profiles\n# IGMP\n# sudo ufw allow in on wlan0 to 224.0.0.1 proto igmp\n# mDNS\n# sudo ufw allow in on wlan0 to 224.0.0.251 port 5353 proto udp\n# SSDP\n# sudo ufw allow in on wlan0 to 239.255.255.250 port 1900 proto udp\n# sudo ufw allow in on wlan0 to 239.255.255.250 port 1800 proto udp\n",
    "kdeconnect": "[kdeconnect]\ntitle=\"kadeconnect\"\ndescription=\"Allow kdeconnect connections\"\nports=1714:1764/udp|1714:1764/tcp\n",
    "localsend": "[localsend]\ntitle=\"localsend\"\ndescription=\"Allow localsend connections\"\nports=53317/udp|53317/tcp\n"
}
UFW_APPLICATIONS = {"chromecast-dlna": "cast", "kdeconnect": "kdeconnect", "localsend": "localsend", "ssh": "22/tcp"}


def directives(text):
    """Compare ordered non-comment configuration lines without evaluating them."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def ssh_current(desired, home):
    """Compare the deployed SSH baseline and selected ordered host blocks."""
    if not isinstance(desired, dict):
        raise ValueError("Invalid SSH configuration")
    expected = SSH_BASELINE
    for name, options in desired.items():
        if not isinstance(name, str) or not name.strip() or not name.isprintable() or not isinstance(options, str):
            raise ValueError("Invalid SSH host block")
        expected += f"\nHost {name}\n{options}\n"
    path = home / ".ssh/config"
    raw = regular_bytes(path)
    return (raw is not None and directives(raw.decode("utf-8")) == directives(expected)
            and path.stat().st_uid == os.getuid() and stat.S_IMODE(path.stat().st_mode) == 0o600)


def authorized_keys_current(desired, home, username):
    """Compare inline public keys for the current account; never open inventory paths."""
    if not isinstance(desired, dict):
        raise ValueError("Invalid authorized-key mapping")
    if username not in desired:
        return None
    keys = desired[username]
    if isinstance(keys, str):
        keys = [keys]
    if not isinstance(keys, list) or not all(isinstance(key, str) and re.fullmatch(
            r"(?:ssh-(?:rsa|ed25519|dss)|ecdsa-sha2-[A-Za-z0-9-]+|sk-[A-Za-z0-9@._-]+) [A-Za-z0-9+/]+={0,2}(?: [^\r\n]*)?", key.strip())
            for key in keys):
        return None
    path = home / ".ssh/authorized_keys"
    raw = regular_bytes(path)
    if (raw is None or directives(raw.decode("utf-8")) != [key.strip() for key in keys]
            or path.stat().st_uid != os.getuid() or stat.S_IMODE(path.stat().st_mode) != 0o600):
        return False
    return True if set(desired) == {username} else None


def named_jobs(text):
    """Parse pyinfra's stable name comments; reject duplicate or ambiguous jobs."""
    jobs = {}
    marker = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("# pyinfra-name="):
            if marker is not None:
                raise ValueError("Ambiguous cron job markers")
            marker = line.partition("=")[2]
            continue
        if not line or line.startswith("#"):
            continue
        if re.match(r"""^(?:"[^"]*"|'[^']*'|[A-Za-z_][A-Za-z0-9_]*)\s*=""", line):
            marker = None
            continue
        if marker is None:
            continue
        fields = line.split(None, 1 if line.startswith("@") else 5)
        if marker in jobs or len(fields) != (2 if line.startswith("@") else 6):
            raise ValueError("Ambiguous named cron job")
        jobs[marker] = (" ".join(fields[:-1]), fields[-1])
        marker = None
    return jobs


def cron_schedule(schedule):
    """Mirror pyinfra's omitted-field defaults and comma-separated lists."""
    if "special_time" in schedule:
        return schedule["special_time"]
    fields = []
    for field in ("minute", "hour", "day_of_month", "month", "day_of_week"):
        value = schedule.get(field, "*")
        fields.append(",".join(map(str, value)) if isinstance(value, list) else str(value))
    return " ".join(fields)


def read_crontab(account):
    """Read the selected accessible account, distinguishing missing and failed reads."""
    command = ["crontab", "-l"]
    if os.geteuid() == 0:
        command.extend(["-u", account])
    result = subprocess.run(command, capture_output=True, text=True, timeout=15,
                            stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"}, check=False)
    if result.returncode == 1 and result.stderr.strip() == f"no crontab for {account}":
        return ""
    result.check_returncode()
    return result.stdout


def cron_current(desired, root, username, same_user):
    """Compare only selected named jobs; never execute commands or change a crontab."""
    if root != Path("/"):
        return None
    jobs = cron_config.normalize(desired, username if same_user else "unresolved-local-user")
    unknown = False
    cache = {}
    for name, command, account, present, schedule in jobs:
        if account == "unresolved-local-user" or (account == "root" and os.geteuid() != 0):
            unknown = True
            continue
        try:
            if account not in cache:
                cache[account] = named_jobs(read_crontab(account))
        except (OSError, ValueError, subprocess.SubprocessError):
            unknown = True
            continue
        actual = cache[account].get(name)
        if (present and actual != (cron_schedule(schedule), command.strip())) or (not present and actual is not None):
            return False
    return None if unknown else True


def ufw_current(desired, root, query, deep=False):
    """Check selected rule identities, authoritative comments and default policies."""
    if root != Path("/"):
        return None
    if not isinstance(desired, dict):
        raise ValueError("Invalid firewall configuration")
    expected = {}
    profiles = []
    for name, config in desired.items():
        if name == "enabled":
            if config is not True:
                return None
            continue
        if not isinstance(name, str) or not name.strip() or not name.isprintable():
            raise ValueError("Invalid firewall rule name")
        if isinstance(config, dict) and set(config) == {"action", "rule"}:
            action, rule = config["action"], config["rule"]
        elif name in UFW_APPLICATIONS:
            action, rule = config, UFW_APPLICATIONS[name]
            if name in UFW_PROFILES:
                profiles.append(name)
        else:
            return None
        if action not in ("Allow", "Deny") or not isinstance(rule, str):
            raise ValueError("Invalid firewall rule")
        tokens, _ = ufw_config.split_rule_comment(shlex.split(rule))
        identity = ufw_config.rule_identity(action, tokens)
        if not tokens or identity in expected:
            raise ValueError("Ambiguous firewall rules")
        expected[identity] = name
    status = query("ufw", "status", "verbose").splitlines()
    if "Status: inactive" in status:
        return False
    if "Status: active" not in status:
        return None
    defaults = next((line for line in status if line.startswith("Default:")), "")
    if not defaults:
        return None
    if "deny (incoming)" not in defaults or "allow (outgoing)" not in defaults:
        return False
    lines = [line.strip() for line in query("ufw", "show", "added").splitlines() if line.strip()]
    if not lines or not lines[0].startswith("Added user rules ("):
        return None
    actual = {}
    for line in lines[1:]:
        if line == "None" and len(lines) == 2:
            continue
        tokens = shlex.split(line)
        if len(tokens) < 3 or tokens[0] != "ufw":
            return None
        if tokens[1] not in {"allow", "deny", "reject", "limit"}:
            return None
        arguments, comment = ufw_config.split_rule_comment(tokens[2:])
        actual.setdefault(ufw_config.rule_identity(tokens[1], arguments), set()).add(comment)
    if any(actual.get(identity) != {name} for identity, name in expected.items()):
        return False
    for name in profiles:
        if regular_bytes(root / "etc/ufw/applications.d" / name) != UFW_PROFILES[name].encode():
            return False
    return ufw_kernel_current(root, query) if deep else True


def filter_rules(text):
    """Parse ordered rules and policies from a complete iptables-save filter table."""
    tables = text.splitlines()
    if tables.count("*filter") != 1:
        return None
    start = tables.index("*filter") + 1
    try:
        end = tables.index("COMMIT", start)
    except ValueError:
        return None
    policies, rules = {}, {}
    for line in tables[start:end]:
        if not line or line.startswith("#"):
            continue
        if line.startswith(":"):
            fields = line[1:].split()
            if len(fields) != 3 or fields[0] in policies:
                return None
            policies[fields[0]] = fields[1]
        elif line.startswith("-A "):
            tokens = shlex.split(line)
            if len(tokens) < 3:
                return None
            chain = tokens[1]
            # iptables-save may insert a redundant protocol match.
            args = tokens[2:]
            normalized = []
            index = 0
            while index < len(args):
                if args[index] == "-m" and index + 1 < len(args) and args[index + 1] in {"tcp", "udp"}:
                    index += 2
                    continue
                normalized.append(args[index])
                index += 1
            rules.setdefault(chain, []).append(tuple(normalized))
        else:
            return None
    return policies, rules


def ufw_kernel_current(root, query):
    """Compare persisted user-chain order and actual kernel policy, without loading modules."""
    ipv6 = regular_bytes(root / "etc/default/ufw")
    if ipv6 is None:
        return None
    selection = [line.split("=", 1)[1].strip().strip('"') for line in ipv6.decode().splitlines()
                 if line.startswith("IPV6=")]
    if selection not in (["yes"], ["no"]):
        return None
    families = [("user.rules", "iptables-save")]
    if selection == ["yes"]:
        families.append(("user6.rules", "ip6tables-save"))
    unknown = False
    for filename, executable in families:
        saved = regular_bytes(root / "etc/ufw" / filename)
        if saved is None:
            unknown = True
            continue
        expected, observed = filter_rules(saved.decode()), filter_rules(query(executable))
        if expected is None or observed is None:
            unknown = True
            continue
        policies, rules = observed
        if policies.get("INPUT") != "DROP" or policies.get("OUTPUT") != "ACCEPT":
            return False
        for direction in ("input", "output", "forward"):
            chain = "ufw-user-" + direction
            if chain not in expected[0]:
                unknown = True
                continue
            if chain not in policies or expected[1].get(chain, []) != rules.get(chain, []):
                return False
            parent = "ufw-before-" + direction
            if ("-j", chain) not in rules.get(parent, []):
                return False
            if ("-j", parent) not in rules.get(direction.upper(), []):
                return False
    # Custom chains and earlier hooks can alter actual packet decisions.
    # Matching the selected policy is not proof of global packet reachability.
    return None if unknown else True


def syncthing_current(desired, root, home):
    """Read local GUI configuration and use the existing GET-only sharing planner."""
    if root != Path("/"):
        return None
    if not isinstance(desired, dict) or set(desired) - {"gui_address", "devices", "folders"}:
        return None
    sharing = {key: desired[key] for key in ("devices", "folders") if key in desired}
    syncthing_config.normalize(sharing)
    path = syncthing_config.config_path()
    if not path.is_relative_to(home):
        return None
    raw = regular_bytes(path)
    if raw is None:
        return False
    try:
        gui = ET.fromstring(raw).find("gui")
        if gui is None:
            return None
        if gui.findtext("address") != desired.get("gui_address", "127.0.0.1:8384"):
            return False
        if any(sharing.values()):
            return not syncthing_config.reconcile(syncthing_config.LocalAPI(path), sharing)
    except (ET.ParseError, http.client.HTTPException, AttributeError, IndexError):
        return None
    return True


def apt_sources_current(desired, root, query=None):
    """Check generated sources and embedded/imported key material without networking."""
    if not isinstance(desired, dict):
        raise ValueError("Invalid APT sources")
    unknown = False
    checked = False
    for name, repo in desired.items():
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name)
                or name in {".", ".."} or not isinstance(repo, dict)):
            raise ValueError("Invalid repository")
        if repo.get("enabled", True) is False:
            continue
        checked = True
        repository = repo["repository"]
        if "inline_key" in repo and ("key" in repo or "keys" in repo or repo.get("signed_by_fingerprints")):
            raise ValueError("Conflicting APT signing references")
        keys, options = ([], []) if "inline_key" in repo else apt_repository.signing_references(name, repo)
        if "inline_key" in repo or repository.get("options"):
            extension = ".sources"
            expected = apt_repository.deb822_text(repo, options[0].partition("=")[2] if options else None)
        else:
            extension = ".list"
            expected = "\n".join(apt_repository.list_lines(repository, options)) + "\n"
        raw = regular_bytes(root / "etc/apt/sources.list.d" / (name + extension))
        if raw is None:
            return False
        # Deb822 continuation indentation and paragraph boundaries are significant.
        if extension == ".sources":
            if raw != expected.encode("utf-8"):
                return False
        elif directives(raw.decode("utf-8")) != directives(expected):
            return False
        key_unknown = False
        observed = set()
        selectors = {value.rstrip("!").upper() for value in repo.get("signed_by_fingerprints", [])}
        for key in keys:
            path = root / key["path"].lstrip("/")
            raw = regular_bytes(path)
            if not raw:
                return False
            if "public_data" in key:
                data = bytes.fromhex(key["public_data"])
                if "url" in key or not data or len(data) > 1024 * 1024:
                    raise ValueError("Invalid imported APT signing material")
                if raw != data:
                    return False
            fingerprints = key.get("fingerprints")
            if fingerprints is not None and (not isinstance(fingerprints, list) or not fingerprints or not all(
                    isinstance(value, str) and re.fullmatch(r"[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64}", value)
                    for value in fingerprints)):
                raise ValueError("Invalid APT key fingerprint list")
            if selectors or ("public_data" not in key and fingerprints is not None):
                actual = flatpak_config.public_fingerprints(path, query) if query is not None else None
                if actual is None:
                    key_unknown = True
                else:
                    if fingerprints is not None and actual != {value.upper() for value in fingerprints}:
                        return False
                    observed.update(actual)
            elif "public_data" not in key:
                key_unknown = True
        if selectors and not selectors <= observed:
            # Inaccessible evidence must not be mistaken for a missing key.
            if not key_unknown:
                return False
        unknown |= key_unknown
    return None if unknown or not checked else True


def wireguard_current(desired, root, secrets=None):
    """Check selected saved WireGuard files without activating tunnels or executing hooks."""
    interfaces = dict(wireguard_config.interface_entries(desired))
    credentials = ({} if secrets is None else {
        name: values for name, _, values in wireguard_config.validated_interfaces(desired, secrets)
    })
    unknown = False
    for name, entry in interfaces.items():
        path = root / "etc/wireguard" / (name + ".conf")
        raw = regular_bytes(path)
        if raw is None:
            return False
        current = wireguard_config.content_current(entry, raw.decode("utf-8"), credentials.get(name))
        if current is False or not wireguard_config.metadata_current(path):
            return False
        if current is None:
            unknown = True
    return None if unknown or not interfaces else True

def root_file(path, mode):
    """Check root-owned regular file metadata without opening the file."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe notification path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_gid == 0
            and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == mode)


def notifications_current(settings, root, repository, secrets):
    """Check installed notification policy without delivery or credential output."""
    if not isinstance(settings, dict) or not settings:
        return None
    if any(not failure_notifications.channel_name(name) or not isinstance(entry, dict)
           or set(entry) != {"backend"} or entry["backend"] not in ("ntfy", "webhook")
           for name, entry in settings.items()):
        return None
    config = root / "etc" / failure_notifications.CONFIG
    script = root / "etc" / failure_notifications.SCRIPT
    unit = root / "etc/systemd/system" / failure_notifications.UNIT
    if not all(root_file(path, mode) for path, mode in ((config, 0o600), (script, 0o644), (unit, 0o644))):
        return False
    if regular_bytes(unit) != (systemd_units.MARKER + "\n" + failure_notifications.UNIT_CONTENT).encode():
        return False
    if repository is not None:
        source = regular_bytes(repository / "helpers/failure_notifications.py")
        if source is not None and regular_bytes(script) != source:
            return False
    else:
        source = None
    if secrets is None:
        return None
    expected = failure_notifications.configuration(settings, secrets)
    actual = failure_notifications.decode_config(regular_bytes(config))
    if any(actual.get(name) != entry for name, entry in expected.items()):
        return False
    return None if source is None else True
