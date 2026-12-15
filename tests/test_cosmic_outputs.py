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
