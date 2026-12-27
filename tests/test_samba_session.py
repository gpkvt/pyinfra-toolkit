"""Verify Samba automatic network selection and ownership on a strict synthetic host."""

import configparser
import ipaddress
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from helpers import samba_session as network


LAN_UUID = "11111111-1111-4111-8111-111111111111"
UNRELATED_UUID = "22222222-2222-4222-8222-222222222222"


def policy(**config):
    return network.settings(config, ["192.168.4.0/24", "fd00:4::/64"], config.get("idle_timeout", 60), config.get("interface", "lo"))


def link(interface, address, prefix, carrier=True):
    return {"ifname": interface, "flags": ["UP", "LOWER_UP"] if carrier else ["UP"],
            "addr_info": [{"family": "inet6" if ":" in address else "inet", "scope": "global",
                           "local": address, "prefixlen": prefix}]}


class FakeHost:
    """Strictly model only commands used by the session, with independent external state."""

    def __init__(self, root, lan=False):
        self.root = root
        self.lan = lan
        self.calls = []
        self.failure = None
        self.state = {"profile": None, "uuid": None, "ap_active": False, "busy": False,
                      "busy_after_load": False, "routes": [], "lan_uuid": LAN_UUID,
                      "units": set(), "guard": None, "rules": {("iptables", "unrelated")},
                      "masked": True, "wrong_listener": False, "firewall": True}

    def response(self, output="", code=0, allowed=(0,)):
        assert code in allowed
        return SimpleNamespace(stdout=output, returncode=code)

    def _nmcli_device(self, args):
        if args == ("-t", "--escape", "no", "-f", "DEVICE,TYPE,STATE", "device", "status"):
            eth = "connected" if self.lan else "disconnected"
            wifi = "connected" if self.state["ap_active"] else "connecting" if self.state["busy"] else "disconnected"
            return self.response(f"eth0:ethernet:{eth}\nwlan0:wifi:{wifi}\nwg0:wireguard:connected\n")
        if args == ("-g", "WIFI-PROPERTIES.AP", "device", "show", "wlan0"):
            return self.response("yes\n")
        raise AssertionError(f"Unexpected NetworkManager device command: {args}")

    def _nmcli_connection_query(self, args):
        state = self.state
        if args == ("-t", "--escape", "no", "-f", "UUID,DEVICE", "connection", "show", "--active"):
            lines = [f"{UNRELATED_UUID}:wg0"]
            if self.lan:
                lines.append(f'{state["lan_uuid"]}:eth0')
            if state["ap_active"]:
                lines.append(f'{state["uuid"]}:wlan0')
            return self.response("\n".join(lines))
        if args == ("-t", "--escape", "no", "-f", "UUID,FILENAME", "connection", "show"):
            return self.response(f'{state["uuid"]}:{state["profile"]}\n')
        if args == ("-g", "UUID", "connection", "show"):
            return self.response(UNRELATED_UUID + ("\n" + state["uuid"] if state["profile"] else ""))
        raise AssertionError(f"Unexpected NetworkManager query: {args}")

    def _nmcli_connection_lifecycle(self, args):
        state = self.state
        if args[:2] == ("connection", "load"):
            profile = Path(args[2])
            assert len(args) == 3 and profile.is_file()
            assert profile.stat().st_mode & 0o777 == 0o600
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(profile, encoding="utf-8")
            state["profile"] = profile
            state["uuid"] = parser["connection"]["uuid"]
            assert parser["connection"]["autoconnect"] == "false"
            assert parser["wifi"]["mode"] == "ap" and parser["wifi"]["ap-isolation"] == "1"
            assert parser["wifi-security"]["key-mgmt"] == "wpa-psk"
            assert parser["ipv4"]["method"] == "manual" and parser["ipv6"]["method"] == "disabled"
            if state["busy_after_load"]:
                state["busy"] = True
            return self.response()
        if args == ("--wait", "25", "connection", "up", "uuid", state["uuid"], "ifname", "wlan0"):
            assert state["profile"] and state["guard"] and len(state["rules"]) == 3
            assert not state["busy"]
            state["ap_active"] = True
            return self.response()
        if args == ("--wait", "10", "connection", "down", "uuid", state["uuid"]):
            assert state["ap_active"]
            state["ap_active"] = False
            return self.response()
        if args == ("connection", "delete", "uuid", state["uuid"]):
            assert state["profile"] and not state["ap_active"]
            state["profile"].unlink(missing_ok=True)
            state["profile"] = None
            return self.response()
        raise AssertionError(f"Unexpected NetworkManager lifecycle command: {args}")

    def nmcli(self, args):
        if "connection" not in args:
            return self._nmcli_device(args)
        if "show" in args:
            return self._nmcli_connection_query(args)
        return self._nmcli_connection_lifecycle(args)

    def systemctl(self, args, allowed):
        state = self.state
        if args[:2] == ("is-active", "--quiet") and len(args) == 3:
            result = self.response(code=0 if args[2] in state["units"] else 3, allowed=allowed)
        elif args[:4] == ("show", "-p", "LoadState", "--value") and len(args) == 5:
            assert args[4].startswith("pyinfra-samba-dhcp-")
            result = self.response("loaded" if args[4] in state["units"] else "not-found")
        elif args == ("unmask", "--quiet", "smbd.service"):
            state["masked"] = False
            result = self.response()
        elif args == ("disable", "smbd.service"):
            assert not state["masked"]
            result = self.response()
        elif args == ("mask", "smbd.service"):
            state["masked"] = True
            result = self.response()
        elif args[0] == "start" and args[1] in ("smbd.service", "samba-idle.timer"):
            assert state["guard"] and not state["masked"]
            state["units"].add(args[1])
            result = self.response()
        elif args[0] == "stop" and (args[1] in ("smbd.service", "samba-idle.timer") or args[1].startswith("pyinfra-samba-dhcp-")):
            state["units"].discard(args[1])
            result = self.response()
        else:
            raise AssertionError(f"Unexpected systemd command: {args}")
        return result

    def packet_filter(self, exe, args, allowed):
        """Apply one strict packet-filter command and return its result."""
        assert args[0] == "-w"
        state = self.state
        if args in (("-w", "-S"), ("-w", "-S", network.CHAIN)):
            return self.response(f"-N {network.CHAIN}\n")
        if args[1] not in ("-C", "-A", "-D") or args[2] != network.CHAIN:
            raise AssertionError(f"Unexpected packet-filter command: {exe} {args}")
        rule = (exe, *args[3:])
        if not any(part.startswith("pyinfra-samba-") for part in rule):
            raise AssertionError(f"Unexpected packet-filter rule: {rule}")
        if args[1] == "-C":
            return self.response(code=0 if rule in state["rules"] else 1, allowed=allowed)
        if args[1] == "-A":
            assert state["guard"]
            state["rules"].add(rule)
        else:
            state["rules"].remove(rule)
        return self.response()

    def nft(self, args, data):
        state = self.state
        if args == ("-j", "list", "tables"):
            tables = [{"table": {"family": "inet", "name": "unrelated"}}]
            if state["guard"]:
                tables.append({"table": {"family": "inet", "name": state["guard"]}})
            result = self.response(json.dumps({"nftables": tables}))
        elif args == ("-f", "-"):
            assert data and not state["guard"]
            state["guard"] = data.splitlines()[0].split()[2]
            assert 'tcp dport 445 drop' in data
            result = self.response()
        elif args == ("delete", "table", "inet", state["guard"]):
            state["guard"] = None
            result = self.response()
        elif args == ("-j", "list", "counter", "inet", state["guard"], "smb_traffic"):
            result = self.response(json.dumps({"nftables": [{"counter": {"bytes": 42}}]}))
        else:
            raise AssertionError(f"Unexpected nft command: {args}")
        return result

    def _dispatch_executable(self, exe, rest, data, allowed):
        if exe == "nmcli":
            return self.nmcli(rest)
        if exe == "systemctl":
            return self.systemctl(rest, allowed)
        if exe in ("iptables", "ip6tables"):
            return self.packet_filter(exe, rest, allowed)
        if exe == "nft":
            return self.nft(rest, data)
        return None

    def _dispatch_system_command(self, args):
        result = None
        if args == ("ufw", "status"):
            result = self.response("Status: active\n" if self.state["firewall"] else "Status: inactive\n")
        elif args == ("ip", "-j", "address", "show"):
            links = [link("eth0", "192.168.4.10", 24)] if self.lan else []
            if self.state["ap_active"]:
                links.append(link("wlan0", "10.77.0.1", 24, carrier=False))
            result = self.response(json.dumps(links))
        elif args == ("ip", "-j", "-4", "route", "show", "table", "all"):
            result = self.response(json.dumps(self.state["routes"]))
        elif args and args[0] == "systemd-run":
            assert self.state["ap_active"] and self.state["guard"]
            assert "--port=0" in args and "--interface=wlan0" in args and "--conf-file=/dev/null" in args
            assert "--dhcp-option=3" in args and "--dhcp-option=6" in args
            unit = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--unit="))
            self.state["units"].add(unit)
            result = self.response()
        elif args == ("testparm", "-s", "--parameter-name=interfaces", "/etc/samba/smb.conf"):
            contents = (self.root / "run/samba/pyinfra-session.conf").read_text(encoding="utf-8")
            result = self.response(contents.split("interfaces = ", 1)[1])
        elif args == ("ss", "-H", "-ltn", "sport", "=", ":445"):
            address = ("0.0.0.0" if self.state["wrong_listener"] else
                       "192.168.4.10" if self.lan else "10.77.0.1")
            result = self.response(f"LISTEN 0 50 127.0.0.1:445 0.0.0.0:*\nLISTEN 0 50 {address}:445 0.0.0.0:*\n")
        return result

    def __call__(self, *args, data=None, allowed=(0,)):
        self.calls.append((args, data))
        if self.failure and args[:len(self.failure)] == self.failure:
            raise network.SessionError("Synthetic command failure")
        exe, rest = args[0], args[1:]
        result = self._dispatch_executable(exe, rest, data, allowed)
        if result is None:
            result = self._dispatch_system_command(args)
        if result is None:
            raise AssertionError(f"Unexpected command: {args}")
        return result



def test_fake_host_routes_networkmanager_connection_queries():
    host = FakeHost(Path("/tmp/unused"))
    result = host("nmcli", "-t", "--escape", "no", "-f", "UUID,DEVICE", "connection", "show", "--active")
    assert result.stdout == f"{UNRELATED_UUID}:wg0"


def make_session(tmp_path, lan=False):
    host = FakeHost(tmp_path, lan)
    session = network.Session(tmp_path, host)
    network.safe_directory(session.runtime, 0o700)
    return session, host


def assert_clean(session, host):
    """No session resources or unrelated side effects survive cleanup."""
    assert not session.journal.exists() and not session.marker.exists()
    assert not session.idle.exists() and not session.include.exists()
    assert not host.state["ap_active"] and host.state["profile"] is None
    assert host.state["guard"] is None and not host.state["units"]
    assert host.state["rules"] == {("iptables", "unrelated")}
    assert host.state["masked"]
    assert not list((session.root / "run/NetworkManager/system-connections").glob("*.nmconnection"))


def test_select_trusted_lan_before_ap_and_intersect_prefixes():
    devices = network.parse_devices("eth0:ethernet:connected\nwlan0:wifi:connected\nwg0:wireguard:connected\n")
    links = [link("eth0", "192.168.4.10", 25), link("wlan0", "192.168.4.20", 24),
             link("wlan0", "fd00:4::10", 64)]
    selected = network.select_network(policy(interface="wlan0"), devices, links,
                                      lambda _: pytest.fail("No AP capability query on LAN"))
    assert selected == {"mode": "lan", "interface": "wlan0",
                        "bindings": [("192.168.4.20", "192.168.4.0/24"), ("fd00:4::10", "fd00:4::/64")]}
    assert network.select_network(policy(interface="eth0"), devices, links, lambda _: False)["bindings"] == [
        ("192.168.4.10", "192.168.4.0/25")]


@pytest.mark.parametrize("config", [
    {"network_mode": "unknown"}, {"ap_network": "8.8.8.0/24"}, {"ap_network": "10.77.0.0/16"},
    {"ap_network": "10.77.0.1/24"}, {"ap_ssid": "name\n[connection]"}, {"ap_interface": "wlan0;bad"},
])
def test_invalid_network_settings(config):
    with pytest.raises(ValueError, match="samba"):
        policy(**config)


def test_lan_session_never_touches_network_profiles(tmp_path, capsys):
    session, host = make_session(tmp_path, lan=True)
    session.start(policy())
    journal = json.loads(session.journal.read_text(encoding="utf-8"))
    assert journal["mode"] == "lan" and journal["bindings"] == [["192.168.4.10", "192.168.4.0/24"]]
    assert session.counter() == (42, 60)
    before = len(host.calls)
    session.show()
    assert "smb://192.168.4.10/Upload" in capsys.readouterr().out
    assert not any(args[:2] in (("nmcli", "connection"), ("nmcli", "--wait")) or args[0] == "systemd-run"
                   for args, _ in host.calls)
    assert all("-A" not in args and "-D" not in args for args, _ in host.calls[before:])
    with pytest.raises(ValueError, match="existing Samba"):
        session.start(policy())
    session.stop()
    assert_clean(session, host)
    before = list(host.calls)
    session.stop()
    assert host.calls == before


def test_ap_session_is_local_only_and_password_is_explicit(tmp_path, monkeypatch, capsys):
    session, host = make_session(tmp_path)
    secret = "FixturePassword_12345678"
    assert len(secret) == 24
    monkeypatch.setattr(network.secrets, "token_urlsafe", lambda _: secret)
    session.start(policy(idle_timeout=0))
    journal = json.loads(session.journal.read_text(encoding="utf-8"))
    assert journal["mode"] == "ap" and journal["bindings"] == [["10.77.0.1", "10.77.0.0/24"]]
    assert secret not in session.journal.read_text(encoding="utf-8")
    assert host.state["ap_active"] and "samba-idle.timer" in host.state["units"]
    guard = next(data for args, data in host.calls if args == ("nft", "-f", "-"))
    assert 'iifname "wlan0" ip saddr 10.77.0.0/24 ip daddr 10.77.0.1 tcp dport 445' in guard
    assert 'iifname "wlan0" drop' in guard and 'oifname "wlan0" drop' in guard
    assert "udp sport 68 udp dport 67 accept" in guard
    session.show()
    captured = capsys.readouterr()
    assert "Samba-Dropbox" in captured.out and "smb://10.77.0.1/Upload" in captured.out
    assert secret not in captured.out + captured.err
    session.show(reveal=True)
    assert secret in capsys.readouterr().out
    assert secret not in repr(host.calls)
    assert session.counter() == (42, 0)
    session.stop()
    assert_clean(session, host)


@pytest.mark.parametrize("failure", [
    ("nft", "-f", "-"), ("nmcli", "connection", "load"), ("nmcli", "--wait", "25"),
    ("systemd-run",), ("testparm",), ("systemctl", "start", "smbd.service"),
    ("systemctl", "start", "samba-idle.timer"),
])
def test_failed_start_rolls_back_owned_resources(tmp_path, failure):
    session, host = make_session(tmp_path)
    host.failure = failure
    with pytest.raises(ValueError, match="Synthetic"):
        session.start(policy())
    assert_clean(session, host)


def test_adapter_becoming_busy_does_not_disconnect_it(tmp_path):
    session, host = make_session(tmp_path)
    host.state["busy_after_load"] = True
    with pytest.raises(ValueError, match="became busy"):
        session.start(policy())
    assert host.state["busy"]
    assert not any(args[:3] == ("nmcli", "--wait", "25") or args[:3] == ("nmcli", "--wait", "10")
                   for args, _ in host.calls)
    assert_clean(session, host)


def test_overlapping_subnet_or_inactive_firewall_never_creates_ap(tmp_path):
    session, host = make_session(tmp_path)
    host.state["routes"] = [{"dst": "10.0.0.0/8"}]
    with pytest.raises(ValueError, match="overlaps"):
        session.start(policy())
    host.state["routes"] = []
    host.state["firewall"] = False
    with pytest.raises(ValueError, match="active UFW"):
        session.start(policy())
    assert_clean(session, host)
    assert not any(args == ("nft", "-f", "-") for args, _ in host.calls)


def test_untrusted_or_connecting_lan_is_not_repurposed():
    devices = {"eth0": ("ethernet", "connected"), "wlan0": ("wifi", "disconnected")}
    with pytest.raises(ValueError, match="no trusted LAN"):
        network.select_network(policy(), devices, [link("eth0", "192.168.9.4", 24)], lambda _: True)
    devices["eth0"] = ("ethernet", "connecting")
    with pytest.raises(ValueError, match="no trusted LAN"):
        network.select_network(policy(), devices, [link("eth0", "192.168.4.10", 24)], lambda _: True)
    devices["eth0"] = ("ethernet", "disconnected")
    with pytest.raises(ValueError, match="No disconnected AP-capable"):
        network.select_network(policy(), devices, [], lambda _: False)


def test_monitor_detects_network_and_firewall_changes(tmp_path):
    session, host = make_session(tmp_path, lan=True)
    session.start(policy())
    host.state["lan_uuid"] = UNRELATED_UUID
    with pytest.raises(ValueError, match="network changed"):
        session.counter()
    host.state["lan_uuid"] = LAN_UUID
    host.state["rules"] = {("iptables", "unrelated")}
    with pytest.raises(ValueError, match="firewall changed"):
        session.counter()
    session.stop()
    assert_clean(session, host)


def test_cleanup_failure_retains_guard_for_retry(tmp_path):
    session, host = make_session(tmp_path)
    session.start(policy())
    host.failure = ("nmcli", "--wait", "10")
    with pytest.raises(ValueError, match="cleanup incomplete"):
        session.stop()
    assert session.journal.exists() and host.state["guard"] and host.state["ap_active"]
    assert host.state["rules"] == {("iptables", "unrelated")}
    assert not host.state["units"] and host.state["masked"]
    host.failure = None
    session.stop()
    assert_clean(session, host)


def test_ap_address_collision_checks_existing_link_even_without_carrier():
    with pytest.raises(ValueError, match="existing address"):
        network.check_overlap(ipaddress.ip_network("10.77.0.0/24"),
                              [link("wg0", "10.77.0.20", 24, carrier=False)], [])


@pytest.mark.parametrize(("config", "interface"), [
    ({"network_mode": "automatic"}, "eth0"),
    ({"ap_ssid": "unsafe\nname"}, "eth0"),
    ({"ap_ssid": "trailing "}, "eth0"),
    ({"ap_interface": "lo"}, "eth0"),
    ({"ap_interface": "bad;name"}, "eth0"),
    ({"ap_network": "not-a-network"}, "eth0"),
    ({"ap_network": "8.8.8.0/24"}, "eth0"),
    ({"ap_network": "10.77.0.0/23"}, "eth0"),
    ({}, "bad/name"),
])
def test_policy_rejects_invalid_network_and_adapter_settings(config, interface):
    with pytest.raises(network.SessionError):
        network.settings(config, ["192.168.4.0/24"], 60, interface)


def test_policy_fixed_mode_package_selection_is_minimal():
    fixed_without_monitor = policy(network_mode="fixed", idle_timeout=0)
    fixed_with_monitor = policy(network_mode="fixed", idle_timeout=60)
    automatic = policy()
    assert network.packages(fixed_without_monitor) == ["samba", "smbclient"]
    assert network.packages(fixed_with_monitor) == ["samba", "smbclient", "nftables"]
    assert network.packages(automatic) == ["samba", "smbclient", "nftables", "iptables", "iproute2",
                                           "dnsmasq-base", "python3"]


@pytest.mark.parametrize("failure", [OSError("missing executable"), network.subprocess.TimeoutExpired("nmcli", 35)])
def test_execute_hides_command_failure_details(monkeypatch, failure):
    monkeypatch.setattr(network.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(failure))
    with pytest.raises(network.SessionError, match="nmcli could not be executed"):
        network.execute("nmcli", "status")


def test_execute_rejects_unexpected_exit_code_and_allows_explicit_codes(monkeypatch):
    monkeypatch.setattr(network.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=3, stdout=""))
    with pytest.raises(network.SessionError, match="exit 3"):
        network.execute("systemctl", "is-active", "missing.service")
    assert network.execute("systemctl", "is-active", "missing.service", allowed=(0, 3)).returncode == 3


@pytest.mark.parametrize("response", ["malformed", "bad/name:wifi:disconnected", "wlan0:wifi:down\nwlan0:wifi:up"])
def test_parse_devices_rejects_malformed_or_ambiguous_physical_devices(response):
    with pytest.raises(network.SessionError):
        network.parse_devices(response)


def test_parse_devices_ignores_virtual_interfaces_and_accepts_empty_state():
    assert not network.parse_devices("wg0:wireguard:connected\nbr0:bridge:connected\n")
    assert not network.parse_devices("")


def test_local_addresses_filters_unusable_or_unrelated_links():
    links = [
        link("eth0", "192.168.4.10", 24, carrier=False),
        {"ifname": "eth0", "flags": ["UP", "LOWER_UP"], "addr_info": [
            {"family": "inet", "scope": "host", "local": "127.0.0.1", "prefixlen": 8},
            {"family": "inet", "scope": "global", "tentative": True, "local": "192.168.4.11", "prefixlen": 24},
            {"family": "inet", "scope": "global", "dadfailed": True, "local": "192.168.4.12", "prefixlen": 24},
            {"family": "inet", "scope": "global", "local": "169.254.1.1", "prefixlen": 16},
            {"family": "inet", "scope": "global", "local": "192.168.4.13", "prefixlen": 24},
        ]},
        link("wlan0", "192.168.4.20", 24),
    ]
    assert network.local_addresses(links, "eth0") == [ipaddress.ip_interface("192.168.4.13/24")]
    assert network.local_addresses(links, "eth0", require_carrier=False) == [
        ipaddress.ip_interface("192.168.4.10/24"), ipaddress.ip_interface("192.168.4.13/24")]


def test_trusted_bindings_intersects_allowed_networks_and_address_families():
    addresses = [ipaddress.ip_interface("192.168.4.10/24"), ipaddress.ip_interface("8.8.8.8/24"),
                 ipaddress.ip_interface("fd00:4::10/64")]
    allowed = [ipaddress.ip_network("192.168.4.0/25"), ipaddress.ip_network("fd00:4::/64")]
    assert network.trusted_bindings(addresses, allowed) == [
        ("192.168.4.10", "192.168.4.0/25"), ("fd00:4::10", "fd00:4::/64")]


def test_select_network_uses_only_disconnected_selected_wifi_for_ap():
    selected_policy = policy(ap_interface="wlan0")
    devices = {"eth0": ("ethernet", "disconnected"), "wlan0": ("wifi", "disconnected"),
               "wlan1": ("wifi", "disconnected")}
    calls = []
    selected = network.select_network(selected_policy, devices, [], lambda name: calls.append(name) or name == "wlan0")
    assert selected == {"mode": "ap", "interface": "wlan0", "bindings": [("10.77.0.1", "10.77.0.0/24")]}
    assert calls == ["wlan0"]


def test_select_network_refuses_busy_physical_adapter_without_trusted_binding():
    devices = {"eth0": ("ethernet", "connected"), "wlan0": ("wifi", "disconnected")}
    with pytest.raises(network.SessionError, match="connected or busy"):
        network.select_network(policy(), devices, [], lambda _name: pytest.fail("Must not start AP"))


def test_safe_directory_rejects_symlink_ancestor_and_writable_directory(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    link_path = tmp_path / "link"
    link_path.symlink_to(target, target_is_directory=True)
    with pytest.raises(network.SessionError, match="ancestor"):
        network.safe_directory(link_path / "child", 0o700)
    unsafe = tmp_path / "unsafe"
    unsafe.mkdir()
    unsafe.chmod(0o777)
    with pytest.raises(network.SessionError, match="Unsafe Samba runtime directory"):
        network.safe_directory(unsafe, 0o700)


def test_safe_directory_creates_private_directory_and_write_new_is_exclusive(tmp_path):
    directory = tmp_path / "runtime"
    network.safe_directory(directory, 0o700)
    assert directory.stat().st_mode & 0o777 == 0o700
    target = directory / "state"
    network.write_new(target, "synthetic-state")
    assert target.read_text(encoding="utf-8") == "synthetic-state"
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        network.write_new(target, "replacement")
    assert target.read_text(encoding="utf-8") == "synthetic-state"


def test_active_uuid_rejects_ambiguous_device_mapping(tmp_path):
    calls = []

    def command(*args, **_kwargs):
        calls.append(args)
        return SimpleNamespace(stdout=f"{LAN_UUID}:eth0\\n{UNRELATED_UUID}:eth0\\n")

    session = network.Session(tmp_path, command)
    with pytest.raises(network.SessionError, match="Ambiguous active network"):
        getattr(session, "_active_uuid")("eth0")
    assert calls == [("nmcli", "-t", "--escape", "no", "-f", "UUID,DEVICE", "connection", "show", "--active")]


def test_stop_tolerates_ufw_reload_that_removed_owned_chain(tmp_path):
    calls = []

    def command(*args, **_kwargs):
        calls.append(args)
        if args == ("iptables", "-w", "-S"):
            return SimpleNamespace(stdout="-N unrelated\\n", returncode=0)
        if args == ("nft", "-j", "list", "tables"):
            return SimpleNamespace(stdout=json.dumps({"nftables": []}), returncode=0)
        raise AssertionError(f"Unexpected cleanup command: {args}")

    session = network.Session(tmp_path, command)
    network.safe_directory(session.runtime, 0o700)
    state = {"timer": False, "service": False, "mode": "lan", "interface": "eth0",
             "bindings": [("192.168.4.10", "192.168.4.0/24")], "token": "a" * 32,
             "dhcp_started": False, "profile": False, "include": False, "table": "owned"}
    session.journal.write_text(json.dumps(state), encoding="utf-8")
    session.stop()
    assert not session.journal.exists()
    assert calls == [("iptables", "-w", "-S"), ("nft", "-j", "list", "tables")]


class StubCliSession:
    """Isolate the root-only CLI dispatch from the host runtime."""

    def __init__(self, runtime):
        self.runtime = runtime
        self.calls = []
        self.counter_result = (42, 60)
        self.failure = None

    def start(self, policy):
        self.calls.append(("start", policy))
        if self.failure:
            raise self.failure

    def stop(self):
        self.calls.append(("stop",))
        if self.failure:
            raise self.failure

    def recover(self):
        self.calls.append(("recover",))

    def show(self, reveal=False):
        self.calls.append(("show", reveal))

    def counter(self):
        self.calls.append(("counter",))
        return self.counter_result


def run_cli(monkeypatch, tmp_path, action, session, extra=()):
    monkeypatch.setattr(network.os, "geteuid", lambda: 0)
    monkeypatch.setattr(network.os, "umask", lambda _mask: 0)
    assert session.runtime.is_relative_to(tmp_path)
    monkeypatch.setattr(network, "Session", lambda: session)
    monkeypatch.setattr(network, "safe_directory",
                        lambda path, mode: (path.mkdir(parents=True, exist_ok=True),
                                            path.chmod(mode)))
    monkeypatch.setattr(network.fcntl, "flock", lambda *_args: None)
    monkeypatch.setattr(sys, "argv", ["samba-session", action, *extra])
    network.main()


def test_cli_requires_root_before_opening_runtime(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(network.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(sys, "argv", ["samba-session", "stop"])
    with pytest.raises(SystemExit) as error:
        network.main()
    assert error.value.code == 1
    assert "requires root" in capsys.readouterr().err


@pytest.mark.parametrize(("action", "expected"), [
    ("stop", [("stop",)]),
    ("recover", [("recover",)]),
    ("show", [("show", False)]),
    ("counter", [("counter",)]),
])
def test_cli_dispatches_root_only_actions_under_private_runtime(tmp_path, monkeypatch, action, expected, capsys):
    session = StubCliSession(tmp_path / "run" / "pyinfra-samba")
    run_cli(monkeypatch, tmp_path, action, session)
    assert session.calls == expected
    assert (session.runtime / "lock").stat().st_mode & 0o777 == 0o600
    if action == "counter":
        assert capsys.readouterr().out == "42 60\\n"


def test_cli_show_password_is_only_forwarded_when_explicit(tmp_path, monkeypatch):
    session = StubCliSession(tmp_path / "run" / "pyinfra-samba")
    run_cli(monkeypatch, tmp_path, "show", session, ("--show-password",))
    assert session.calls == [("show", True)]


def test_cli_start_refuses_fixed_mode_policy_before_start(tmp_path, monkeypatch, capsys):
    session = StubCliSession(tmp_path / "run" / "pyinfra-samba")
    original = Path.read_text

    def read_policy(path, *args, **kwargs):
        if path == Path("/etc/samba/pyinfra-network.json"):
            return json.dumps({"network_mode": "fixed"})
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_policy)
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, tmp_path, "start", session)
    assert error.value.code == 1
    assert "not configured" in capsys.readouterr().err
    assert session.calls == []


def test_cli_start_passes_auto_policy_to_session(tmp_path, monkeypatch):
    from pathlib import Path

    session = StubCliSession(tmp_path / "run" / "pyinfra-samba")
    original = Path.read_text

    def read_policy(path, *args, **kwargs):
        if path == Path("/etc/samba/pyinfra-network.json"):
            return json.dumps({"network_mode": "auto", "ap_ssid": "Fixture"})
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_policy)
    run_cli(monkeypatch, tmp_path, "start", session)
    assert session.calls == [("start", {"network_mode": "auto", "ap_ssid": "Fixture"})]


def test_cli_hides_unexpected_exception_details(tmp_path, monkeypatch, capsys):
    session = StubCliSession(tmp_path / "run" / "pyinfra-samba")
    session.failure = ValueError("SYNTHETIC_PRIVATE_DETAIL")
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, tmp_path, "stop", session)
    output = capsys.readouterr().err
    assert error.value.code == 1
    assert "Cannot safely complete" in output
    assert "SYNTHETIC_PRIVATE_DETAIL" not in output
