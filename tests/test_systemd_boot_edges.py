"""systemd-boot parser, path and atomic update boundary tests."""

import io
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from helpers import systemd_boot as boot


def make_layout(tmp_path):
    esp = tmp_path / "esp"
    xboot = tmp_path / "boot"
    (esp / "loader").mkdir(parents=True)
    (xboot / "loader/entries").mkdir(parents=True)
    loader = esp / "loader/loader.conf"
    loader.write_text("# keep\ndefault existing.conf\ntimeout 3\n", encoding="utf-8")
    entry = xboot / "loader/entries/linux.conf"
    entry.write_text("title Linux\nlinux /vmlinuz\noptions root=UUID=fixture quiet\n", encoding="utf-8")
    return esp, xboot, loader, entry


@pytest.mark.parametrize("settings", [
    None, [], {"unknown": True}, {"loader": []}, {"loader": {"default": "other"}},
    {"loader": {"timeout": True}}, {"loader": {"timeout": 121}},
    {"loader": {"console-mode": "invalid"}}, {"loader": {"editor": True}},
    {"entries": {"linux.conf": {"title": "bad\\nname"}}},
    {"entries": {"linux.conf": {"title": "Valid", "linux": "/other"}}},
    {"entries": {"../linux.conf": {"title": "Valid"}}},
    {"entries": {"a" * 32 + ".conf": {"title": "Valid"}}},
])
def test_normalize_rejects_unsupported_boot_policy(settings):
    with pytest.raises(ValueError):
        boot.normalize(settings)


def test_normalize_accepts_only_presentation_options():
    settings = {"loader": {"timeout": 1, "console-mode": "max", "editor": False},
                "entries": {"linux.conf": {"title": "Linux (safe) + work"}}}
    assert boot.normalize(settings) == settings


def test_selected_lines_ignores_comments_and_rejects_duplicate_or_ambiguous_values():
    lines, found = boot.selected_lines("# timeout 2\ntimeout 3\ndefault linux.conf\n", {"timeout"})
    assert found == {"timeout": (1, "3")} and lines[0].startswith("#")
    for value in ("timeout 3\ntimeout 4\n", "timeout\n", "timeout 3 # comment\n", "timeout 3\\bad\n"):
        with pytest.raises(ValueError, match="Ambiguous"):
            boot.selected_lines(value, {"timeout"})


def test_discover_loader_imports_only_valid_supported_values():
    assert boot.discover_loader("timeout 5\nconsole-mode max\neditor off\ndefault linux.conf\n") == {
        "timeout": 5, "console-mode": "max", "editor": False}
    assert boot.discover_loader("timeout 0\nconsole-mode invalid\neditor yes\n") == {}


def test_merge_preserves_unselected_lines_and_line_endings():
    source = "# keep\r\ntimeout 3\r\ndefault existing.conf"
    updated = boot.merge(source, {"timeout": 4, "editor": False})
    assert updated == "# keep\r\ntimeout 4\r\ndefault existing.conf\neditor no\n"
    assert boot.merge(updated, {"editor": False, "timeout": 4}) == updated


def test_query_filters_systemd_environment_and_uses_bounded_read_only_subprocess(monkeypatch):
    captured = {}
    monkeypatch.setenv("SYSTEMD_PAGER", "SYNTHETIC_SECRET")
    monkeypatch.setenv("NORMAL_ENV", "visible")
    def run(args, **kwargs):
        captured.update(args=args, **kwargs)
        return SimpleNamespace(stdout="installed")
    monkeypatch.setattr(boot.subprocess, "run", run)
    assert boot.query("bootctl", "--quiet", "is-installed") == "installed"
    assert captured["check"] and captured["capture_output"] and captured["timeout"] == 20
    assert captured["stdin"] is subprocess.DEVNULL and captured["env"]["LC_ALL"] == "C"
    assert "SYSTEMD_PAGER" not in captured["env"] and captured["env"]["NORMAL_ENV"] == "visible"


def test_safe_info_rejects_symlink_hardlink_and_unsafe_ancestors(tmp_path):
    target = tmp_path / "entry.conf"
    target.write_text("title Linux", encoding="utf-8")
    link = tmp_path / "link.conf"
    link.symlink_to(target)
    with pytest.raises(ValueError):
        boot.safe_info(link)
    hardlink = tmp_path / "hardlink.conf"
    os.link(target, hardlink)
    with pytest.raises(ValueError):
        boot.safe_info(hardlink)
    directory = tmp_path / "shared"
    directory.mkdir()
    directory.chmod(0o777)
    with pytest.raises(ValueError):
        boot.safe_info(directory, directory=True)


def test_read_rejects_oversized_and_missing_boot_files(tmp_path):
    directory = tmp_path / "loader"
    directory.mkdir()
    large = directory / "large.conf"
    large.write_bytes(b"x" * 65537)
    with pytest.raises(ValueError, match="size"):
        boot.read(large)
    with pytest.raises(FileNotFoundError):
        boot.read(directory / "missing.conf")


def test_plan_refuses_invalid_or_ambiguous_existing_entry_without_writes(tmp_path):
    esp, xboot, loader, entry = make_layout(tmp_path)
    before = loader.read_bytes()
    entry.write_text("title Not an entry\noptions root=UUID=fixture\n", encoding="utf-8")
    with pytest.raises(ValueError, match="supported existing"):
        boot.plan(esp, xboot, {"loader": {"timeout": 5}, "entries": {"linux.conf": {"title": "Work"}}})
    assert loader.read_bytes() == before
    entry.write_text("title Linux\nlinux /vmlinuz\n", encoding="utf-8")
    duplicate = esp / "loader/entries/linux.conf"
    duplicate.parent.mkdir(parents=True)
    duplicate.write_bytes(entry.read_bytes())
    with pytest.raises(ValueError, match="ambiguous"):
        boot.plan(esp, xboot, {"entries": {"linux.conf": {"title": "Work"}}})


def test_write_change_preserves_mode_and_refuses_concurrent_replacement(tmp_path):
    path = tmp_path / "loader.conf"
    path.write_text("timeout 3\n", encoding="utf-8")
    path.chmod(0o640)
    info = boot.safe_info(path)
    original = path.read_bytes()
    boot.write_change(path, info, original, b"timeout 4\n")
    assert path.read_bytes() == b"timeout 4\n" and path.stat().st_mode & 0o777 == 0o640
    info = boot.safe_info(path)
    original = path.read_bytes()
    path.write_text("timeout 9\n", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        boot.write_change(path, info, original, b"timeout 5\n")
    assert path.read_bytes() == b"timeout 9\n"
    assert not list(tmp_path.glob(".pyinfra-boot-*"))


def test_reconcile_rechecks_boot_partition_before_any_write(tmp_path):
    esp, xboot, loader, _entry = make_layout(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    before = loader.read_bytes()
    calls = []
    def probe():
        calls.append(True)
        return (esp, xboot) if len(calls) == 1 else (other, xboot)
    with pytest.raises(ValueError, match="partition changed"):
        boot.reconcile({"loader": {"timeout": 5}}, apply=True, probe=probe)
    assert loader.read_bytes() == before


def test_main_invalid_mode_reports_only_generic_status(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(boot.sys, "argv", ["systemd-boot", "invalid"])
    monkeypatch.setattr(boot.sys, "stdin", io.StringIO('{"loader": {"editor": false}}'))
    assert boot.main() == 1
    captured = capsys.readouterr()
    assert captured.out == "invalid\n" and "editor" not in captured.out
