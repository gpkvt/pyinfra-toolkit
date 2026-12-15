"""Test saved COSMIC display groups without changing live display state."""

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
