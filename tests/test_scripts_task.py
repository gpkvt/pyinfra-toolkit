"""Tests for deploying user scripts and system-wide command links."""

from fnmatch import fnmatch

from conftest import ROOT


def test_scripts_are_synced_without_sudo_and_links_use_sudo(pyinfra_task_harness):
    """User-owned scripts stay in home while /usr/local/bin links use privilege."""
    pyinfra_task_harness.load("scripts.py", {
        "username": "tester",
        "usergroup": "users",
    })

    sync = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "sync"
    )
    assert sync["src"] == "files/scripts/"
    assert sync["dest"] == "/home/tester/scripts/"
    assert sync["delete"] is False
    assert sync["user"] == "tester"
    assert sync["group"] == "users"
    assert sync["mode"] == "750"
    assert sync["_sudo"] is False

    expected = {
        str(path.relative_to(ROOT / "files/scripts"))
        for path in (ROOT / "files/scripts").rglob("*")
        if path.is_file() and "__pycache__" not in path.relative_to(ROOT / "files/scripts").parts
        and path.suffix not in {".pyc", ".pyo"}
    }
    links = [
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "link"
    ]

    assert len(links) == len(expected)
    assert {
        kwargs["target"].removeprefix("/home/tester/scripts/")
        for kwargs in links
    } == expected
    assert all(kwargs["_sudo"] is True for kwargs in links)
    assert all(kwargs["path"].startswith("/usr/local/bin/") for kwargs in links)


def test_scripts_leave_legacy_sync_utilities_untouched(pyinfra_task_harness, monkeypatch, tmp_path):
    """No migration checks or removal operations run during script deployment."""
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "files/scripts"
    source.mkdir(parents=True)
    (source / "example.sh").touch()
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("scripts.py")

    assert not harness.fact_requests
    assert all(namespace == "files" and name in {"sync", "link"}
               for namespace, name, _ in harness.calls)
    sync = next(kwargs for namespace, name, kwargs in harness.calls
                if namespace == "files" and name == "sync")
    assert sync["delete"] is False
    links = {kwargs["path"]: kwargs["target"] for namespace, name, kwargs in harness.calls
             if namespace == "files" and name == "link"}
    assert links == {"/usr/local/bin/example.sh": "/home/tester/scripts/example.sh"}


def test_scripts_exclude_generated_python_artifacts(pyinfra_task_harness, monkeypatch, tmp_path):
    """Exclude cache trees and standalone bytecode from transfers and command links."""
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "files/scripts"
    scripts = {"translate.py", "nested/utility.sh", "command"}
    artifacts = {
        "__pycache__/translate.cpython-312.pyc",
        "nested/__pycache__/cache.txt",
        "nested/__pycache__/deeper/example.py",
        "nested/legacy.pyo",
        "standalone.pyc",
    }
    for relative in scripts | artifacts:
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xcb\x00" if relative in artifacts else b"#!/bin/sh\n")

    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    harness.load("scripts.py")
    sync = next(kwargs for namespace, name, kwargs in harness.calls
                if namespace == "files" and name == "sync")
    # Apply the documented pyinfra fnmatch semantics to the actual exclusions.
    candidates = {
        relative for relative in scripts | artifacts
        if not any(fnmatch(str(source / relative), pattern) for pattern in sync["exclude"])
        and not any(fnmatch(parent.as_posix(), pattern)
                    for parent in (source / relative).relative_to(source).parents
                    for pattern in sync["exclude_dir"])
    }
    assert candidates == scripts
    assert sync["delete"] is False
    links = {kwargs["target"].removeprefix("/home/tester/scripts/")
             for namespace, name, kwargs in harness.calls
             if namespace == "files" and name == "link"}
    assert links == scripts
    assert not harness.fact_requests
    assert all((source / relative).is_file() for relative in artifacts)
