"""Exercise privacy-safe local comparisons on disposable fixtures."""

import json
from pathlib import Path

import pytest

from helpers import config_drift


def test_literal_drift_and_unknown(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        f"username = 'tester'\nhomedir = {str(home)!r}\n"
        "hostname = 'configured'\napt_packages = ['curl']\n"
        "supplementary_groups = ['audio']\nflatpak_packages = ['org.example.App']\n"
        "git_settings = get_settings()\nraise RuntimeError('must never execute')\n",
        encoding="utf-8",
    )
    def read(*args):
        replies = {
            ("hostnamectl", "--static"): "other\n",
            ("dpkg-query", "-W", "-f=${Package}\\t${Architecture}\\t${db:Status-Status}\\n"): "curl\tamd64\tinstalled\n",
            ("id", "-Gn", "--", "tester"): "tester audio\n",
            ("flatpak", "list", "--user", "--columns=application"): "org.example.App\n",
        }
        return replies[args]
    monkeypatch.setattr(config_drift, "query", read)
    rows = config_drift.audit([inventory], root=tmp_path, home=home, username="tester")
    statuses = {row["setting"]: row["status"] for row in rows}
    assert statuses["hostname"] == "drift"
    assert statuses["apt_packages"] == "current"
    assert statuses["supplementary_groups"] == "current"
    assert statuses["flatpak_packages"] == "current"
    assert statuses["git_settings"] == "unknown"
    assert "configured" not in json.dumps(rows)
    assert "org.example.App" not in json.dumps(rows)
    assert config_drift.audit([inventory], root=tmp_path, home=home, username="different")[3]["status"] == "unknown"


def test_desktop_and_mount_comparison_preserves_files(tmp_path):
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    (tmp_path / "etc").mkdir()
    mime = home / ".config/mimeapps.list"
    mime.write_text("[Default Applications]\ntext/plain=editor.desktop;\n", encoding="utf-8")
    fstab = tmp_path / "etc/fstab"
    fstab.write_text("UUID=example /mnt/data ext4 defaults,nofail 0 2\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    inventory.write_text(f"username = 'tester'\nhomedir = {str(home)!r}\n"
                         "desktop = {'enabled': True, 'mime_defaults': {'text/plain': ['editor.desktop']}}\n"
                         "mounts = {'/mnt/data': {'source': 'UUID=example', 'fstype': 'ext4', 'passno': 2}}\n", encoding="utf-8")
    original = mime.read_bytes(), fstab.read_bytes()
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path, home=home, username="tester")}
    assert rows["desktop"] == rows["mounts"] == "current"
    assert (mime.read_bytes(), fstab.read_bytes()) == original
    inventory.write_text(inventory.read_text(encoding="utf-8").replace("editor.desktop", "other.desktop"), encoding="utf-8")
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory], root=tmp_path, home=home, username="tester")}
    assert rows["desktop"] == "drift"


def test_duplicate_declarations_are_unknown(tmp_path, monkeypatch):
    first, second = tmp_path / "first.py", tmp_path / "second.py"
    for path in (first, second):
        path.write_text("hostname = 'private'\n", encoding="utf-8")
    def unexpected(*_args):
        pytest.fail("Ambiguous inventory must not be queried")
    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = config_drift.audit([first, second], root=tmp_path, home=Path("/home/tester"), username="tester")
    assert rows[0] == {"setting": "hostname", "status": "unknown"}


def test_mutated_literal_is_unknown(tmp_path, monkeypatch):
    inventory = tmp_path / "inventory.py"
    inventory.write_text("apt_packages = ['curl']\napt_packages.append('other')\n", encoding="utf-8")
    def unexpected(*_args):
        pytest.fail("Computed inventory must not be queried")
    monkeypatch.setattr(config_drift, "query", unexpected)
    rows = {row["setting"]: row["status"] for row in config_drift.audit([inventory])}
    assert rows["apt_packages"] == "unknown"
