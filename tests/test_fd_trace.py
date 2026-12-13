"""Validate opt-in descriptor reporting using disposable pytest subprocesses."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("enabled", [False, True])
def test_descriptor_trace_is_opt_in_and_reports_growth(tmp_path, enabled):
    (tmp_path / "test_example.py").write_text(
        'import os\nimport pytest\nfd = None\n'
        '@pytest.mark.parametrize("value", ["synthetic-private-param"])\n'
        'def test_acquire(value):\n'
        '    global fd\n    fd = os.open(os.devnull, os.O_RDONLY)\n'
        'def test_release():\n    os.close(fd)\n', encoding="utf-8",
    )
    command = [sys.executable, "-m", "pytest", "-p", "fd_trace", "-q"]
    if enabled:
        command.append("--trace-fds")
    result = subprocess.run(
        command, cwd=tmp_path, check=False, capture_output=True, text=True, timeout=30,
        env={"PATH": os.defpath, "HOME": str(tmp_path), "LC_ALL": "C.UTF-8",
             "PYTHONPATH": str(Path(__file__).resolve().parent), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
    )
    assert result.returncode == 0, result.stderr
    assert "2 passed" in result.stdout
    assert ("fd-trace:" in result.stdout) == enabled
    if enabled:
        assert "session start: open=" in result.stdout
        assert "test_example.py::test_acquire:" in result.stdout
        assert "(+1)" in result.stdout
        assert "test_example.py::test_release:" in result.stdout
        assert "(-1)" in result.stdout
        assert "before session cleanup: open=" in result.stdout
        assert "after session cleanup: open=" in result.stdout
    assert "synthetic-private-param" not in result.stdout
