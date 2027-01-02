"""Run selected real pyinfra tasks against an isolated temporary home."""

import getpass
import grp
import os
import re
import subprocess

import pytest

from conftest import ROOT


def run_deployment(inventory, deploy, home, *, dry=False):
    """Run the actual CLI without sudo or the normal host inventory."""
    command = ["pyinfra", str(inventory), str(deploy), "-y"]
    if dry:
        command.append("--dry")
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "LC_ALL": "C",
        "NO_COLOR": "1",
        "PYTHONPATH": str(ROOT),
    }
    result = subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True,
        check=False, timeout=60,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    return output


def assert_no_changes(output):
    """Require nonempty successful execution with zero changed operations."""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", output)
    rows = re.findall(
        r"^\s*(?:[├└]──\s*)?Grand total\s+(\d+)\s+(.+?)\s*$",
        plain,
        flags=re.MULTILINE,
    )
    assert len(rows) == 1, f"Missing or ambiguous pyinfra results:\n{plain}"
    hosts, summary = rows[0]
    assert int(hosts) > 0
    fields = summary.split()
    if fields in (["–"], ["—"]):
        # pyinfra 3.12 uses a compact summary when all operations are unchanged.
        assert re.search(r"\bNo changes\b", plain), plain
        return
    assert len(fields) == 3 and all(value == "-" or value.isdigit() for value in fields), rows[0]
    changed, errors, unchanged = (
        int(value) if value != "-" else 0 for value in fields
    )
    assert changed == errors == 0, rows[0]
    assert unchanged == int(hosts), rows[0]


@pytest.mark.parametrize("row,valid", [
    ("Grand total 2 - - 2", True),
    ("Grand total 2 0 0 2", True),
    ("@local No changes\nGrand total 2 –", True),
    ("Grand total 2 1 - 1", False),
    ("Grand total 2 - 1 1", False),
    ("Grand total 0 - - -", False),
    ("Grand total 2 - - 1", False),
    ("Grand total 1 ✓ 12 –", False),
    ("No results", False),
])
def test_no_change_summary_requires_successful_nonempty_run(row, valid):
    """Accept zero-change summaries but reject changed, failed or empty runs."""
    if valid:
        assert_no_changes(row)
    else:
        with pytest.raises(AssertionError):
            assert_no_changes(row)


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_real_cosmic_deployment_is_read_only_in_preview_and_idempotent(tmp_path, mode):
    """Exercise the real COSMIC task, file operations and dry-run preparation."""
    home = tmp_path / "home"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    deploy = tmp_path / "deploy.py"
    deploy.write_text(
        "from pyinfra import local\n"
        f"local.include({str(ROOT / 'tasks/workstation/cosmic/appearance.py')!r})\n",
        encoding="utf-8",
    )
    config = {
        "homedir": str(home),
        "username": getpass.getuser(),
        "usergroup": grp.getgrgid(os.getgid()).gr_name,
        "cosmic": {"enabled": True, "appearance": {"enabled": True, "mode": mode}},
    }
    inventory.write_text(f"ci = [('@local', {config!r})]\n", encoding="utf-8")
    target = home / ".config/cosmic/com.system76.CosmicTheme.Mode/v1/is_dark"
    expected = b"true\n" if mode == "dark" else b"false\n"

    run_deployment(inventory, deploy, home, dry=True)
    assert not (home / ".config").exists()
    run_deployment(inventory, deploy, home)
    assert target.read_bytes() == expected
    assert target.stat().st_mode & 0o777 == 0o644
    before = target.stat().st_mtime_ns
    output = run_deployment(inventory, deploy, home)
    assert_no_changes(output)
    assert target.stat().st_mtime_ns == before

    target.write_bytes(b"drift\n")
    run_deployment(inventory, deploy, home, dry=True)
    assert target.read_bytes() == b"drift\n"
    run_deployment(inventory, deploy, home)
    assert target.read_bytes() == expected
    assert_no_changes(run_deployment(inventory, deploy, home))


def test_real_proton_flatpak_operation_installs_only_missing_apps(tmp_path, monkeypatch):
    """Run the real operation twice against an isolated Flatpak executable."""
    home = tmp_path / "home"
    home.mkdir()
    binaries = tmp_path / "bin"
    binaries.mkdir()
    flatpak = binaries / "flatpak"
    flatpak.write_text(
        '#!/bin/sh\n'
        'case "$*" in\n'
        '"list --user --app --columns=application") cat "$HOME/installed";;\n'
        '"install --user --noninteractive --assumeyes flathub me.proton.Pass")\n'
        '    printf "me.proton.Pass\\n" >> "$HOME/installed";;\n'
        '*) exit 42;;\n'
        'esac\n',
        encoding="utf-8",
    )
    flatpak.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}:{os.environ['PATH']}")
    installed = home / "installed"
    installed.write_text("me.proton.Mail\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        "ci = [('@local', {'proton': {'mail': False, 'bridge': False, "
        "'vpn': False, 'pass': False, 'drive_cli': False}})]\n",
        encoding="utf-8",
    )
    deploy = tmp_path / "deploy.py"
    deploy.write_text(
        "from tasks.proton import install_proton_flatpaks\n"
        "install_proton_flatpaks(applications=['me.proton.Mail', 'me.proton.Pass'])\n",
        encoding="utf-8",
    )
    run_deployment(inventory, deploy, home, dry=True)
    assert installed.read_text(encoding="utf-8") == "me.proton.Mail\n"
    run_deployment(inventory, deploy, home)
    assert installed.read_text(encoding="utf-8") == "me.proton.Mail\nme.proton.Pass\n"
    assert_no_changes(run_deployment(inventory, deploy, home))


@pytest.mark.parametrize("dry", [True, False])
def test_real_inventory_preflight_rejects_duplicate_sources_before_operations(tmp_path, dry):
    """Exercise pyinfra's real loader and CLI using only a temporary local marker."""
    group_data = tmp_path / "group_data"
    group_data.mkdir()
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        "workstation = ['@local']\nother = ['unused.invalid']\n"
        "other_role = ['unused.invalid']\n", encoding="utf-8",
    )
    (group_data / "workstation.py").write_text("backup = {'enabled': False}\n", encoding="utf-8")
    (group_data / "@local.py").write_text("backup = {'enabled': False}\n", encoding="utf-8")
    (group_data / "other.py").write_text("backup = {}\n", encoding="utf-8")
    (group_data / "other_role.py").write_text("backup = {}\n", encoding="utf-8")
    marker = tmp_path / "marker"
    deploy = tmp_path / "deploy.py"
    deploy.write_text(
        "from pyinfra import host\nfrom pyinfra.api.exceptions import PyinfraError\n"
        "from pyinfra.operations import files\n"
        "from tasks.config_preflight import configuration_conflicts\n"
        "conflicts = configuration_conflicts(host.inventory)\n"
        "if conflicts:\n    raise PyinfraError('Duplicate configuration keys detected: ' + '; '.join(conflicts))\n"
        f"files.file(path={str(marker)!r})\n", encoding="utf-8",
    )
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
           "PYTHONPATH": str(ROOT), "LC_ALL": "C", "NO_COLOR": "1"}
    command = ["pyinfra", str(inventory), str(deploy), "--limit", "@local", "-y"]
    if dry:
        command.append("--dry")

    def execute():
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True,
                              text=True, check=False, timeout=60)

    result = execute()
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "Duplicate configuration keys detected" in output
    assert "group_data/@local.py" in output
    assert "group_data/workstation.py" in output
    assert not marker.exists()
    # Resolve the selected host's conflict, leaving the inactive host ambiguous.
    (group_data / "@local.py").write_text("cosmic = {}\n", encoding="utf-8")
    result = execute()
    assert result.returncode == 0, result.stdout + result.stderr
    assert marker.exists() is not dry
    if not dry:
        before = marker.stat().st_mtime_ns
        result = execute()
        assert result.returncode == 0, result.stdout + result.stderr
        assert marker.stat().st_mtime_ns == before
