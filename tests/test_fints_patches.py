"""Regression tests for the FinTS container source patch mechanism."""
from pathlib import Path
import runpy

import pytest

HELPER = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "files/docker/firefly-iii/patch-fints-tan.py"))


@pytest.mark.parametrize("target", sorted(HELPER["PATCHES"]))
def test_patch_is_idempotent_and_rejects_unknown_source(target):
    patches = HELPER["PATCHES"][target]
    source = "\n".join(old for old, _new in patches)
    expected = "\n".join(new for _old, new in patches)
    patch_source = HELPER["patch_source"]
    assert patch_source(source, patches) == (expected, "needed")
    assert patch_source(expected, patches) == (expected, "already patched")
    assert patch_source(source + source, patches) == (source + source, "unsupported")
    assert patch_source("unknown", patches) == ("unknown", "unsupported")


def test_statement_guard_requires_both_known_anchors():
    patches = HELPER["PATCHES"]["/app/GetImportData.php"]
    source = HELPER["GUARD_OLD"]
    assert HELPER["patch_source"](source, patches) == (source, "unsupported")
