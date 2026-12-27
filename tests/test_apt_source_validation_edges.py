"""Exercise APT source parser boundaries and isolated public-key verification."""

import os
from pathlib import Path
import subprocess

import pytest

import apt_sources_sync as apt_sync
from apt_sources_sync import SourceOptions, SourcePlanOptions


KEY = "/etc/apt/keyrings/vendor.gpg"
URL = "https://vendor.example/debian"
FINGERPRINT = "A" * 40


@pytest.mark.parametrize("line", [
    f"deb [signed-by={KEY} malformed] {URL} stable main",
    f"deb [signed-by={KEY} signed-by={KEY}] {URL} stable main",
    f"deb [signed-by={KEY}] {URL} bad;suite main",
    f"deb [signed-by={KEY}] {URL} stable bad;component",
    f"deb [signed-by={KEY} arch=amd64;bad] {URL} stable main",
    f"deb [signed-by={KEY} check-date=no] {URL} stable main",
    f"deb [signed-by={KEY} bad_name=yes] {URL} stable main",
    f"deb [signed-by={KEY} valid-until-min=abc] {URL} stable main",
    f"deb [signed-by={KEY} lang=] {URL} stable main",
])
def test_malformed_list_sources_are_not_imported(line):
    assert not list(apt_sync.list_sources(line))


@pytest.mark.parametrize("suffix", [
    "Types: deb\n", "Enabled: maybe\n", "Invalid field\n",
    "Check-Date: no\n", "Architectures: bad;arch\n",
])
def test_invalid_deb822_stanza_is_not_imported(suffix):
    source = f"Types: deb\nURIs: {URL}\nSuites: stable\nSigned-By: {KEY}\n"
    assert not list(apt_sync.deb822_sources(source + suffix))
    assert not list(apt_sync.deb822_sources(" continuation before field\n" + source))


@pytest.mark.parametrize("types", [[], ["rpm"]])
def test_unknown_source_types_are_rejected(types):
    assert apt_sync.source_definition(URL, "stable", SourceOptions(["main"], [], types, KEY)) is None


def test_incomplete_armored_key_is_rejected():
    assert apt_sync.signing_definition("-----BEGIN PGP PUBLIC KEY BLOCK-----\nYWJj") is None


@pytest.mark.parametrize("value", [None, "https://user:secret@vendor.example/key", "https://vendor.example/key?token=abc"])
def test_nonportable_urls_are_rejected(value):
    assert not apt_sync.public_url(value)


def test_key_urls_require_https_and_unique_mapping():
    assert not apt_sync.public_url("http://vendor.example/key", https_only=True)
    with pytest.raises(ValueError, match="Invalid"):
        apt_sync.key_urls([KEY])
    with pytest.raises(ValueError, match="Conflicting"):
        apt_sync.key_urls([KEY + "=https://vendor.example/one", KEY + "=https://vendor.example/two"])


def test_distribution_indexes_discard_unassociated_release_metadata(monkeypatch):
    policy = (
        "500 https://vendor.example/debian stable/main amd64 Packages\n"
        "origin vendor.example\n"
        "release o=Debian,n=stable\n"
        "500 https://other.example/debian stable/main amd64 Packages\n"
        "unexpected\n"
        "release o=Debian,n=stable\n"
    )

    def read(*command):
        assert command == ("env", "LC_ALL=C", "apt-cache", "-o", "Dir::Cache::pkgcache=",
                           "-o", "Dir::Cache::srcpkgcache=", "policy")
        return policy

    monkeypatch.setattr(apt_sync, "read_command", read)
    monkeypatch.setattr(apt_sync.platform, "freedesktop_os_release",
                        lambda: {"ID": "debian", "VERSION_CODENAME": "stable"})
    assert apt_sync.local_distribution_indexes() == {(URL, "stable/main")}
    assert not apt_sync.distribution_indexes(policy, "unknown", "stable")


def test_keyring_reader_refuses_nonregular_missing_and_oversized_files(tmp_path, monkeypatch):
    fifo = tmp_path / "key.gpg"
    os.mkfifo(fifo)
    assert apt_sync.public_key_material(str(fifo)) is None
    assert apt_sync.public_key_material(str(tmp_path / "missing.gpg")) is None
    monkeypatch.setattr(apt_sync.subprocess, "run", lambda *_a, **_kw: pytest.fail("Unexpected GnuPG call"))
    assert apt_sync.validate_public_key(b"", ".gpg") is None
    assert apt_sync.validate_public_key(b"x" * (1024 * 1024 + 1), ".gpg") is None


@pytest.mark.parametrize("packets, fingerprints, suffix, accepted", [
    (b":public key packet:\n", [FINGERPRINT], ".gpg", True),
    (b":public key packet:\n:signature packet:\n", [FINGERPRINT], ".asc", False),
    (b":secret key packet:\n", [], ".gpg", False),
    (b":public key packet:\n:secret key packet:\n", [], ".gpg", False),
    (b"unrecognized", [], ".gpg", False),
    (b":public key packet:\n", [], ".gpg", False),
    (b":public key packet:\n", ["invalid"], ".gpg", False),
], ids=["valid", "wrong-armor", "secret", "mixed", "unknown", "no-fingerprint", "bad-fingerprint"])
def test_public_packet_validation_is_isolated(monkeypatch, packets, fingerprints, suffix, accepted):
    homes = []
    calls = []

    def run(command, **kwargs):
        assert command[:2] == ["gpg", "--no-options"]
        assert command[2] == "--homedir"
        home = Path(command[3])
        assert home.is_dir()
        homes.append(home)
        assert kwargs["input"] == b"synthetic-packet"
        assert kwargs["check"] and kwargs["capture_output"]
        calls.append(command[-1])
        if command[-1] == "--list-packets":
            return subprocess.CompletedProcess(command, 0, packets)
        assert command[-2:] == ["--with-colons", "--show-keys"]
        rows = b"".join(b"fpr:::::::::" + item.encode() + b":\n" for item in fingerprints)
        return subprocess.CompletedProcess(command, 0, rows)

    monkeypatch.setattr(apt_sync.subprocess, "run", run)
    result = apt_sync.validate_public_key(b"synthetic-packet", suffix)
    assert calls[0] == "--list-packets"
    assert all(not home.exists() for home in homes)
    assert result == ({"public_data": b"synthetic-packet".hex(), "fingerprints": fingerprints} if accepted else None)


def test_failed_gpg_command_is_rejected(monkeypatch):
    def run(command, **_kwargs):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(apt_sync.subprocess, "run", run)
    assert apt_sync.validate_public_key(b"synthetic", ".gpg") is None


@pytest.mark.parametrize("export_result", ["valid", "missing", "wrong-fingerprint", "invalid-bundle", "error"])
def test_global_fingerprint_export_preserves_only_requested_keys(tmp_path, monkeypatch, export_result):
    trusted = tmp_path / "trusted.gpg"
    trusted.write_bytes(b"synthetic-trust")
    folder = tmp_path / "trusted.gpg.d"
    folder.mkdir()
    (folder / "invalid.asc").write_bytes(b"invalid")
    (folder / "directory.gpg").mkdir()
    locations = {"/etc/apt/trusted.gpg": trusted, "/etc/apt/trusted.gpg.d": folder}
    monkeypatch.setattr(apt_sync, "Path", lambda path: locations[path])
    monkeypatch.setattr(apt_sync, "public_key_material",
                        lambda path: {"public_data": b"synthetic-trust".hex()} if path == str(trusted) else None)
    imported = []
    exported = []
    homes = []

    def run(command, **kwargs):
        assert command[:3] == ["gpg", "--no-options", "--homedir"]
        homes.append(Path(command[3]))
        assert homes[-1].is_dir()
        if command[-1] == "--import":
            imported.append(kwargs["input"])
            return subprocess.CompletedProcess(command, 0, b"")
        assert command[-2:] == ["--export", FINGERPRINT]
        exported.append(command[-1])
        if export_result == "error":
            raise subprocess.CalledProcessError(1, command)
        return subprocess.CompletedProcess(command, 0, b"" if export_result == "missing" else b"selected")

    validated = []

    def validate(data, suffix):
        assert suffix == ".gpg"
        validated.append(data)
        if not data or (export_result == "invalid-bundle" and len(validated) > 1):
            return None
        return {"public_data": data.hex(), "fingerprints": ["B" * 40 if export_result == "wrong-fingerprint" else FINGERPRINT]}

    monkeypatch.setattr(apt_sync.subprocess, "run", run)
    monkeypatch.setattr(apt_sync, "validate_public_key", validate)
    result = apt_sync.export_selected_keys([FINGERPRINT + "!"])
    assert imported == [b"synthetic-trust"]
    assert exported == [FINGERPRINT]
    assert all(not home.exists() for home in homes)
    if export_result == "valid":
        assert len(result["keys"]) == 1
        assert result["keys"][0]["fingerprints"] == [FINGERPRINT]
        assert result["keys"][0]["public_data"] == b"selected".hex()
        assert result["keys"][0]["path"].startswith("/etc/apt/keyrings/pyinfra-selected-")
    else:
        assert result is None


def test_source_plan_refuses_invalid_configuration_and_preserves_known_sources(monkeypatch):
    definition = apt_sync.source_definition(URL, "stable", SourceOptions([], [], ["deb"], KEY))
    assert apt_sync.repository_indexes(definition) == {(URL, "stable")}
    source_only = apt_sync.source_definition(URL, "stable", SourceOptions([], [], ["deb-src"], KEY))
    assert not apt_sync.repository_indexes(source_only)
    with pytest.raises(ValueError, match="must be a mapping"):
        apt_sync.source_plan("apt_sources = []", [definition])
    monkeypatch.setattr(apt_sync, "public_key_material", lambda _path: pytest.fail("Unexpected key read"))
    assert apt_sync.source_plan("", [definition], SourcePlanOptions(sync=True, distro_indexes={(URL, "stable")})) == ({}, {(URL, "stable")})
    disabled = {**definition, "enabled": False}
    assert apt_sync.source_plan(f"apt_sources = {{'vendor': {disabled!r}}}", [definition], SourcePlanOptions(sync=True)) == ({}, set())
    assert apt_sync.import_signing({"keys": []}, {}, {}) is None
    assert apt_sync.import_signing({"inline_key": "é"}, {}, {}) is None
    monkeypatch.setattr(apt_sync, "validate_public_key", lambda *_args: None)
    assert apt_sync.import_signing({"inline_key": "invalid armor"}, {}, {}) is None


def test_source_parsers_ignore_unmanaged_lines_and_unrestricted_signing():
    assert not list(apt_sync.list_sources(f"# comment\n\ndeb {URL} stable main\n"))
    assert not list(apt_sync.list_sources(f"deb [arch=amd64] {URL} stable main\n"))
    assert apt_sync.signing_definition(f"{KEY} unexpected") is None
    stanza = f"# comment\nTypes: deb\nURIs: {URL}\nSuites: stable\nSigned-By: {KEY}\n"
    assert len(list(apt_sync.deb822_sources(stanza))) == 1


def test_source_plan_reuses_key_material_and_never_overwrites_occupied_name(monkeypatch):
    first = apt_sync.source_definition(URL, "stable", ["main"], [], ["deb"], KEY)
    second = apt_sync.source_definition(URL, "testing", ["main"], [], ["deb"], KEY)
    reads = []

    def material(path):
        assert path == KEY
        reads.append(path)
        return {"public_data": "abcdef", "fingerprints": [FINGERPRINT]}

    monkeypatch.setattr(apt_sync, "public_key_material", material)
    additions, usable = apt_sync.source_plan("", [first, second], SourcePlanOptions(sync=True))
    assert reads == [KEY]
    assert usable == {(URL, "stable/main"), (URL, "testing/main")}
    assert len(additions) == 2
    first_name = next(name for name, source in additions.items()
                      if source["repository"]["distribution"] == "stable")
    reads.clear()
    reserved = f"apt_sources = {{{first_name!r}: {second!r}}}"
    assert apt_sync.source_plan(reserved, [first], SourcePlanOptions(sync=True)) == ({}, set())
    assert not reads
