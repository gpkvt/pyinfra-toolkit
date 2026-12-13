"""Verify shared sync helpers preserve data, reject races and redact sensitive output."""

import os
from pathlib import Path

import pytest

import sync_common as sync


def test_atomic_write_noop_and_unsafe_destinations(tmp_path, monkeypatch):
    path = tmp_path / "inventory.py"
    path.write_bytes(b"old")
    original = path.stat()
    sync.atomic_write(path, b"old", b"old")
    assert path.stat().st_ino == original.st_ino
    assert path.stat().st_mtime_ns == original.st_mtime_ns
    link = tmp_path / "link.py"
    link.symlink_to(path)
    for target in (link, tmp_path):
        with pytest.raises(ValueError, match="nonregular"):
            sync.atomic_write(target, b"old", b"new")
    monkeypatch.setattr(sync.os, "getuid", lambda: original.st_uid + 1)
    with pytest.raises(ValueError, match="belong to the current user"):
        sync.atomic_write(path, b"old", b"new")
    assert path.read_bytes() == b"old"


def test_atomic_write_preserves_group_when_new_file_has_different_group(tmp_path, monkeypatch):
    path = tmp_path / "inventory.py"
    path.write_bytes(b"old")
    path.chmod(0o640)
    original = path.stat()
    fstat = os.fstat
    changes = []

    def different_group(fd):
        result = list(fstat(fd))
        result[5] += 1  # st_gid in the POSIX stat result
        return os.stat_result(result)

    def set_group(fd, uid, gid):
        assert fstat(fd).st_uid == original.st_uid
        changes.append((uid, gid))

    monkeypatch.setattr(sync.os, "fstat", different_group)
    monkeypatch.setattr(sync.os, "fchown", set_group)
    sync.atomic_write(path, b"old", b"new")
    assert changes == [(-1, original.st_gid)]
    assert path.read_bytes() == b"new"
    assert path.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("change", ["rewrite", "symlink"])
def test_atomic_write_preserves_concurrent_destination(tmp_path, monkeypatch, change):
    path = tmp_path / "inventory.py"
    path.write_bytes(b"old")
    other = tmp_path / "other.py"
    other.write_bytes(b"unrelated")
    read_bytes = Path.read_bytes
    is_symlink = Path.is_symlink
    checks = []

    def changed(target):
        if target == path:
            checks.append(target)
            if len(checks) == 2:
                if change == "symlink":
                    path.unlink()
                    path.symlink_to(other)
                else:
                    path.write_bytes(b"concurrent")
        return is_symlink(target)

    monkeypatch.setattr(Path, "is_symlink", changed)
    with pytest.raises(ValueError, match="changed during"):
        sync.atomic_write(path, b"old", b"new")
    assert read_bytes(path) == (b"unrelated" if change == "symlink" else b"concurrent")
    assert other.read_bytes() == b"unrelated"
    assert not list(tmp_path.glob(".pyinfra-vscodium-*"))


def test_repository_root_fallback_is_read_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "is_dir", lambda _path: False)
    assert sync.repository_root() == tmp_path


def test_inventory_mapping_uses_literal_annotated_assignment_only():
    source = "raise RuntimeError('must not execute')\nother = undefined()\nvscodium: dict = {'settings': {}}\n"
    assert sync.inventory_mapping(source, "vscodium") == {"settings": {}}
    assert sync.inventory_mapping(source, "absent") == {}
    assert set(sync.sync_expressions(source)) == {"vscodium"}


def test_extension_reports_filter_unsafe_values_and_normalize_only_existing(capsys):
    sync.report_extensions(["vendor.old"], ["vendor.new", "https://private.example/token=synthetic"])
    output = capsys.readouterr().out
    assert "Add: vendor.new" in output
    assert "Remove: vendor.old" in output
    assert "private.example" not in output
    sync.report_extensions(["vendor.new"], ["vendor.new"], normalize=True)
    assert "Normalize capitalization" not in capsys.readouterr().out
    sync.report_mapping("Settings", {}, {"bad\nkey": 1}, show_keys=True)
    assert "Add: [key redacted]" in capsys.readouterr().out


def test_repository_extension_manifests_validate_identity(tmp_path):
    folder = tmp_path / "vscode/example"
    folder.mkdir(parents=True)
    manifest = folder / "package.json"
    manifest.write_text('{"publisher":"example","name":"ignored"}', encoding="utf-8")
    assert not sync.repository_extension_ids(tmp_path)
    manifest.write_text('{"publisher":"bad name","name":"tool","engines":{"vscode":"*"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid extension identity"):
        sync.repository_extension_ids(tmp_path)


def test_reports_summarize_inline_public_keys_and_nonliteral_settings(capsys):
    armor = "-----BEGIN PGP PUBLIC KEY BLOCK-----\nsynthetic-public-material\n-----END PGP PUBLIC KEY BLOCK-----"
    before = "apt_packages = ['old', 'keep']\nufw = {'rule': {'action': 'Allow', 'rule': '22/tcp'}}\nkeyboard = {}\n"
    after = f"apt_packages = ['keep']\napt_sources = {{'vendor': {{'inline_key': {armor!r}}}}}\nufw = {{}}\n"
    sync.report_inventory_changes(before, after, diff=True)
    output = capsys.readouterr().out
    assert "- 'old'" in output
    assert "- rule: Allow 22/tcp" in output
    assert "- [empty]" in output
    assert "inline public key:" in output and "SHA-256" in output
    assert "synthetic-public-material" not in output
    sync.report_inventory_changes("hostname = unknown()", "hostname = another()", diff=True)
    assert "hostname: changed (nonliteral value hidden)" in capsys.readouterr().out
    assert not sync.sensitive_changes("", "hostname = unknown()")
    assert sync.display_value(("ufw", "rule"), {"action": True, "rule": 22}) == "{'action': True, 'rule': 22}"


@pytest.mark.parametrize("value", [["token=synthetic-secret-294"], ("token=synthetic-secret-294",),
                                  {"token=synthetic-secret-294"}], ids=["list", "tuple", "set"])
def test_secret_markers_are_detected_recursively(value):
    assert sync.contains_secret(value)


def test_new_sensitive_list_items_are_withheld_but_existing_items_preserved(tmp_path, capsys):
    old = "apt_packages = ['token=synthetic-old-294']\n"
    new = "apt_packages = ['token=synthetic-old-294', 'token=synthetic-new-294']\n"
    path = tmp_path / "inventory.py"
    path.write_text(old, encoding="utf-8")
    assert sync.sensitive_changes(old, new) == {"apt_packages.[2]": "token=synthetic-new-294"}
    with pytest.raises(ValueError, match="Sensitive"):
        sync.finish(path, old, new, True)
    assert path.read_text(encoding="utf-8") == old
    output = capsys.readouterr().out
    assert "synthetic-old-294" not in output
    assert "synthetic-new-294" not in output


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_interrupted_secret_confirmation_never_discloses_values(monkeypatch, capsys, error):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    def interrupted(_prompt):
        raise error

    monkeypatch.setattr("builtins.input", interrupted)
    sync.report_sensitive({"example": "synthetic-hidden-294"})
    output = capsys.readouterr().out
    assert "Values hidden" in output
    assert "synthetic-hidden-294" not in output


def test_empty_mapping_diff_and_equal_sensitive_values_are_semantic_noops(capsys):
    sync.report_inventory_changes("", "keyboard = {}\n", diff=True)
    assert "+ [empty]" in capsys.readouterr().out
    sync.report_inventory_changes("hostnames = {'192.0.2.1': ['example']}\n", "", diff=True)
    assert "'example'" in capsys.readouterr().out
    assert not list(sync.find_sensitive("token=synthetic-unchanged", "token=synthetic-unchanged", ("hostname",)))
