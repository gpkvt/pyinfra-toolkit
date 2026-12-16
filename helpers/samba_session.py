"""Select and own a temporary trusted LAN or isolated Samba Wi-Fi session."""

import argparse
import configparser
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import uuid


UNIT = "pyinfra-samba-session.service"
CHAIN = "ufw-user-input"
INTERFACE = re.compile(r"[A-Za-z0-9_.-]{1,15}")
PRIVATE = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def settings(config, networks, timeout, interface):
    """Validate public policy shared by deployment, audit and session controller."""
    mode = config.get("network_mode", "auto")
    ssid = config.get("ap_ssid", "Samba-Dropbox")
    adapter = config.get("ap_interface")
    network = config.get("ap_network", "10.77.0.0/24")
    if mode not in ("auto", "fixed"):
        raise ValueError("samba.network_mode must be auto or fixed")
    if not isinstance(ssid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,31}", ssid) or ssid != ssid.rstrip():
        raise ValueError("samba.ap_ssid must be a simple 1–32 character Wi-Fi name")
    if adapter is not None and (not isinstance(adapter, str) or not INTERFACE.fullmatch(adapter) or adapter == "lo"):
        raise ValueError("samba.ap_interface must be a valid Wi-Fi interface name")
    try:
        subnet = ipaddress.ip_network(network)
    except (TypeError, ValueError):
        raise ValueError("samba.ap_network must be a private IPv4 /24") from None
    if subnet.version != 4 or subnet.prefixlen != 24 or not any(subnet.subnet_of(parent) for parent in PRIVATE):
        raise ValueError("samba.ap_network must be a private IPv4 /24")
    if mode == "auto" and not INTERFACE.fullmatch(interface):
        raise ValueError("samba.interface must be a simple Linux interface name in auto mode")
    return {"network_mode": mode, "ap_ssid": ssid, "ap_interface": adapter, "ap_network": str(subnet),
            "allowed_networks": networks, "idle_timeout": timeout, "interface": interface}


def packages(policy):
    """Do not install or activate NetworkManager on an existing network stack."""
    result = ["samba", "smbclient"]
    if policy["network_mode"] == "auto":
        result.extend(["nftables", "iptables", "iproute2", "dnsmasq-base", "python3"])
    elif policy["idle_timeout"]:
        result.append("nftables")
    return result


def execute(*argv, data=None, allowed=(0,)):
    """Run a bounded command without logging raw output or secret material."""
    try:
        result = subprocess.run(argv, input=data, capture_output=True, text=True, timeout=35,
                                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
                                check=False)
    except (OSError, subprocess.SubprocessError):
        raise ValueError(f"{argv[0]} could not be executed; inspect the local service") from None
    if result.returncode not in allowed:
        raise ValueError(f"{argv[0]} failed (exit {result.returncode}); inspect the local service")
    return result


def parse_devices(text):
    """Parse NetworkManager's terse device table, ignoring nonphysical devices."""
    devices = {}
    for line in text.splitlines():
        fields = line.split(":")
        if len(fields) != 3:
            raise ValueError("Unexpected NetworkManager device response")
        interface, kind, state = fields
        if kind not in ("ethernet", "wifi"):
            continue
        if not INTERFACE.fullmatch(interface) or interface in devices:
            raise ValueError("Ambiguous physical network interface")
        devices[interface] = (kind, state)
    return devices


def local_addresses(links, interface):
    """Return usable globally scoped local addresses and attached subnet prefixes."""
    result = []
    for link in links:
        if link["ifname"] != interface or not {"UP", "LOWER_UP"} <= set(link.get("flags", [])):
            continue
        for address in link.get("addr_info", []):
            if address.get("scope") != "global" or address.get("tentative") or address.get("dadfailed"):
                continue
            value = ipaddress.ip_interface(f'{address["local"]}/{address["prefixlen"]}')
            if not (value.ip.is_loopback or value.ip.is_link_local or value.ip.is_multicast or value.ip.is_unspecified):
                result.append(value)
    return result


def trusted_bindings(addresses, allowed):
    """Only permit the intersection of explicitly trusted CIDRs and attached networks."""
    result = set()
    for address in addresses:
        for network in allowed:
            if address.version == network.version and address.ip in network:
                selected = address.network if address.network.subnet_of(network) else network
                result.add((str(address.ip), str(selected)))
    return sorted(result)


def select_network(policy, devices, links, ap_capable):
    """Prefer a connected trusted LAN; never repurpose an occupied adapter."""
    allowed = [ipaddress.ip_network(value) for value in policy["allowed_networks"]]
    occupied = False
    for interface in sorted(devices, key=lambda value: (value != policy["interface"], value)):
        _, status = devices[interface]
        addresses = local_addresses(links, interface)
        if status.startswith("connected") or addresses:
            occupied = True
            bindings = trusted_bindings(addresses, allowed)
            if bindings:
                return {"mode": "lan", "interface": interface, "bindings": bindings}
        elif status not in ("disconnected", "unavailable", "unmanaged"):
            occupied = True
    if occupied:
        raise ValueError("A physical network is connected or busy but no trusted LAN is usable; refusing to disconnect it")
    for interface, (kind, status) in sorted(devices.items()):
        if kind == "wifi" and status == "disconnected" and policy["ap_interface"] in (None, interface) and ap_capable(interface):
            subnet = ipaddress.ip_network(policy["ap_network"])
            return {"mode": "ap", "interface": interface, "bindings": [(str(subnet.network_address + 1), str(subnet))]}
    raise ValueError("No disconnected AP-capable Wi-Fi adapter; check radio, NetworkManager and samba.ap_interface")


def check_overlap(subnet, links, routes):
    """Refuse an AP subnet overlapping any existing IPv4 address or nondefault route."""
    for link in links:
        for address in link.get("addr_info", []):
            if address.get("family") == "inet":
                if subnet.overlaps(ipaddress.ip_interface(f'{address["local"]}/{address["prefixlen"]}').network):
                    raise ValueError("Samba AP subnet overlaps an existing address; configure samba.ap_network")
    for route in routes:
        destination = route.get("dst", "default")
        if destination not in ("default", "0.0.0.0/0") and subnet.overlaps(ipaddress.ip_network(destination, strict=False)):
            raise ValueError("Samba AP subnet overlaps an existing route; configure samba.ap_network")


def nft_rules(state):
    """Scope SMB to exact local addresses and source networks; isolate hotspot forwarding."""
    interface = state["interface"]
    lines = [f'table inet {state["table"]} {{', '    counter smb_traffic { }', '    chain input {',
             '        type filter hook input priority -20; policy accept;',
             '        iifname "lo" tcp dport 445 accept']
    for address, network in state["bindings"]:
        family = "ip" if ipaddress.ip_address(address).version == 4 else "ip6"
        lines.append(f'        iifname "{interface}" {family} saddr {network} {family} daddr {address} tcp dport 445 counter name smb_traffic accept')
    lines.append("        tcp dport 445 drop")
    if state["mode"] == "ap":
        lines.extend([f'        iifname "{interface}" ip protocol udp udp sport 68 udp dport 67 accept',
                      f'        iifname "{interface}" drop'])
    lines.append("    }")
    if state["mode"] == "ap":
        lines.extend(["    chain forward {", "        type filter hook forward priority -20; policy accept;",
                      f'        iifname "{interface}" drop', f'        oifname "{interface}" drop', "    }"])
    lines.append("}")
    return "\n".join(lines) + "\n"


def firewall_rules(state):
    """Create runtime-only UFW chain rules tagged with a unique session identifier."""
    tag = "pyinfra-samba-" + state["token"]
    suffix = ["-m", "comment", "--comment", tag, "-j", "ACCEPT"]
    interface = ["-i", state["interface"]]
    for address, network in state["bindings"]:
        executable = "iptables" if ipaddress.ip_address(address).version == 4 else "ip6tables"
        yield executable, interface + ["-s", network, "-d", address, "-p", "tcp", "--dport", "445"] + suffix
    if state["mode"] == "ap":
        yield "iptables", interface + ["-p", "udp", "--sport", "68", "--dport", "67"] + suffix


def profile_text(state, ssid, password):
    """Construct a volatile NM keyfile; the password never appears in argv."""
    address, subnet = state["bindings"][0]
    prefix = ipaddress.ip_network(subnet).prefixlen
    return (f'[connection]\nid=pyinfra-samba-{state["token"]}\nuuid={state["uuid"]}\n'
            f'type=wifi\ninterface-name={state["interface"]}\nautoconnect=false\n'
            f'\n[wifi]\nmode=ap\nssid={ssid}\nap-isolation=1\n'
            f'\n[wifi-security]\nkey-mgmt=wpa-psk\nproto=rsn;\npairwise=ccmp;\ngroup=ccmp;\npsk={password}\n'
            f'\n[ipv4]\nmethod=manual\naddress1={address}/{prefix}\nnever-default=true\nmay-fail=false\n'
            '\n[ipv6]\nmethod=disabled\n')


def safe_directory(path, mode):
    """Use only owned non-writable directories; never follow a path supplied by a user."""
    path.mkdir(mode=mode, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise ValueError("Unsafe Samba runtime directory")


def write_new(path, text, mode=0o600):
    """Create a new file without following links or overwriting another owner."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode), "w", encoding="utf-8") as handle:
        handle.write(text)


class Session:
    """Journal only owned session resources and roll them back on any start failure."""

    def __init__(self, root=Path("/"), command=execute):
        self.root = root
        self.command = command
        self.runtime = root / "run/pyinfra-samba"
        self.journal = self.runtime / "state.json"
        self.include = root / "run/samba/pyinfra-session.conf"
        self.marker = root / "run/samba-started"
        self.idle = root / "run/samba-idle.state"

    def read(self, *args):
        return self.command(*args).stdout

    def save(self, state):
        """Atomically persist intent before making any externally visible mutation."""
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.runtime, delete=False) as handle:
            json.dump(state, handle)
            name = handle.name
        os.replace(name, self.journal)

    def state(self):
        return json.loads(self.journal.read_text(encoding="utf-8")) if self.journal.exists() else None

    def devices(self):
        return parse_devices(self.read("nmcli", "-t", "--escape", "no", "-f", "DEVICE,TYPE,STATE", "device", "status"))

    def links(self):
        return json.loads(self.read("ip", "-j", "address", "show"))

    def capable(self, interface):
        return self.read("nmcli", "-g", "WIFI-PROPERTIES.AP", "device", "show", interface).strip() == "yes"

    def active(self, unit):
        return self.command("systemctl", "is-active", "--quiet", unit, allowed=(0, 3, 4)).returncode == 0

    def profile(self, state):
        return self.root / "run/NetworkManager/system-connections" / f'pyinfra-samba-{state["token"]}.nmconnection'

    def tables(self):
        return {(item["table"]["family"], item["table"]["name"])
                for item in json.loads(self.read("nft", "-j", "list", "tables"))["nftables"] if "table" in item}

    def rule_present(self, executable, rule):
        return self.command(executable, "-w", "-C", CHAIN, *rule, allowed=(0, 1)).returncode == 0

    def add_firewall(self, state):
        """Append session rules without changing persistent UFW or bypassing earlier denies."""
        for executable, rule in firewall_rules(state):
            self.read(executable, "-w", "-S", CHAIN)
            if not self.rule_present(executable, rule):
                self.command(executable, "-w", "-A", CHAIN, *rule)

    def remove_firewall(self, state):
        """Remove only exact tagged rules, tolerating a UFW reload that removed them."""
        for executable, rule in firewall_rules(state):
            chains = self.read(executable, "-w", "-S")
            if f"-N {CHAIN}" in chains.splitlines():
                while self.rule_present(executable, rule):
                    self.command(executable, "-w", "-D", CHAIN, *rule)

    def activate_ap(self, state, policy):
        """Start a local-only AP and dedicated DHCP without forwarding or DNS."""
        interface = state["interface"]
        # Recheck after guard installation, immediately before touching NetworkManager.
        if self.devices().get(interface) != ("wifi", "disconnected"):
            raise ValueError("Wi-Fi adapter became busy; refusing to interrupt it")
        if not self.capable(interface):
            raise ValueError("Wi-Fi AP support disappeared")
        profile = self.profile(state)
        safe_directory(profile.parent, 0o700)
        write_new(profile, profile_text(state, policy["ap_ssid"], secrets.token_urlsafe(18)))
        self.command("nmcli", "connection", "load", str(profile))
        if self.devices().get(interface) != ("wifi", "disconnected"):
            raise ValueError("Wi-Fi adapter became busy before activation")
        self.command("nmcli", "--wait", "25", "connection", "up", "uuid", state["uuid"], "ifname", interface)
        address, subnet = state["bindings"][0]
        if address not in {str(item.ip) for item in local_addresses(self.links(), interface)}:
            raise ValueError("NetworkManager did not assign the selected AP address")
        network = ipaddress.ip_network(subnet)
        self.command("systemd-run", "--collect", "--unit=" + state["dhcp"], "--property=Type=exec", "--",
                     "/usr/sbin/dnsmasq", "--conf-file=/dev/null", "--keep-in-foreground", "--port=0",
                     "--interface=" + interface, "--bind-interfaces", "--except-interface=lo",
                     f"--dhcp-range={network.network_address + 20},{network.network_address + 200},255.255.255.0,1h",
                     "--dhcp-option=3", "--dhcp-option=6", "--leasefile-ro", "--pid-file=", "--quiet-dhcp")
        if not self.active(state["dhcp"]):
            raise ValueError("The isolated Samba DHCP service failed to start")

    def verify_sockets(self, state):
        """Refuse a daemon that did not bind exactly the selected non-loopback addresses."""
        expected = {address for address, _ in state["bindings"]}
        found = set()
        for line in self.read("ss", "-H", "-ltn", "sport", "=", ":445").splitlines():
            field = line.split()[3].rsplit(":", 1)[0].strip("[]")
            try:
                address = ipaddress.ip_address(field.split("%", 1)[0])
            except ValueError:
                raise ValueError("Unexpected Samba listener; refusing unrestricted SMB") from None
            if not address.is_loopback:
                found.add(str(address))
        if found != expected:
            raise ValueError("Samba did not bind only to the selected addresses")

    def start(self, policy):
        """Select a trusted network, install guards first, then activate the session."""
        if self.journal.exists() or self.marker.exists() or self.active("smbd.service"):
            raise ValueError("An existing Samba session must be stopped before automatic start")
        if self.include.exists() or self.include.is_symlink() or self.idle.exists() or self.active("samba-idle.timer"):
            raise ValueError("Stale or unrelated Samba runtime state; review before starting")
        if not self.read("ufw", "status").startswith("Status: active"):
            raise ValueError("Automatic Samba networking requires active UFW")
        devices, links = self.devices(), self.links()
        selected = select_network(policy, devices, links, self.capable)
        if selected["mode"] == "ap":
            check_overlap(ipaddress.ip_network(policy["ap_network"]), links, json.loads(self.read("ip", "-j", "-4", "route", "show", "table", "all")))
        identity = uuid.uuid4()
        state = {**selected, "token": identity.hex, "uuid": str(identity),
                 "table": "pyinfra_samba_" + identity.hex, "dhcp": "pyinfra-samba-dhcp-" + identity.hex + ".service",
                 "ssid": policy["ap_ssid"], "timeout": policy["idle_timeout"], "service": False, "timer": False,
                 "include": False, "ready": False}
        if ("inet", state["table"]) in self.tables():
            raise ValueError("Samba session firewall table already exists")
        self.save(state)
        try:
            self.command("nft", "-f", "-", data=nft_rules(state))
            self.add_firewall(state)
            if state["mode"] == "ap":
                self.activate_ap(state, policy)
            else:
                current = trusted_bindings(local_addresses(self.links(), state["interface"]),
                                           [ipaddress.ip_network(net) for net in policy["allowed_networks"]])
                if current != state["bindings"]:
                    raise ValueError("LAN changed during Samba startup; retry")
            safe_directory(self.include.parent, 0o755)
            state["include"] = True
            self.save(state)
            addresses = sorted({address for address, _ in state["bindings"]})
            write_new(self.include, "# Managed by pyinfra-toolkit Samba session\ninterfaces = lo " + " ".join(addresses) + "\n", 0o644)
            actual = self.read("testparm", "-s", "--parameter-name=interfaces", "/etc/samba/smb.conf").split()
            if set(actual) != {"lo", *addresses}:
                raise ValueError("Samba runtime interface configuration was not loaded; redeploy")
            state["service"] = True
            self.save(state)
            self.command("systemctl", "unmask", "--quiet", "smbd.service")
            self.command("systemctl", "disable", "smbd.service")
            self.command("systemctl", "start", "smbd.service")
            self.verify_sockets(state)
            write_new(self.marker, "")
            if state["timeout"]:
                write_new(self.idle, f"0 {int(time.time())}\n")
                state["timer"] = True
                self.save(state)
                self.command("systemctl", "start", "samba-idle.timer")
            state["ready"] = True
            self.save(state)
        except (OSError, ValueError, KeyError, TypeError):
            self.stop()
            raise

    def remove_ap(self, state):
        """Stop the unique DHCP unit and remove only the recorded volatile profile."""
        unit = state["dhcp"]
        loaded = self.command("systemctl", "show", "-p", "LoadState", "--value", unit, allowed=(0, 1)).stdout.strip()
        if loaded != "not-found":
            self.command("systemctl", "stop", unit)
        profile = self.profile(state)
        if profile.exists():
            if state["uuid"] in self.read("nmcli", "-g", "UUID", "connection", "show").splitlines():
                self.command("nmcli", "connection", "delete", "uuid", state["uuid"])
            profile.unlink(missing_ok=True)

    def stop(self):
        """Attempt all independent cleanup, retain guard and journal on any failure."""
        state = self.state()
        if state is None:
            return
        errors = []

        def attempt(action, label):
            try:
                action()
            except (OSError, ValueError, KeyError, TypeError):
                errors.append(label)

        if state["timer"]:
            attempt(lambda: self.command("systemctl", "stop", "samba-idle.timer"), "idle timer")
        if state["service"]:
            attempt(lambda: self.command("systemctl", "stop", "smbd.service"), "Samba stop")
            attempt(lambda: self.command("systemctl", "mask", "smbd.service"), "Samba mask")
        attempt(lambda: self.remove_firewall(state), "runtime UFW rules")
        if state["mode"] == "ap":
            attempt(lambda: self.remove_ap(state), "hotspot/DHCP")
        if state["include"]:
            attempt(lambda: self.include.unlink(missing_ok=True), "Samba runtime include")
        if errors:
            raise ValueError("Samba cleanup incomplete: " + ", ".join(errors) + "; retry samba-stop (guard retained)")
        if ("inet", state["table"]) in self.tables():
            self.command("nft", "delete", "table", "inet", state["table"])
        if state["service"]:
            self.marker.unlink(missing_ok=True)
        if state["timer"]:
            self.idle.unlink(missing_ok=True)
        self.journal.unlink()

    def counter(self):
        """Return the active session's allowed SMB byte count without changing state."""
        state = self.state()
        if state is None or not state["ready"]:
            return None
        values = json.loads(self.read("nft", "-j", "list", "counter", "inet", state["table"], "smb_traffic"))["nftables"]
        return next(item["counter"]["bytes"] for item in values if "counter" in item)

    def show(self, reveal=False):
        """Print connection details only to the invoking caller, never the service journal."""
        state = self.state()
        if not state or not state["ready"] or not self.active("smbd.service"):
            raise ValueError("No complete automatic Samba session; run samba-stop before retrying")
        if ("inet", state["table"]) not in self.tables() or not all(self.rule_present(exe, rule) for exe, rule in firewall_rules(state)):
            raise ValueError("Session firewall changed; stop and restart Samba")
        self.verify_sockets(state)
        if state["mode"] == "ap":
            print(f'Wi-Fi: {state["ssid"]}')
            if reveal:
                parser = configparser.ConfigParser(interpolation=None)
                parser.read(self.profile(state), encoding="utf-8")
                print("Wi-Fi password: " + parser["wifi-security"]["psk"])
            else:
                print("Run samba-start in a terminal to display the generated Wi-Fi password.")
        for address in sorted({address for address, _ in state["bindings"]}):
            host = f"[{address}]" if ":" in address else address
            print(f"Upload: smb://{host}/Upload\nDownload: smb://{host}/Download")


def main():
    """Root-only runtime operations; deployment never invokes this entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "show", "counter"))
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(1, "Samba session management requires root\n")
    os.umask(0o077)
    session = Session()
    try:
        safe_directory(session.runtime, 0o700)
        with os.fdopen(os.open(session.runtime / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "start":
                policy = json.loads(Path("/etc/samba/pyinfra-network.json").read_text(encoding="utf-8"))
                if policy["network_mode"] != "auto":
                    raise ValueError("Automatic Samba networking is not configured")
                session.start(policy)
            elif args.action == "stop":
                session.stop()
            elif args.action == "show":
                session.show(sys.stdout.isatty())
            else:
                count = session.counter()
                if count is not None:
                    print(count)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, IndexError) as error:
        # All ValueErrors here have controlled diagnostics; never echo raw OS/JSON or profile values.
        message = str(error) if type(error) is ValueError else "Cannot safely complete Samba session operation"
        parser.exit(1, message + "\n")


if __name__ == "__main__":
    main()
