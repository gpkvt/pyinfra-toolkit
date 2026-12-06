"""Regression coverage for the retained upstream FinTS TAN polling fix."""
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

HELPER = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "files/docker/firefly-iii/patch-fints-tan.py"))


@pytest.mark.parametrize("state,apply,expected", [
    ("original", False, "needed"),
    ("original", True, "patched"),
    ("patched", True, "unchanged"),
    ("unknown", True, "unchanged"),
    ("duplicate", True, "unchanged"),
])
def test_tan_patch_touches_only_known_importer_source(monkeypatch, capsys, state, apply, expected):
    remote = "fints:/app/TanHandler.php"
    original = HELPER["OLD"]
    desired = HELPER["NEW"]
    source = {
        "original": original, "patched": desired,
        "unknown": "unknown source", "duplicate": original + original,
    }[state]
    actual = source
    writes = []

    def docker_copy(command, **_kwargs):
        nonlocal actual
        assert command[:2] == ["docker", "cp"]
        src, dest = command[2:]
        if src == remote:
            Path(dest).write_text(actual, encoding="utf-8")
        else:
            assert dest == remote
            actual = Path(src).read_text(encoding="utf-8")
            writes.append(dest)

    monkeypatch.setattr(subprocess, "run", docker_copy)
    monkeypatch.setattr(sys, "argv", ["patch-fints-tan.py", "fints"] + (["--apply"] if apply else []))
    HELPER["main"]()
    assert capsys.readouterr().out.strip() == expected
    assert actual == (desired if expected == "patched" else source)
    assert writes == ([remote] if expected == "patched" else [])
