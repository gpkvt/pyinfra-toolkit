"""Tests for deploying user scripts and system-wide command links."""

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
        if path.is_file()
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
