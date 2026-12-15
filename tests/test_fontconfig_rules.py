"""Verify conditional Fontconfig preferences without touching the workstation."""

import json
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from helpers.portable_preferences import normalize, reconcile, render, selected_preferences, target_source


RULES = [
    {"target": "font", "tests": [
        {"name": "family", "compare": "eq", "value": "Noto Sans"},
        {"name": "pixelsize", "compare": "less_eq", "value": 14.5},
    ], "edits": {"hinting": False, "rgba": "rgb"}},
    {"target": "pattern", "tests": [
        {"name": "lang", "compare": "contains", "value": "de-DE"},
    ], "edits": {"antialias": True}},
]


def test_font_rules_roundtrip_and_order(tmp_path):
    options = {"hinting": True, "aliases": {"Arial": ["Liberation Sans"]}, "rules": RULES}
    source = render("fontconfig", options)
    assert selected_preferences("fontconfig", source) == options
    matches = ET.fromstring(source).findall("match")
    assert [match.get("target") for match in matches] == ["font", "font", "pattern"]
    assert [test.get("name") for test in matches[1].findall("test")] == ["family", "pixelsize"]
    assert matches[1].findall("test")[1].findtext("double") == "14.5"
    path = tmp_path / "fontconfig" / "managed.conf"
    assert reconcile(path, "fontconfig", options)
    assert not path.parent.exists()
    assert reconcile(path, "fontconfig", options, apply=True)
    before = path.stat().st_mtime_ns
    assert not reconcile(path, "fontconfig", options, apply=True)
    assert path.stat().st_mtime_ns == before
    assert path.read_text(encoding="utf-8") == source


@pytest.mark.parametrize("test", [
    {"name": "family", "compare": "less", "value": "Noto Sans"},
    {"name": "family", "compare": "eq", "value": "<unsafe>"},
    {"name": "dpi", "compare": "eq", "value": True},
    {"name": "size", "compare": "eq", "value": float("nan")},
    {"name": "lang", "compare": "contains", "value": "de/path"},
    {"name": "file", "compare": "eq", "value": "font.ttf"},
])
def test_font_rules_reject_invalid_predicates(test):
    with pytest.raises(ValueError):
        normalize({"fontconfig": {"rules": [{"target": "font", "tests": [test], "edits": {"hinting": True}}]}})


@pytest.mark.parametrize("edits", [{}, {"family": "Other"}, {"hinting": 1}, {"rgba": "unknown"}])
def test_font_rules_reject_invalid_edits(edits):
    with pytest.raises(ValueError):
        normalize({"fontconfig": {"rules": [{**RULES[0], "edits": edits}]}})


def test_font_rules_skip_entire_unsupported_match():
    source = render("fontconfig", {"rules": RULES})
    source = source.replace('<test name="pixelsize"', '<test qual="all" name="pixelsize"')
    assert selected_preferences("fontconfig", source) == {"rules": [RULES[1]]}


def test_font_rules_refuse_unowned_configuration(tmp_path):
    path = tmp_path / "managed.conf"
    original = "<fontconfig/>"
    path.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError, match="unmanaged"):
        reconcile(path, "fontconfig", {"rules": RULES}, apply=True)
    assert path.read_text(encoding="utf-8") == original


def test_bundled_target_helper_without_repository(tmp_path):
    path = tmp_path / "fontconfig" / "managed.conf"
    options = {"rules": RULES}
    script = target_source()
    def invoke(mode):
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, mode, "fontconfig", str(path)],
            input=json.dumps(options), text=True, capture_output=True, check=True, cwd=tmp_path,
        )
        return result.stdout.strip()
    assert invoke("status") == "needed"
    assert not path.parent.exists()
    invoke("apply")
    assert selected_preferences("fontconfig", path.read_text(encoding="utf-8")) == options
    assert invoke("status") == "current"
