"""Verify selected editor updates without modifying a real system file."""

import json
import os
import shlex
import subprocess
import sys
from types import SimpleNamespace

import pytest

from helpers import editor_environment
from helpers.system_policy_drift import editor_current


@pytest.mark.parametrize(("source", "expected"), [
    ("# keep\nVISUAL=old\nOTHER=private\nVISUAL=new\n", "# keep\nOTHER=private\nVISUAL=new\n"),
    ("VISUAL=new\nVISUAL=new\n", "VISUAL=new\n"),
    ("EDITOR=keep\nVISUAL=old\n", "EDITOR=keep\nVISUAL=new\n"),
    ("# VISUAL=old\nVISUAL_EXTRA=keep", "# VISUAL=old\nVISUAL_EXTRA=keep\nVISUAL=new\n"),
    ("VISUAL='new'\n", "VISUAL='new'\n"),
    ("VISUAL = \"new\"\r\n", "VISUAL = \"new\"\r\n"),
    ("export VISUAL=new\n", "VISUAL=new\n"),
    ("OTHER=keep\r\nVISUAL=old", "OTHER=keep\r\nVISUAL=new"),
    ("", "VISUAL=new\n"),
    ("OTHER=before\u2028VISUAL=keep\n", "OTHER=before\u2028VISUAL=keep\nVISUAL=new\n"),
])
def test_merge_repairs_duplicates_and_preserves_unmanaged_lines(source, expected):
    assert editor_environment.merge(source, {"VISUAL": "new"}) == expected
    assert editor_environment.merge(expected, {"VISUAL": "new"}) == expected


def test_reconcile_preserves_file_and_metadata_on_noop(tmp_path):
    path = tmp_path / "environment"
    original = b"# keep\r\nVISUAL=old\r\nUNRELATED=synthetic-private-editor-452\r\nVISUAL=new\r\n"
    path.write_bytes(original)
    path.chmod(0o640)
    os.setxattr(path, "user.pyinfra_test", b"metadata")
    before = path.stat()
    assert editor_environment.reconcile(path, {"VISUAL": "new"})
    assert path.read_bytes() == original and path.stat().st_mtime_ns == before.st_mtime_ns
    assert editor_environment.reconcile(path, {"VISUAL": "new"}, apply=True)
    expected = b"# keep\r\nUNRELATED=synthetic-private-editor-452\r\nVISUAL=new\r\n"
    assert path.read_bytes() == expected
    after = path.stat()
    assert (after.st_uid, after.st_gid, after.st_mode) == (before.st_uid, before.st_gid, before.st_mode)
    assert os.getxattr(path, "user.pyinfra_test") == b"metadata"
    assert not editor_environment.reconcile(path, {"VISUAL": "new"}, apply=True)
    assert (path.stat().st_ino, path.stat().st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
    assert editor_current("new", path, "VISUAL", lambda target, **_kwargs: target.read_text())


def test_missing_environment_status_does_not_create_file(tmp_path):
    path = tmp_path / "environment"
    assert editor_environment.reconcile(path, {"VISUAL": "new"})
    assert not path.exists()
    assert editor_environment.reconcile(path, {"VISUAL": "new"}, apply=True)
    assert path.read_text() == "VISUAL=new\n"
    assert path.stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "writable", "directory"])
def test_unsafe_environment_is_never_replaced(tmp_path, kind):
    target = tmp_path / "original"
    target.write_text("VISUAL=old\n", encoding="utf-8")
    path = tmp_path / "environment"
    if kind == "symlink":
        path.symlink_to(target)
    elif kind == "hardlink":
        os.link(target, path)
    elif kind == "writable":
        path.write_text("VISUAL=old\n", encoding="utf-8")
        path.chmod(0o666)
    else:
        path.mkdir()
    with pytest.raises(ValueError):
        editor_environment.reconcile(path, {"VISUAL": "new"}, apply=True)
    assert target.read_text() == "VISUAL=old\n"
    assert not list(tmp_path.glob(".pyinfra-editors-*"))


@pytest.mark.parametrize("desired", [{"OTHER": "new"}, {"VISUAL": "new\nOTHER=bad"}, {"VISUAL": 123}])
def test_invalid_selection_never_changes_file(tmp_path, desired):
    path = tmp_path / "environment"
    path.write_text("VISUAL=old\n", encoding="utf-8")
    with pytest.raises(ValueError):
        editor_environment.reconcile(path, desired, apply=True)
    assert path.read_text() == "VISUAL=old\n"


@pytest.mark.parametrize("source", ["VISUAL old\nEDITOR=keep\n", "VISUAL=old\rEDITOR=keep\n", "OTHER=\x00value\n"])
def test_malformed_selected_directive_refused(tmp_path, source):
    path = tmp_path / "environment"
    path.write_bytes(source.encode())
    with pytest.raises(ValueError):
        editor_environment.reconcile(path, {"VISUAL": "new"}, apply=True)
    assert path.read_bytes() == source.encode()


def test_metadata_copy_failure_leaves_original_intact(tmp_path, monkeypatch):
    path = tmp_path / "environment"
    path.write_text("VISUAL=old\n", encoding="utf-8")
    os.setxattr(path, "user.pyinfra_test", b"metadata")

    def denied(*_args, **_kwargs):
        raise PermissionError("synthetic-private-editor-452")

    monkeypatch.setattr(os, "setxattr", denied)
    with pytest.raises(PermissionError):
        editor_environment.reconcile(path, {"VISUAL": "new"}, apply=True)
    assert path.read_text() == "VISUAL=old\n"
    assert os.getxattr(path, "user.pyinfra_test") == b"metadata"
    assert not list(tmp_path.glob(".pyinfra-editors-*"))


@pytest.mark.parametrize("mode,expected,code", [("status", "needed", 0), ("invalid", "invalid", 1)])
def test_cli_outputs_only_status(tmp_path, mode, expected, code):
    path = tmp_path / "environment"
    path.write_text("VISUAL=old\nUNRELATED=synthetic-private-editor-452\n", encoding="utf-8")
    result = subprocess.run([sys.executable, editor_environment.__file__, mode, str(path)],
                            input=json.dumps({"VISUAL": "new"}), capture_output=True, text=True, check=False)
    assert result.returncode == code and result.stdout.strip() == expected and not result.stderr
    assert path.read_text() == "VISUAL=old\nUNRELATED=synthetic-private-editor-452\n"


@pytest.mark.parametrize("original", ["VISUAL=old\nVISUAL=new\n", "VISUAL=new\n"])
def test_deployment_checks_and_applies_only_when_needed(tmp_path, pyinfra_task_harness, original):
    path = tmp_path / "environment"
    path.write_text(original, encoding="utf-8")
    harness = pyinfra_task_harness
    harness.enable_strict_facts()

    def status(command, **kwargs):
        command_args = shlex.split(command)
        assert command_args[0:2] == ["/usr/bin/python3", "-c"]
        assert command_args[3:] == ["status", "/etc/environment"]
        assert kwargs["_sudo"] and not kwargs["print_input"] and not kwargs["print_output"]
        assert json.loads(kwargs["_stdin"]) == {"VISUAL": "new"}
        result = subprocess.run([sys.executable, "-c", command_args[2], "status", str(path)],
                                input=kwargs["_stdin"], capture_output=True, text=True, check=False)
        return result.returncode == 0, SimpleNamespace(stdout=result.stdout)

    harness.host.run_shell_command = status
    data = {"hostname": None, "timezone": None, "locale": None, "editor": None, "visual_editor": "new",
            "keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}}
    harness.load("system.py", data)
    assert path.read_text() == original
    operations = [kwargs for ns, op, kwargs in harness.calls if (ns, op) == ("server", "shell")]
    if original == "VISUAL=new\n":
        assert not operations
    else:
        assert len(operations) == 1
        operation = operations[0]
        assert operation["_if"]()
        args = shlex.split(operation["commands"][0])
        assert args[3:] == ["apply", "/etc/environment"]
        subprocess.run([sys.executable, "-c", args[2], "apply", str(path)],
                       input=operation["_stdin"], capture_output=True, text=True, check=True)
        assert path.read_text() == "VISUAL=new\n"
        assert not operation["_if"]()
    harness.calls.clear()
    harness.load("system.py", data)
    assert not harness.calls and not harness.fact_requests


def test_deployment_refuses_failed_editor_inspection(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()

    def status(command, **kwargs):
        assert shlex.split(command)[3:] == ["status", "/etc/environment"]
        assert json.loads(kwargs["_stdin"]) == {"VISUAL": "new"}
        return False, SimpleNamespace(stdout="invalid")

    harness.host.run_shell_command = status
    with pytest.raises(ValueError, match="Cannot safely inspect default editor"):
        harness.load("system.py", {"hostname": None, "timezone": None, "locale": None, "editor": None,
                                   "visual_editor": "new", "keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}})
    assert not harness.calls and not harness.fact_requests



@pytest.mark.parametrize("explicit_none", [False, True])
def test_deployment_preserves_visual_editor_fallback(pyinfra_task_harness, explicit_none):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.host.data.pop("visual_editor", None)
    data = {"hostname": None, "timezone": None, "locale": None, "editor": "new",
            "keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}}
    expected = {"EDITOR": "new"}
    if explicit_none:
        data["visual_editor"] = None
    else:
        expected["VISUAL"] = "new"

    def status(command, **kwargs):
        assert shlex.split(command)[3:] == ["status", "/etc/environment"]
        assert json.loads(kwargs["_stdin"]) == expected
        assert kwargs["_sudo"] and not kwargs["print_input"] and not kwargs["print_output"]
        return True, SimpleNamespace(stdout="current")

    harness.host.run_shell_command = status
    harness.load("system.py", data)
    assert not harness.calls and not harness.fact_requests
