"""APT source synchronization must preserve trust and reject unreproducible packages."""

import argparse
import runpy

from apt_sources_sync import SourcePlanOptions, discover_sources, key_urls, source_plan, distribution_indexes
import apt_sources_sync
from sync_inventory import assignment, merge_additions

from conftest import ROOT

import pytest


def test_discovery_and_explicit_key_mapping(tmp_path, monkeypatch):
    """Import supported list and Deb822 definitions without reading keys."""
    monkeypatch.setattr(apt_sources_sync, "public_key_material", lambda _path: None)
    directory = tmp_path / "sources.list.d"
    directory.mkdir()
    (directory / "vendor.list").write_text(
        "deb [signed-by=/etc/apt/keyrings/vendor.asc arch=amd64] https://vendor.example/deb stable main\n"
        "deb [trusted=yes signed-by=/etc/apt/keyrings/vendor.asc] https://bad.example/deb stable main\n"
    )
    (directory / "other.sources").write_text(
        "Types: deb\nURIs: https://other.example/deb\nSuites: stable\nComponents: main\n"
        "Signed-By: /etc/apt/keyrings/other.gpg\n\n"
        "Types: deb\nURIs: https://disabled.example/deb\nSuites: stable\nComponents: main\n"
        "Signed-By: /etc/apt/keyrings/disabled.gpg\nEnabled: no\n"
    )
    definitions = list(discover_sources(tmp_path))
    assert len(definitions) == 3
    assert not source_plan("", definitions)[0]
    urls = key_urls(["/etc/apt/keyrings/vendor.asc=https://vendor.example/key.asc"])
    added, usable = source_plan("", definitions, SourcePlanOptions(sync=True, urls=urls))
    assert len(added) == 1
    assert usable == {("https://vendor.example/deb", "stable/main")}
    updated = merge_additions("", "apt_sources", added)
    assert assignment(updated, "apt_sources")[0] == added
    assert source_plan(updated, definitions, SourcePlanOptions(sync=True, urls=urls)) == ({}, usable)
    with pytest.raises(ValueError):
        key_urls(["/etc/apt/keyrings/vendor.asc=https://user:secret@vendor.example/key"])


def test_policy_requires_reproducible_candidate(monkeypatch):
    """Accept only indexes for the actual candidate, not an older available version."""
    apt = runpy.run_path(str(ROOT / "scripts/sync-apt.py"))
    query = apt["repository_candidates"]
    monkeypatch.setitem(query.__globals__, "read_command", lambda *_args:
                        "tool:\n  Candidate: 2\n  Version table:\n"
                        "     2 500\n        500 https://vendor.example/deb stable/main amd64 Packages\n"
                        "     1 500\n        500 https://deb.debian.org/debian stable/main amd64 Packages\n")
    assert query({"tool"}, {("https://deb.debian.org/debian", "stable/main")}) == set()
    assert query({"tool"}, {("https://vendor.example/deb", "stable/main")}) == {"tool"}


def test_collect_retains_available_packages_with_unrecognized_sources(tmp_path, monkeypatch, capsys):
    """Availability and repository portability are separate; never lose base packages."""
    apt = runpy.run_path(str(ROOT / "scripts/sync-apt.py"))
    collect = apt["collect"]
    inventory = tmp_path / "@local.py"
    source = "apt_packages = ['previous']\n"
    inventory.write_text(source)
    monkeypatch.setitem(collect.__globals__, "discover_sources", lambda: [])
    monkeypatch.setitem(collect.__globals__, "local_distribution_indexes", set)

    def command(*args):
        if args[0] == "dpkg-query":
            return ""
        if args[0] == "apt-mark":
            return "jq zsh local-only previous"
        assert args[:3] == ("env", "LC_ALL=C", "apt-cache")
        return (
            "jq:\n  Candidate: 1.7\n  Version table:\n"
            "     1.7 500\n        500 http://apt.pop-os.org/ubuntu noble/main amd64 Packages\n"
            "zsh:\n  Candidate: 5.9\n  Version table:\n"
            "     5.9 500\n        500 http://mirror.example/ubuntu noble/universe amd64 Packages\n"
            "local-only:\n  Candidate: (none)\n"
            "previous:\n  Candidate: (none)\n"
        )

    monkeypatch.setitem(collect.__globals__, "read_command", command)
    args = argparse.Namespace(baseline=[], exclude=[], exclude_file=[], sync_sources=False, key_url=[], verbose=True)
    updated = collect(tmp_path, inventory, source, args)
    assert assignment(updated, "apt_packages")[0] == ["previous", "jq", "zsh"]
    output = capsys.readouterr().out
    assert "Skip unavailable: local-only" in output
    assert "Skip unavailable: jq" not in output
    assert "Warning: repository portability unverified: jq" in output
    assert "Warning: repository portability unverified: zsh" in output
    assert collect(tmp_path, inventory, updated, args) == updated
    capsys.readouterr()
    args.exclude_unverified = True
    assert collect(tmp_path, inventory, source, args) == source
    output = capsys.readouterr().out
    assert "Skip repository portability unverified: jq" in output
    assert "Skip repository portability unverified: zsh" in output
    assert collect(tmp_path, inventory, updated, args) == updated
    assert "Skip unavailable: local-only" in output
    assert "Already configured, unavailable (preserved): previous" in output


def test_pop_distribution_release_metadata():
    """Recognize Ubuntu pockets and Pop archives independently of source syntax."""
    policy = (
        " 500 http://apt.pop-os.org/ubuntu noble/main amd64 Packages\n"
        "     release v=24.04,o=Ubuntu,a=noble,n=noble,l=Ubuntu,c=main,b=amd64\n"
        " 500 http://apt.pop-os.org/ubuntu noble-security/main amd64 Packages\n"
        "     release v=24.04,o=Ubuntu,a=noble-security,n=noble,l=Ubuntu,c=main,b=amd64\n"
        " 1001 http://apt.pop-os.org/release noble/main amd64 Packages\n"
        "     release v=24.04,o=pop-os-release,a=noble,n=noble,l=Pop!_OS Release,c=main,b=amd64\n"
        " 500 http://apt.pop-os.org/proprietary noble/main amd64 Packages\n"
        "     release v=24.04,o=system76,a=noble,n=noble,l=System76,c=main,b=amd64\n"
        " 500 https://download.docker.com/linux/ubuntu noble/stable amd64 Packages\n"
        "     release o=Docker,a=noble,l=Docker CE,c=stable,b=amd64\n"
    )
    assert distribution_indexes(policy, "pop", "noble") == {
        ("http://apt.pop-os.org/ubuntu", "noble/main"),
        ("http://apt.pop-os.org/ubuntu", "noble-security/main"),
        ("http://apt.pop-os.org/release", "noble/main"),
        ("http://apt.pop-os.org/proprietary", "noble/main"),
    }


def test_automatic_public_key_source_import(monkeypatch):
    """Import one public key without URL overrides; repeat sync is unchanged."""
    definitions = list(apt_sources_sync.list_sources(
        "deb [signed-by=/usr/share/keyrings/vendor.gpg] https://vendor.example/deb stable main\n"
    ))
    material = {"public_data": "abcdef", "fingerprints": ["A" * 40]}
    monkeypatch.setattr(apt_sources_sync, "public_key_material", lambda _path: material)
    additions, usable = source_plan("", definitions, SourcePlanOptions(sync=True))
    assert len(additions) == 1
    assert usable == {("https://vendor.example/deb", "stable/main")}
    assert next(iter(additions.values()))["key"]["public_data"] == "abcdef"
    updated = merge_additions("", "apt_sources", additions)
    assert source_plan(updated, definitions, SourcePlanOptions(sync=True)) == ({}, usable)


def test_public_key_rejects_non_key(tmp_path):
    """Non-OpenPGP contents never enter inventory."""
    path = tmp_path / "vendor.gpg"
    path.write_bytes(b"not an OpenPGP key")
    assert apt_sources_sync.public_key_material(str(path)) is None


def test_multiple_keyrings_and_selectors(monkeypatch):
    """All keyrings and exact fingerprint selectors must survive synchronization."""
    fingerprint = "A" * 40 + "!"
    definitions = list(apt_sources_sync.list_sources(
        "deb [signed-by=/etc/apt/keyrings/one.gpg,/usr/share/keyrings/two.asc,"
        + fingerprint + "] https://vendor.example/deb stable main\n"
    ))
    monkeypatch.setattr(apt_sources_sync, "public_key_material",
                        lambda path: {"public_data": "abcdef"} if path.endswith(".gpg") else None)
    assert not source_plan("", definitions, sync=True)[0]
    urls = key_urls(["/usr/share/keyrings/two.asc=https://vendor.example/key.asc"])
    added, usable = source_plan("", definitions, SourcePlanOptions(sync=True, urls=urls))
    entry = next(iter(added.values()))
    assert len(entry["keys"]) == 2
    assert entry["signed_by_fingerprints"] == [fingerprint]
    assert usable == {("https://vendor.example/deb", "stable/main")}
    assert source_plan(merge_additions("", "apt_sources", added), definitions, sync=True,
                       urls=urls) == ({}, usable)


def test_inline_deb822_key_preserves_armor(monkeypatch):
    """Decode Deb822 dot-escaped blank lines and retain the original inline trust."""
    armor = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nYWJj\n-----END PGP PUBLIC KEY BLOCK-----\n"
    text = ("Types: deb\nURIs: https://vendor.example/deb\nSuites: stable\nComponents: main\n"
            "Signed-By:\n" + "".join(" " + (line or ".") + "\n" for line in armor.splitlines()))
    definitions = list(apt_sources_sync.deb822_sources(text))
    assert definitions[0]["inline_key"] == armor
    monkeypatch.setattr(apt_sources_sync, "validate_public_key",
                        lambda data, suffix: {"fingerprints": ["A" * 40]}
                        if data == armor.encode() and suffix == ".asc" else None)
    added, usable = source_plan("", definitions, sync=True)
    assert next(iter(added.values()))["inline_key"] == armor
    assert source_plan(merge_additions("", "apt_sources", added), definitions, SourcePlanOptions(sync=True)) == ({}, usable)


def test_repository_options_and_disabled_sources(monkeypatch, capsys):
    """Retain ordinary fields, including multiline options, without weakening checks."""
    text = ("Types: deb\nURIs: https://vendor.example/deb\nSuites: stable\nComponents: main\n"
            "Signed-By: /etc/apt/keyrings/vendor.gpg\nArchitectures-Remove: i386\n"
            "Languages: en\n de\nBy-Hash: yes\nPDiffs: no\nEnabled: no\n")
    definitions = list(apt_sources_sync.deb822_sources(text))
    assert definitions[0]["enabled"] is False
    assert definitions[0]["repository"]["options"] == {
        "Architectures-Remove": "i386", "Languages": "en de", "By-Hash": "yes", "Pdiffs": "no",
    }
    monkeypatch.setattr(apt_sources_sync, "public_key_material", lambda _path: {"public_data": "abcdef"})
    additions, usable = source_plan("", definitions, sync=True)
    assert not usable
    assert next(iter(additions.values()))["enabled"] is False
    assert not list(apt_sources_sync.deb822_sources(text + "Trusted: yes\n"))
    assert "Trusted" in capsys.readouterr().out
    assert not list(apt_sources_sync.deb822_sources(text + "Check-Date: no\n"))


def test_fingerprint_only_source_import(monkeypatch):
    """Require a scoped export rather than copying all global APT trust."""
    selector = "A" * 40 + "!"
    definitions = list(apt_sources_sync.list_sources(
        "deb [signed-by=" + selector + "] https://vendor.example/deb stable main\n"
    ))
    monkeypatch.setattr(apt_sources_sync, "export_selected_keys",
                        lambda selectors: {"keys": [{"path": "/etc/apt/keyrings/selected.gpg",
                                                     "public_data": "abcd"}]}
                        if selectors == [selector] else None)
    added, usable = source_plan("", definitions, sync=True)
    assert next(iter(added.values()))["signed_by_fingerprints"] == [selector]
    assert source_plan(merge_additions("", "apt_sources", added), definitions, sync=True) == ({}, usable)
