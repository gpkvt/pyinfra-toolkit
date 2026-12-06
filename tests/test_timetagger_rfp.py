"""Isolated tests for startup patch preflight, geometry and deployment."""

import builtins
import math
import sys
import textwrap
import types
from types import SimpleNamespace

import pytest

from conftest import load_module


@pytest.fixture(name="patch")
def rfp_patch():
    """Load the container launcher without executing its entry point."""
    return load_module("files/docker/timetagger/rfp-compat.py", "timetagger_rfp_compat")


def fixture_package(root, patch):
    """Build minimal files with the original upstream anchors."""
    utils = root / "app/utils.py"
    login = root / "pages/login.md"
    utils.parent.mkdir()
    login.parent.mkdir()
    utils.write_text("class Canvas:\n    def resize(self, entries):\n" + patch.RESIZE_OLD + "\n        self._apply_new_size(psize)\n", encoding="utf-8")
    login.write_text("\n".join(old for old, _ in patch.PATCHES["pages/login.md"]), encoding="utf-8")
    return utils, login


def test_patch_idempotent(tmp_path, patch):
    utils, login = fixture_package(tmp_path, patch)
    assert patch.patch_package(tmp_path) == 2
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in (utils, login)]
    assert patch.patch_package(tmp_path) == 0
    assert before == [(path.read_bytes(), path.stat().st_mtime_ns) for path in (utils, login)]
    assert "DOMContentLoaded" in login.read_text(encoding="utf-8")


def test_incompatible_source_preserves_both_files(tmp_path, patch):
    utils, login = fixture_package(tmp_path, patch)
    login.write_text("unrecognized upstream content", encoding="utf-8")
    before = [path.read_bytes() for path in (utils, login)]
    with pytest.raises(ValueError, match="pages/login.md"):
        patch.patch_package(tmp_path)
    assert before == [path.read_bytes() for path in (utils, login)]


@pytest.mark.parametrize("ratio", [1, 1.25, 2])
def test_resize_uses_css_dimensions(ratio, patch):
    class Entries(list):
        """Model JavaScript's Array.find."""
        def find(self, predicate):
            return next((entry for entry in self if predicate(entry)), None)

    node = object()
    entry = SimpleNamespace(target=node, contentRect=SimpleNamespace(width=800, height=600),
                            devicePixelContentBoxSize=[SimpleNamespace(inlineSize=1600, blockSize=1200)])
    # Execute just the patched resize calculation against browser-like input.
    # pylint: disable=exec-used
    namespace = {"Math": math, "get_pixel_ratio": lambda: ratio}
    code = "def resize(self, entries):\n" + textwrap.indent(textwrap.dedent(patch.RESIZE_NEW), "    ") + "\n    return psize\n"
    exec(compile(code, "<resize>", "exec"), namespace)
    resize = namespace["resize"]
    assert resize(SimpleNamespace(node=node), Entries([entry])) == (800 * ratio, 600 * ratio)
    assert resize(SimpleNamespace(node=node), Entries()) is None


@pytest.mark.parametrize("enabled", [False, True])
def test_timetagger_patch_is_opt_in(pyinfra_task_harness, monkeypatch, enabled):
    harness = pyinfra_task_harness
    calls = []
    docker_module = types.ModuleType("tasks.docker")
    docker_module.deploy_docker_service = lambda **kwargs: calls.append(kwargs)
    monkeypatch.setitem(sys.modules, "tasks.docker", docker_module)
    monkeypatch.setattr(builtins, "secrets",
                        {"docker": {"timetagger": {"credentials": "tester:synthetic-hash"}}},
                        raising=False)
    harness.enable_strict_facts()
    harness.load("docker/timetagger.py", {
        "docker": {"timetagger": {"rfp_compatibility": enabled}},
        "homedir": "/home/tester", "username": "tester", "usergroup": "tester",
    })
    assert not harness.fact_requests
    assert calls[0]["rfp_compatibility"] is enabled
    uploads = [kwargs for namespace, name, kwargs in harness.calls
               if (namespace, name) == ("files", "put")]
    if enabled:
        assert uploads[0]["dest"] == "/home/tester/.docker/timetagger/rfp-compat.py"
        assert calls[0]["restart_if"] is not None
    else:
        assert not uploads
        assert calls[0]["restart_if"] is None
