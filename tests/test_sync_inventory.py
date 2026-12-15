"""Tests for additive inventory synchronization without live system changes."""

import argparse
import runpy
import subprocess

import pytest

from conftest import ROOT
from sync_inventory import assignment, configured, merge_additions, read_command, replace_value, run_sync


def load(name):
    """Load a sync tool without running its CLI."""
    module = runpy.run_path(str(ROOT / f"scripts/sync-{name}.py"))
    if name == "apt":
        module["collect"].__globals__["discover_sources"] = lambda: []
        module["collect"].__globals__["local_distribution_indexes"] = set
    return module


def test_additive_sync_inventory(tmp_path, capsys, monkeypatch):
    """Preview and apply preserve unrelated code and avoid repeat writes."""
    directory = tmp_path / "group_data"
    directory.mkdir()
    inventory = directory / "@local.py"
    source = "other = undefined()\napt_packages = ['old']\n"
    inventory.write_text(source)
    (directory / "workstation.py").write_text("apt_packages = ['shared']\n")
    assert configured(tmp_path, inventory, source, "apt_packages") == [["shared"], ["old"]]
    with pytest.raises(ValueError):
        assignment("apt_packages = get_packages()", "apt_packages")
    with pytest.raises(ValueError):
        assignment("apt_packages = []\napt_packages.append('x')", "apt_packages")
    updated = merge_additions(source, "apt_packages", ["old", "new"])
    assert assignment(updated, "apt_packages")[0] == ["old", "new"]
    assert replace_value(updated, "apt_packages", ["old", "new"]) == updated
    assert merge_additions(updated, "apt_packages", ["new"]) == updated

    def collector(_root, _inventory, original, _args):
        return merge_additions(original, "apt_packages", ["new"])

    args = ["--inventory", str(inventory)]
    run_sync(collector, args)
    assert inventory.read_text() == source
    assert "Preview only" in capsys.readouterr().out
    run_sync(collector, [*args, "--write"])
    assert inventory.read_text() == updated
    before = inventory.stat().st_mtime_ns
    run_sync(collector, [*args, "--write"])
    assert inventory.stat().st_mtime_ns == before
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: subprocess.CompletedProcess([], 0, stdout="ok"))
    assert read_command("test") == "ok"


def test_sync_package_collectors(tmp_path, monkeypatch):
    """Exclude known task packages, baseline packages, Proton apps and runtime refs."""
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    source = "apt_packages = ['old']\nflatpak_packages = ['org.example.Old']\n"
    inventory.write_text(source)
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "example.py").write_text("packages = ['managed']\n")
    apt = load("apt")
    def apt_command(*args):
        if args[0] == "dpkg-query":
            return "base\tno\timportant\n"
        if args[0] == "apt-mark":
            return "base managed old extra"
        assert args[:3] == ("env", "LC_ALL=C", "apt-cache")
        return "extra:\n  Candidate: 1.0\nold:\n  Candidate: 1.0\n"

    monkeypatch.setitem(apt["collect"].__globals__, "read_command", apt_command)
    result = apt["collect"](tmp_path, inventory, source, argparse.Namespace(baseline=[], exclude=[], exclude_file=[], verbose=True))
    assert assignment(result, "apt_packages")[0] == ["old", "extra"]
    assert "managed" in apt["task_packages"](tmp_path)
    flatpak = load("flatpak")
    monkeypatch.setattr(flatpak["os"], "getuid", lambda: 1000)
    monkeypatch.setitem(flatpak["collect"].__globals__, "read_command",
                        lambda *_args: "org.example.Old\norg.example.New\nme.proton.Mail\nruntime/foo\n")
    result = flatpak["collect"](tmp_path, inventory, source, None)
    assert assignment(result, "flatpak_packages")[0] == ["org.example.Old", "org.example.New"]


def test_sync_hosts_and_system(tmp_path, capsys):
    """Read only persistent settings and exclude generated hosts."""
    hosts = load("hosts")
    text = ("127.0.0.1 localhost\n192.0.2.1 managed\n"
            "# BEGIN PYINFRA DOCKER HOSTS\n192.0.2.2 docker\n# END PYINFRA DOCKER HOSTS\n"
            "192.0.2.3 manual\n")
    assert hosts["parse_hosts"](text, {"192.0.2.1"}) == {"192.0.2.3": ["manual"]}
    with pytest.raises(ValueError):
        hosts["parse_hosts"]("# BEGIN PYINFRA DOCKER HOSTS\n", set())
    path = tmp_path / "hosts"
    path.write_text(text)
    inventory = tmp_path / "@local.py"
    source = "hostnames = {'192.0.2.1': ['managed']}\n"
    inventory.write_text(source)
    result = hosts["collect"](tmp_path, inventory, source, argparse.Namespace(hosts_file=path))
    assert assignment(result, "hostnames")[0]["192.0.2.3"] == ["manual"]
    output = capsys.readouterr().out
    assert "Hosts: 1 address mappings to import." in output
    assert "192.0.2.1" not in output and "192.0.2.2" not in output
    assert hosts["collect"](tmp_path, inventory, result, argparse.Namespace(hosts_file=path)) == result
    assert "Hosts: 0 address mappings to import." in capsys.readouterr().out
    system = load("system")
    (tmp_path / "hostname").write_text("workstation\n")
    defaults = tmp_path / "default"
    defaults.mkdir()
    (defaults / "keyboard").write_text('XKBLAYOUT="de"\nXKBVARIANT=""\n')
    sysctl = tmp_path / "custom.conf"
    sysctl.write_text("vm.swappiness=10\n")
    result = system["collect"](tmp_path, inventory, source,
                               argparse.Namespace(etc=tmp_path, sysctl_file=[sysctl]))
    assert assignment(result, "hostname")[0] == "workstation"
    assert assignment(result, "keyboard")[0]["layout"] == "de"
    assert assignment(result, "sysctl")[0] == {"vm.swappiness": 10}


def test_sync_cron_and_ssh_parsers(tmp_path, monkeypatch):
    """Do not import arbitrary cron commands or generated SSH baseline settings."""
    cron = load("cron")
    text = "0 1 * * * /usr/bin/true\n0 2 * * * /usr/bin/other --token=secret\n"
    jobs = cron["parse_jobs"](text, {"/usr/bin/true"}, set())
    assert len(jobs) == 1
    assert jobs[0]["hour"] == "1"
    assert not cron["parse_jobs"](text, {"/usr/bin/true"}, {"/usr/bin/true"})
    monkeypatch.setattr(cron["subprocess"], "run", lambda *_a, **_kw:
                        subprocess.CompletedProcess([], 0, stdout=text))
    inventory = tmp_path / "@local.py"
    inventory.write_text("")
    result = cron["collect"](tmp_path, inventory, "", argparse.Namespace(include_command=["/usr/bin/true"]))
    assert len(assignment(result, "cron_jobs")[0]) == 1
    ssh = load("ssh")
    config = tmp_path / "config"
    config.write_text("Host *\n ForwardAgent no\nHost example\n HostName example.invalid\n"
                      "Host unsafe\n ProxyCommand arbitrary-command\n")
    assert ssh["parse_hosts"](config.read_text()) == {"example": "    HostName example.invalid"}
    result = ssh["collect"](tmp_path, inventory, "", argparse.Namespace(config=config))
    assert "example" in assignment(result, "ssh_config")[0]
    with pytest.raises(ValueError):
        ssh["parse_hosts"]("Include other\n")


def test_sync_udev_selected_files(tmp_path, capsys):
    """Import selected regular rules; ignore generated or sensitive content."""
    udev = load("udev")
    path = tmp_path / "90-custom.rules"
    path.write_text('SUBSYSTEM=="usb", MODE="0660"\n')
    generated = tmp_path / "91-generated.rules"
    generated.write_text("# generated\n")
    inventory = tmp_path / "@local.py"
    inventory.write_text("")
    result = udev["collect"](tmp_path, inventory, "",
                             argparse.Namespace(rule_file=[path, generated], rules_dir=tmp_path, dpkg_info=tmp_path, verbose=True))
    assert set(assignment(result, "udev")[0]) == {"90-custom.rules"}
    output = capsys.readouterr().out
    assert "Udev: 1 selected files to import." in output
    assert "Skip generated or potentially sensitive: 91-generated.rules" in output
    assert udev["collect"](tmp_path, inventory, result,
                           argparse.Namespace(rule_file=[])) == result
    assert "No rule files selected" in capsys.readouterr().out
    parser = argparse.ArgumentParser()
    udev["options"](parser)
    help_text = parser.format_help()
    assert "reviewed regular .rules file" in help_text
    assert "dpkg package file lists" in help_text


@pytest.mark.parametrize("name", ["apt", "hosts", "system", "udev", "cron", "ssh"])
def test_sync_options(name):
    """Every optional discovery interface can be parsed without touching the system."""
    parser = argparse.ArgumentParser()
    load(name)["options"](parser)
    assert parser.parse_args([]) is not None


def test_sync_apt_excludes_packages_without_repository_candidates(tmp_path, monkeypatch, capsys):
    """Installed-only versions, unavailable architectures and negative pins are excluded."""
    apt = load("apt")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    source = "apt_packages = ['previous-local']\n"
    inventory.write_text(source)
    calls = []

    def apt_command(*args):
        calls.append(args)
        if args[0] == "dpkg-query":
            return ""
        if args[0] == "apt-mark":
            return "available local-only pinned native:amd64 foreign:i386 wrong:i386 previous-local"
        if args == ("dpkg", "--print-architecture"):
            return "amd64\n"
        assert args[:3] == ("env", "LC_ALL=C", "apt-cache")
        assert "Dir::State::status=/dev/null" in args
        assert "Dir::Cache::pkgcache=" in args
        assert "Dir::Cache::srcpkgcache=" in args
        return (
            "available:\n  Installed: (none)\n  Candidate: 1.0\n"
            "pinned:\n  Installed: (none)\n  Candidate: (none)\n"
            "native:\n  Installed: (none)\n  Candidate: 2.0\n"
            "foreign:i386:\n  Installed: (none)\n  Candidate: 3.0\n"
            "wrong:\n  Installed: (none)\n  Candidate: 4.0\n"
        )

    monkeypatch.setitem(apt["collect"].__globals__, "read_command", apt_command)
    result = apt["collect"](tmp_path, inventory, source, argparse.Namespace(baseline=[], exclude=[], exclude_file=[], verbose=True))
    assert assignment(result, "apt_packages")[0] == [
        "previous-local", "available", "foreign:i386", "native:amd64",
    ]
    assert len([call for call in calls if call[0] == "env"]) == 1
    output = capsys.readouterr().out
    assert "3 unavailable" in output
    assert "Skip unavailable: local-only" in output
    assert "Skip unavailable: pinned" in output
    assert "Skip unavailable: wrong:i386" in output
    assert "Already configured, unavailable (preserved): previous-local" in output
    assert apt["collect"](tmp_path, inventory, result, argparse.Namespace(baseline=[], exclude=[], exclude_file=[], verbose=True)) == result
    assert apt["repository_candidates"](set()) == set()


@pytest.mark.parametrize(("package", "excluded"), [
    ("linux-image-6.12.57-amd64", True),
    ("linux-image-unsigned-6.17.0-23-generic", True),
    ("linux-headers-6.12.57-amd64:amd64", True),
    ("linux-headers-6.12.57-common", True),
    ("linux-modules-extra-6.17.0-23-generic", True),
    ("linux-tools-6.17.0-23", True),
    ("linux-kbuild-6.12.57", True),
    ("linux-modules-nvidia-580-6.17.0-23-generic", True),
    ("linux-image-amd64", False),
    ("linux-headers-generic", False),
    ("linux-image-generic-hwe-24.04", False),
    ("linux-modules-nvidia-580-generic-hwe-24.04", False),
    ("linux-tools-common", False),
    ("python3.12", False),
    ("libgtk-4-1", False),
    ("postgresql-17", False),
])
def test_sync_apt_release_specific_package_names(package, excluded):
    """Exclude kernel ABI artifacts without suppressing ordinary versioned packages."""
    assert load("apt")["release_specific"](package) is excluded


def test_sync_apt_skips_release_specific_packages(tmp_path, monkeypatch, capsys):
    """Do not query or import kernel releases; preserve explicitly configured ones."""
    apt = load("apt")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    source = "apt_packages = ['linux-image-6.1.0-1-amd64']\n"
    inventory.write_text(source)
    queries = []

    def apt_command(*args):
        if args[0] == "dpkg-query":
            return ""
        if args[0] == "apt-mark":
            return ("linux-image-6.1.0-1-amd64 linux-headers-6.12.57-amd64 "
                    "linux-image-amd64 python3.12")
        queries.append(args)
        assert args[:3] == ("env", "LC_ALL=C", "apt-cache")
        assert "linux-headers-6.12.57-amd64" not in args
        return ("linux-image-amd64:\n  Candidate: 6.12\n"
                "python3.12:\n  Candidate: 3.12\n"
                "linux-image-6.1.0-1-amd64:\n  Candidate: 6.1\n")

    monkeypatch.setitem(apt["collect"].__globals__, "read_command", apt_command)
    result = apt["collect"](tmp_path, inventory, source, argparse.Namespace(baseline=[], exclude=[], exclude_file=[], verbose=True))
    assert assignment(result, "apt_packages")[0] == [
        "linux-image-6.1.0-1-amd64", "linux-image-amd64", "python3.12",
    ]
    assert len(queries) == 1
    output = capsys.readouterr().out
    assert "1 release-specific excluded" in output
    assert "Skip release-specific: linux-headers-6.12.57-amd64" in output
    assert "Already configured, release-specific (preserved): linux-image-6.1.0-1-amd64" in output
    assert apt["collect"](tmp_path, inventory, result, argparse.Namespace(baseline=[], exclude=[], exclude_file=[], verbose=True)) == result


def test_sync_apt_custom_exclusions(tmp_path, monkeypatch, capsys):
    """Combine exclusion files and CLI, preserve existing packages, and avoid needless lookups."""
    apt = load("apt")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    source = "apt_packages = ['previous']\n"
    inventory.write_text(source)
    (group / "apt-sync-exclude.txt").write_text("# local defaults\nlibfoo-* # comment\n\nprevious\n")
    extra = tmp_path / "extra.txt"
    extra.write_text("tool:i386\nother?\n")
    parser = argparse.ArgumentParser()
    apt["options"](parser)
    args = parser.parse_args(["--exclude", "manual", "--exclude-file", str(extra)])
    args.verbose = True
    patterns = apt["exclusion_patterns"](tmp_path, args)
    assert patterns == {"libfoo-*", "previous", "tool:i386", "other?", "manual"}
    assert apt["explicitly_excluded"]("libfoo-dev:amd64", patterns)
    assert not apt["explicitly_excluded"]("tool:amd64", patterns)
    assert apt["explicitly_excluded"]("tool:i386", patterns)

    def apt_command(*command):
        if command[0] == "dpkg-query":
            return ""
        if command[0] == "apt-mark":
            return "manual libfoo-dev:amd64 other1 previous tool:i386 keep"
        assert command[:3] == ("env", "LC_ALL=C", "apt-cache")
        assert command[-2:] == ("keep", "previous")
        return "keep:\n  Candidate: 1\nprevious:\n  Candidate: 1\n"

    monkeypatch.setitem(apt["collect"].__globals__, "read_command", apt_command)
    result = apt["collect"](tmp_path, inventory, source, args)
    assert assignment(result, "apt_packages")[0] == ["previous", "keep"]
    output = capsys.readouterr().out
    assert "4 explicitly excluded" in output
    assert "Skip excluded: libfoo-dev:amd64" in output
    assert "Already configured, excluded (preserved): previous" in output
    assert apt["collect"](tmp_path, inventory, result, args) == result
    extra.write_text("bad pattern\n")
    with pytest.raises(ValueError):
        apt["exclusion_patterns"](tmp_path, args)
    extra.unlink()
    with pytest.raises(FileNotFoundError):
        apt["exclusion_patterns"](tmp_path, args)


def test_sync_apt_excludes_configured_task_packages(tmp_path, monkeypatch, capsys):
    """Custom desktop packages are managed by the task, not the general APT list."""
    apt = load("apt")
    group = tmp_path / "group_data"
    group.mkdir()
    inventory = group / "@local.py"
    source = "apt_packages = ['previous']\ndesktop = {'packages': ['local-desktop']}\n"
    inventory.write_text(source)
    (group / "workstation.py").write_text(
        "desktop = {'enabled': True, 'packages': ['shared-desktop:amd64']}\n"
    )
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "example.py").write_text("packages = ['task-dependency']\n")

    def apt_command(*args):
        if args[0] == "dpkg-query":
            return ""
        if args[0] == "apt-mark":
            return "local-desktop shared-desktop task-dependency previous extra"
        assert args[:3] == ("env", "LC_ALL=C", "apt-cache")
        assert args[-2:] == ("extra", "previous")
        return "extra:\n  Candidate: 1\nprevious:\n  Candidate: 1\n"

    monkeypatch.setitem(apt["collect"].__globals__, "read_command", apt_command)
    args = argparse.Namespace(baseline=[], exclude=[], exclude_file=[], verbose=True)
    assert apt["configured_task_packages"](tmp_path, inventory, source) == {"local-desktop", "shared-desktop"}
    result = apt["collect"](tmp_path, inventory, source, args)
    assert assignment(result, "apt_packages")[0] == ["previous", "extra"]
    output = capsys.readouterr().out
    assert "1 to import" in output
    assert all(f"Add: {name}" not in output for name in (
        "local-desktop", "shared-desktop", "task-dependency", "previous",
    ))
    assert apt["collect"](tmp_path, inventory, result, args) == result
    with pytest.raises(ValueError):
        apt["configured_task_packages"](tmp_path, inventory, "desktop = {'packages': 'bad'}")
    with pytest.raises(ValueError, match="Migrate the workstation dictionary"):
        apt["configured_task_packages"](tmp_path, inventory, "workstation = {'desktop': {'packages': ['legacy']}}")


def test_apt_sync_excludes_actual_zsh_task_dependencies():
    """Packages required by the Zsh task are not imported as manual extras."""
    apt = load("apt")
    assert {"zsh", "playerctl", "zplug", "tmux"} <= apt["task_packages"](ROOT)


def test_apt_source_report_public_metadata(capsys):
    """Public APT configuration appears in detailed output, but raw key data does not."""
    from sync_common import report_inventory_changes  # pylint: disable=import-outside-toplevel
    data = {"vendor": {"enabled": True,
                       "key": {"path": "/etc/apt/keyrings/vendor.gpg", "public_data": "abcdef",
                               "fingerprints": ["A" * 40]},
                       "repository": {"url": "https://vendor.example/deb", "distribution": "stable",
                                      "architectures": ["amd64"], "components": ["main"], "types": ["deb"],
                                      "options": {"By-Hash": "yes", "Unknown": "custom-value"}}}}
    source = "apt_sources = " + repr(data)
    for diff in (True,):
        report_inventory_changes("", source, diff=diff)
        output = capsys.readouterr().out
        for expected in ("True", "/etc/apt/keyrings/vendor.gpg", "A" * 40, "https://vendor.example/deb",
                         "'stable'", "'amd64'", "'main'", "'deb'", "'yes'", "3 bytes", "SHA-256"):
            assert expected in output
        assert "abcdef" not in output
        assert "custom-value" in output


def test_apt_source_report_rejects_unsafe_values():
    """Show ordinary keyring paths while protecting credential URLs."""
    from sync_common import display_value  # pylint: disable=import-outside-toplevel
    base = ("apt_sources", "vendor")
    assert display_value((*base, "repository", "url"), "https://user:password@vendor.example/deb") == "[redacted]"
    assert display_value((*base, "repository", "url"), "https://vendor.example/deb?token=abc") == "[redacted]"
    assert display_value((*base, "key", "path"), "/home/user/private.gpg") == "'/home/user/private.gpg'"
    assert display_value((*base, "repository", "password"), "secret") == "[redacted]"
    assert display_value((*base, "keys", "[1]", "path"), "/etc/apt/keyrings/vendor.asc") == "'/etc/apt/keyrings/vendor.asc'"
    assert display_value((*base, "signed_by_fingerprints", "[1]"), "A" * 40 + "!") == repr("A" * 40 + "!")


def test_apt_diff_only_omits_routine_exclusions(tmp_path, monkeypatch, capsys):
    """No-change previews stay quiet while verbose retains exclusion reasons."""
    apt = load("apt")
    inventory = tmp_path / "@local.py"
    source = "apt_packages = []\n"
    inventory.write_text(source)

    def command(*args):
        if args[0] == "dpkg-query":
            return "base\tno\timportant\n"
        if args[0] == "apt-mark":
            return "base linux-headers-6.12.57-amd64 local-only"
        assert args[:3] == ("env", "LC_ALL=C", "apt-cache")
        return "local-only:\n  Candidate: (none)\n"

    monkeypatch.setitem(apt["collect"].__globals__, "read_command", command)
    args = argparse.Namespace(baseline=[], exclude=[], exclude_file=[], diff=True, verbose=False)
    assert apt["collect"](tmp_path, inventory, source, args) == source
    assert not capsys.readouterr().out
    args.verbose = True
    assert apt["collect"](tmp_path, inventory, source, args) == source
    output = capsys.readouterr().out
    assert "Skip release-specific: linux-headers-6.12.57-amd64" in output
    assert "Skip unavailable: local-only" in output
    assert inventory.read_text() == source


@pytest.mark.parametrize("output", ["UPDATE='1'\nUPDATE='2'", "UPDATE='9999'", "UPDATE='synthetic-private-value'",
                                    "UNKNOWN='2'", "UPDATE='$(echo 1)'", "UPDATE=''", "UPDATE=2"])
def test_invalid_apt_periodic_discovery(output):
    from helpers.apt_periodic import parse  # pylint: disable=import-outside-toplevel
    with pytest.raises(ValueError):
        parse(output)


def test_apt_periodic_sync_preserves_activation_and_existing_settings(tmp_path, monkeypatch, capsys):
    system = load("system")
    inventory = tmp_path / "inventory.py"
    args = argparse.Namespace(etc=tmp_path, sysctl_file=[], sync_apt_periodic=True, verbose=True)
    source = "maintenance = {'enabled': True, 'unattended_upgrades': False, 'unattended_upgrade_interval': 7}\n"
    def read(*command):
        assert command == ("apt-config", "shell", "UPDATE", "APT::Periodic::Update-Package-Lists",
                           "UPGRADE", "APT::Periodic::Unattended-Upgrade")
        return "UPDATE='always'\nUPGRADE='0'\n"
    monkeypatch.setitem(system["collect"].__globals__, "read_command", read)
    updated = system["collect"](tmp_path, inventory, source, args)
    assert assignment(updated, "maintenance")[0] == {
        "enabled": True, "unattended_upgrades": False, "unattended_upgrade_interval": 7,
        "update_package_lists_interval": "always",
    }
    assert system["collect"](tmp_path, inventory, updated, args) == updated
    fresh = system["collect"](tmp_path, inventory, "", args)
    assert assignment(fresh, "maintenance")[0] == {
        "enabled": False, "unattended_upgrades": False, "update_package_lists_interval": "always",
        "unattended_upgrade_interval": 0,
    }
    assert not inventory.exists()
    assert "APT periodic:" in capsys.readouterr().out
    args.sync_apt_periodic = False
    monkeypatch.setitem(system["collect"].__globals__, "read_command", lambda *_args: pytest.fail("Unexpected discovery"))
    assert system["collect"](tmp_path, inventory, source, args) == source


def test_apt_periodic_sync_respects_other_inventory(tmp_path, monkeypatch):
    system = load("system")
    group = tmp_path / "group_data"
    group.mkdir()
    (group / "workstation.py").write_text("maintenance = {'enabled': True}\n", encoding="utf-8")
    args = argparse.Namespace(etc=tmp_path, sysctl_file=[], sync_apt_periodic=True)
    monkeypatch.setitem(system["collect"].__globals__, "read_command", lambda *_args: pytest.fail("Unexpected discovery"))
    with pytest.raises(ValueError, match="Select the inventory declaring maintenance"):
        system["collect"](tmp_path, group / "@local.py", "", args)
