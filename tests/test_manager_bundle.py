"""Execute the real isolated embedded Manager backend command without a GUI."""

import os
from pathlib import Path
import re
import subprocess
import sys


def test_bundled_backend_loads_and_exposes_native_actions(tmp_path):
    root = Path(__file__).resolve().parents[1]
    rust = root / "apps/pyinfra-manager/src/ai_worker.rs"
    text = rust.read_text(encoding="utf-8")
    command = re.search(r'^\s*"(import sys, types;[^"]+)",$', text, re.M)[1]
    sources = re.findall(r'include_str!\("([^"]+)"\)', text.split("pub fn handles", 1)[0])
    args = [(rust.parent / source).read_text(encoding="utf-8") for source in sources]
    result = subprocess.run([sys.executable, "-I", "-c", command, *args, "--help"], cwd=tmp_path,
                            env={**os.environ, "PYTHONPATH": str(tmp_path)}, check=True,
                            capture_output=True, text=True, timeout=30)
    assert "project-analysis" in result.stdout
    assert "overview" in result.stdout
    assert "configuration-drift" not in result.stdout
