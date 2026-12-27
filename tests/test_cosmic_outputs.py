"""Test saved COSMIC display groups without changing live display state."""

import io
import json
import os
from pathlib import Path
import sys

import pytest

from helpers import cosmic_outputs as outputs


FIRST = '[(connector: "DP-1", make: "Example", model: "Panel")]'
SECOND = '[(connector: "eDP-1", make: "Example", model: "Laptop")]'
SETTINGS = '[(mode: ((1920,1080), Some(60000)), vrr: true, scale: 1.0, transform: Normal, position: (0,0), enabled: true)]'
SOURCE = f"(config: {{\n{FIRST}: {SETTINGS},\n// keep\n{SECOND}: {SETTINGS},\n}},)\n"


def test_merge_only_matching_group():
    changed = SETTINGS.replace("scale: 1.0", "scale: 1.5")
    entry = {"outputs": FIRST, "settings": changed}
    updated = outputs.merge(SOURCE, [entry])
    assert updated == SOURCE.replace(f"{FIRST}: {SETTINGS}", f"{FIRST}: {changed}")
    assert outputs.merge(updated, [entry]) == updated
    assert len(outputs.discover(updated)) == 2


@pytest.mark.parametrize("entry", [
    {"outputs": FIRST.replace("DP-1", "HDMI-1"), "settings": SETTINGS},
    {"outputs": FIRST, "settings": SETTINGS.replace("enabled: true", "enabled: false")},
    {"outputs": FIRST, "settings": SETTINGS.replace("scale: 1.0", "scale: 0.0")},
    {"outputs": FIRST, "settings": SETTINGS + " extra"},
])
def test_invalid_or_unknown_layout(entry):
    with pytest.raises(ValueError):
        outputs.merge(SOURCE, [entry])


def test_reconcile_requires_stopped_compositor(tmp_path, monkeypatch):
    path = tmp_path / "outputs.ron"
    path.write_text(SOURCE, encoding="utf-8")
    entry = {"outputs": FIRST, "settings": SETTINGS.replace("scale: 1.0", "scale: 1.5")}
    monkeypatch.setattr(outputs, "compositor_running", lambda: True)
    assert outputs.reconcile(path, [entry])
    with pytest.raises(ValueError, match="Log out"):
        outputs.reconcile(path, [entry], apply=True)
    assert path.read_text(encoding="utf-8") == SOURCE
    monkeypatch.setattr(outputs, "compositor_running", lambda: False)
    assert outputs.reconcile(path, [entry], apply=True)
    assert not outputs.reconcile(path, [entry], apply=True)


def test_seed_requires_reviewed_hardware(tmp_path, monkeypatch):
    path = tmp_path / "state" / "outputs.ron"
    entry = {"outputs": FIRST, "settings": SETTINGS}
    fingerprints = {"DP-1": "a" * 64}
    monkeypatch.setattr(outputs, "connected_displays", lambda: {"DP-1": ("a" * 64, {"1920x1080"})})
    monkeypatch.setattr(outputs, "compositor_running", lambda: False)
    assert outputs.reconcile(path, [entry], fingerprints=fingerprints)
    assert not path.parent.exists()
    assert outputs.reconcile(path, [entry], apply=True, fingerprints=fingerprints)
    assert outputs.discover(path.read_text(encoding="utf-8")) == [entry]
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.stat().st_mtime_ns
    assert not outputs.reconcile(path, [entry], apply=True, fingerprints=fingerprints)
    assert path.stat().st_mtime_ns == before


@pytest.mark.parametrize("hardware", [
    {},
    {"DP-1": ("b" * 64, {"1920x1080"})},
    {"DP-1": ("a" * 64, {"1024x768"})},
    {"DP-1": ("a" * 64, {"1920x1080"}), "DP-2": ("b" * 64, {"1920x1080"})},
])
def test_seed_refuses_uncertain_hardware(tmp_path, monkeypatch, hardware):
    path = tmp_path / "state" / "outputs.ron"
    monkeypatch.setattr(outputs, "connected_displays", lambda: hardware)
    with pytest.raises(ValueError):
        outputs.reconcile(path, [{"outputs": FIRST, "settings": SETTINGS}], apply=True,
                          fingerprints={"DP-1": "a" * 64})
    assert not path.parent.exists()


def test_seed_refuses_running_session(tmp_path, monkeypatch):
    path = tmp_path / "state" / "outputs.ron"
    monkeypatch.setattr(outputs, "connected_displays", lambda: {"DP-1": ("a" * 64, {"1920x1080"})})
    monkeypatch.setattr(outputs, "compositor_running", lambda: True)
    with pytest.raises(ValueError, match="Log out"):
        outputs.reconcile(path, [{"outputs": FIRST, "settings": SETTINGS}], apply=True,
                          fingerprints={"DP-1": "a" * 64})
    assert not path.parent.exists()


def test_connected_displays_reads_only_connected_connectors(tmp_path):
    connected = tmp_path / "card0-DP-1"
    connected.mkdir()
    (connected / "status").write_text("connected\n", encoding="ascii")
    (connected / "edid").write_bytes(bytes.fromhex("00ffffffffffff00") + bytes(120))
    (connected / "modes").write_text("1920x1080\n", encoding="ascii")
    disconnected = tmp_path / "card0-DP-2"
    disconnected.mkdir()
    (disconnected / "status").write_text("disconnected\n", encoding="ascii")
    result = outputs.connected_displays(tmp_path)
    assert set(result) == {"DP-1"}
    assert len(result["DP-1"][0]) == 64
    assert result["DP-1"][1] == {"1920x1080"}



def valid_settings():
    return [{"mode": [[1920, 1080], ("Some", 60000)], "scale": 1.0,
             "transform": ("enum", "Normal"), "position": [0, 0]}]


@pytest.mark.parametrize("source", [
    "(config: {[(connector: \"DP-1\", make: \"Example\", model: \"Panel\")]: [1]}) trailing",
    "(config: {(connector: \"DP-1\", make: \"Example\", model: \"Panel\"): [1]})",
    "(config: {[(connector: \"DP-1\", make: \"Example\", model: \"Panel\")]: [1],}) garbage",
    "(config: {[(connector: \"DP-1\", make: \"Example\", model: \"Panel\")]: [1]}) @",
])
def test_reader_rejects_unconsumed_or_unsupported_source(source):
    with pytest.raises(ValueError):
        outputs.parse_file(source)


def test_reader_supports_comments_scalars_wrappers_and_scientific_numbers():
    reader = outputs.Reader('// leading comment\n(Some(1.25e2), None, true, "escaped\\\"value") /* trailing */')
    assert reader.value() == [("Some", 125.0), None, True, 'escaped"value']
    assert not reader.peek()


@pytest.mark.parametrize("source", [
    "(duplicate: 1, duplicate: 2)",
    "(missing_separator: 1 another: 2)",
    "[1 2]",
    "[" * 32 + "0" + "]" * 32,
    "(field: 1) unsupported!",
])
def test_reader_rejects_duplicate_fields_missing_delimiters_depth_and_gaps(source):
    with pytest.raises(ValueError):
        reader = outputs.Reader(source)
        reader.value()


@pytest.mark.parametrize("hardware", [
    None,
    [],
    [{}],
    [{"connector": "DP-1", "make": "Example"}],
    [{"connector": "DP-1", "make": "Example", "model": "Panel", "extra": "x"}],
    [{"connector": "DP-1", "make": "Example", "model": "Panel"},
     {"connector": "DP-1", "make": "Other", "model": "Panel"}],
    [{"connector": "DP-1", "make": "Example", "model": "bad\x00model"}],
])
def test_identity_rejects_invalid_or_ambiguous_hardware(hardware):
    with pytest.raises(ValueError):
        outputs.identity(hardware)


def test_identity_enforces_group_size_limit():
    group = [{"connector": f"DP-{index}", "make": "Example", "model": "Panel"} for index in range(33)]
    with pytest.raises(ValueError, match="output group"):
        outputs.identity(group)


@pytest.mark.parametrize(("mutation", "message"), [
    (lambda value: value.update(mode=[1, 2]), "mode"),
    (lambda value: value.update(mode=[[1920, True], None]), "mode"),
    (lambda value: value.update(scale=float("nan")), "scale"),
    (lambda value: value.update(scale=float("inf")), "scale"),
    (lambda value: value.update(scale=True), "scale"),
    (lambda value: value.update(position=[-1, 0]), "position"),
    (lambda value: value.update(transform=("enum", "Unknown")), "position or transform"),
    (lambda value: value.update(enabled="yes"), "output state"),
    (lambda value: value.update(vrr="force"), "adaptive sync"),
    (lambda value: value.update(vrr=("enum", "unknown")), "adaptive sync"),
    (lambda value: value.update(max_bpc=5), "output option"),
    (lambda value: value.update(xwayland_primary=1), "output option"),
])
def test_validate_group_rejects_invalid_output_options(mutation, message):
    config = valid_settings()[0]
    mutation(config)
    with pytest.raises(ValueError, match=message):
        outputs.validate_group([{"connector": "DP-1", "make": "Example", "model": "Panel"}], [config])


def test_validate_group_requires_enabled_output_and_valid_mirror_target():
    first = {"connector": "DP-1", "make": "Example", "model": "Panel"}
    second = {"connector": "DP-2", "make": "Example", "model": "Panel"}
    configs = [valid_settings()[0].copy(), valid_settings()[0].copy()]
    configs[0]["enabled"] = False
    configs[1]["enabled"] = False
    with pytest.raises(ValueError, match="enabled output"):
        outputs.validate_group([first, second], configs)
    configs[0]["enabled"] = True
    configs[1]["enabled"] = ("mirroring", "DP-9")
    with pytest.raises(ValueError, match="valid mirrors"):
        outputs.validate_group([first, second], configs)


def test_validate_group_accepts_optional_vrr_and_mirroring_modes():
    first = {"connector": "DP-1", "make": "Example", "model": "Panel"}
    second = {"connector": "DP-2", "make": "Example", "model": "Panel"}
    configs = [valid_settings()[0].copy(), valid_settings()[0].copy()]
    configs[0].update(vrr=("enum", "force"), max_bpc=("Some", 10), xwayland_primary=True)
    configs[1]["enabled"] = ("mirroring", "DP-1")
    assert len(outputs.validate_group([first, second], configs)) == 2


def test_parse_file_rejects_duplicate_groups_and_malformed_layouts():
    duplicate = f"(config: {{{FIRST}: {SETTINGS}, {FIRST}: {SETTINGS}}},)"
    with pytest.raises(ValueError, match="Duplicate COSMIC"):
        outputs.parse_file(duplicate)
    with pytest.raises(ValueError):
        outputs.parse_file("(config: {")
    with pytest.raises(ValueError, match="Unexpected trailing"):
        outputs.parse_file(f"(config: {{{FIRST}: {SETTINGS}}},) trailing")


@pytest.mark.parametrize("entries", [
    None,
    [{}],
    [{"outputs": FIRST}],
    [{"outputs": 1, "settings": SETTINGS}],
    [{"outputs": "x" * 65537, "settings": SETTINGS}],
    [{"outputs": FIRST + " suffix", "settings": SETTINGS}],
    [{"outputs": FIRST, "settings": SETTINGS + " suffix"}],
    [{"outputs": FIRST, "settings": SETTINGS}, {"outputs": FIRST, "settings": SETTINGS}],
])
def test_reviewed_rejects_invalid_or_duplicate_entries(entries):
    with pytest.raises(ValueError):
        outputs.reviewed(entries)


def test_safe_read_rejects_symlink_hardlink_foreign_owner_and_oversized_file(tmp_path, monkeypatch):
    target = tmp_path / "outputs.ron"
    target.write_text(SOURCE, encoding="utf-8")
    linked = tmp_path / "linked.ron"
    linked.symlink_to(target)
    with pytest.raises(ValueError, match="Unsafe COSMIC output file"):
        outputs.safe_read(linked)
    hardlink = tmp_path / "hardlink.ron"
    os.link(target, hardlink)
    with pytest.raises(ValueError, match="Unsafe COSMIC output file"):
        outputs.safe_read(target)
    hardlink.unlink()
    monkeypatch.setattr(outputs.os, "getuid", lambda: target.stat().st_uid + 1)
    with pytest.raises(ValueError, match="Unsafe COSMIC output file"):
        outputs.safe_read(target)


def test_safe_read_rejects_symlink_ancestor_and_large_state(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    path = link / "outputs.ron"
    path.write_text(SOURCE, encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe COSMIC state path"):
        outputs.safe_read(path)
    large = tmp_path / "large.ron"
    large.write_bytes(b"x" * (2**20 + 1))
    with pytest.raises(ValueError, match="Unsafe COSMIC output file"):
        outputs.safe_read(large)


def test_connected_displays_rejects_missing_root_unknown_status_and_invalid_edid(tmp_path):
    with pytest.raises(ValueError, match="hardware information"):
        outputs.connected_displays(tmp_path / "missing")
    unknown = tmp_path / "card0-DP-1"
    unknown.mkdir()
    (unknown / "status").write_text("unknown\n", encoding="ascii")
    with pytest.raises(ValueError, match="Unknown DRM"):
        outputs.connected_displays(tmp_path)
    (unknown / "status").write_text("connected\n", encoding="ascii")
    (unknown / "edid").write_bytes(b"short")
    with pytest.raises(ValueError, match="monitor identity"):
        outputs.connected_displays(tmp_path)


@pytest.mark.parametrize("edid", [
    bytes(128),
    bytes.fromhex("00ffffffffffff00") + bytes(119),
    bytes.fromhex("00ffffffffffff00") + bytes(256),
])
def test_connected_displays_rejects_malformed_and_duplicate_monitor_identity(tmp_path, edid):
    connector = tmp_path / "card0-DP-1"
    connector.mkdir()
    (connector / "status").write_text("connected\n", encoding="ascii")
    (connector / "edid").write_bytes(edid)
    (connector / "modes").write_text("1920x1080\n", encoding="ascii")
    with pytest.raises(ValueError, match="monitor identity"):
        outputs.connected_displays(tmp_path)


def test_connected_displays_rejects_duplicate_connector_names(tmp_path):
    for card in ("card0", "card1"):
        connector = tmp_path / f"{card}-DP-1"
        connector.mkdir()
        (connector / "status").write_text("connected\n", encoding="ascii")
        (connector / "edid").write_bytes(bytes.fromhex("00ffffffffffff00") + bytes(120))
        (connector / "modes").write_text("1920x1080\n", encoding="ascii")
    with pytest.raises(ValueError, match="monitor identity"):
        outputs.connected_displays(tmp_path)


def test_compositor_running_checks_only_owned_processes(tmp_path, monkeypatch):
    process = tmp_path / "123"
    process.mkdir()
    (process / "comm").write_text("cosmic-comp\n", encoding="ascii")
    original = Path.iterdir

    def fake_iterdir(path):
        if path == Path("/proc"):
            return iter([process])
        return original(path)

    monkeypatch.setattr(Path, "iterdir", fake_iterdir)
    assert outputs.compositor_running()
    (process / "comm").write_text("unrelated\n", encoding="ascii")
    assert not outputs.compositor_running()


def test_create_seed_preview_and_compositor_guard_are_read_only(tmp_path, monkeypatch):
    path = tmp_path / "state" / "outputs.ron"
    entries = [{"outputs": FIRST, "settings": SETTINGS}]
    fingerprints = {"DP-1": "a" * 64}
    monkeypatch.setattr(outputs, "seed_layout", lambda *_args: b"synthetic-layout")
    assert outputs.create_seed(path, entries, fingerprints, apply=False)
    assert not path.parent.exists()
    monkeypatch.setattr(outputs, "compositor_running", lambda: True)
    with pytest.raises(ValueError, match="Log out"):
        outputs.create_seed(path, entries, fingerprints, apply=True)
    assert not path.parent.exists()


def test_create_seed_cleans_staged_file_when_session_changes(tmp_path, monkeypatch):
    path = tmp_path / "state" / "outputs.ron"
    entries = [{"outputs": FIRST, "settings": SETTINGS}]
    fingerprints = {"DP-1": "a" * 64}
    monkeypatch.setattr(outputs, "seed_layout", lambda *_args: b"synthetic-layout")
    states = iter([False, True])
    monkeypatch.setattr(outputs, "compositor_running", lambda: next(states))
    with pytest.raises(ValueError, match="session changed"):
        outputs.create_seed(path, entries, fingerprints, apply=True)
    assert not path.exists()
    assert not list(path.parent.glob(".pyinfra-outputs-*"))


def test_create_seed_does_not_replace_concurrent_file(tmp_path, monkeypatch):
    path = tmp_path / "state" / "outputs.ron"
    entries = [{"outputs": FIRST, "settings": SETTINGS}]
    fingerprints = {"DP-1": "a" * 64}
    monkeypatch.setattr(outputs, "seed_layout", lambda *_args: b"synthetic-layout")
    monkeypatch.setattr(outputs, "compositor_running", lambda: False)

    def concurrent_link(_temporary, destination):
        destination.write_bytes(b"concurrent-state")
        raise FileExistsError(destination)

    monkeypatch.setattr(outputs.os, "link", concurrent_link)
    with pytest.raises(FileExistsError):
        outputs.create_seed(path, entries, fingerprints, apply=True)
    assert path.read_bytes() == b"concurrent-state"
    assert not list(path.parent.glob(".pyinfra-outputs-*"))


def test_reconcile_preserves_concurrent_external_change(tmp_path, monkeypatch):
    path = tmp_path / "outputs.ron"
    path.write_text(SOURCE, encoding="utf-8")
    entry = {"outputs": FIRST, "settings": SETTINGS.replace("scale: 1.0", "scale: 1.5")}
    original = outputs.safe_read
    calls = 0

    def changed_before_commit(target):
        nonlocal calls
        calls += 1
        if calls == 2:
            path.write_text("external concurrent update", encoding="utf-8")
        return original(target)

    monkeypatch.setattr(outputs, "safe_read", changed_before_commit)
    monkeypatch.setattr(outputs, "compositor_running", lambda: False)
    with pytest.raises(ValueError, match="changed during deployment"):
        outputs.reconcile(path, [entry], apply=True)
    assert path.read_text(encoding="utf-8") == "external concurrent update"
    assert not list(tmp_path.glob(".pyinfra-outputs-*"))


def test_main_reports_only_generic_errors_and_supports_seed_payload(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["cosmic-outputs", "status", str(tmp_path / "outputs.ron")])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps([{"outputs": FIRST, "settings": SETTINGS}])))
    calls = []
    monkeypatch.setattr(outputs, "reconcile", lambda path, entries, apply=False, fingerprints=None:
                        calls.append((path, entries, apply, fingerprints)) or True)
    assert outputs.main() == 0
    assert calls[0][2:] == (False, None)
    assert capsys.readouterr().out == "needed\n"

    monkeypatch.setattr(sys, "argv", ["cosmic-outputs", "apply", str(tmp_path / "outputs.ron")])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"entries": [], "fingerprints": {}})))
    assert outputs.main() == 0
    assert calls[1][2:] == (True, {})

    monkeypatch.setattr(sys, "argv", ["cosmic-outputs", "invalid", str(tmp_path / "outputs.ron")])
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert outputs.main() == 1
    error = capsys.readouterr().err
    assert "COSMIC display management failed" in error and "Traceback" not in error
