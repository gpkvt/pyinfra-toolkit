"""Execute the real isolated embedded Manager backend command without a GUI."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys


def test_bundled_backend_loads_drift_dependencies(tmp_path):
    root = Path(__file__).resolve().parents[1]
    rust = root / "apps/pyinfra-manager/src/ai_worker.rs"
    text = rust.read_text(encoding="utf-8")
    command = re.search(r'^\s*"(import sys, types;[^"]+)",$', text, re.M)[1]
    sources = re.findall(r'include_str!\("([^"]+)"\)', text.split("pub fn handles", 1)[0])
    args = [(rust.parent / source).read_text(encoding="utf-8") for source in sources]
    # Replace the final manager program with a direct probe of the same bundle.
    args[-1] = ("import json; from helpers import config_drift, media_drift; "
                "assert media_drift.samba_settings({'allowed_networks': ['192.168.4.0/24']})[2] == ['192.168.4.0/24']; "
                "print(json.dumps([row for row in config_drift.audit([]) if row['setting'] "
                "in {'crypttab', 'rclone_crypt', 'systemd_boot'}]))")
    result = subprocess.run([sys.executable, "-I", "-c", command, *args], cwd=tmp_path,
                            env={**os.environ, "PYTHONPATH": str(tmp_path)}, check=True,
                            capture_output=True, text=True, timeout=30)
    assert json.loads(result.stdout) == [{"setting": "crypttab", "status": "not-declared"},
                                        {"setting": "rclone_crypt", "status": "not-declared"},
                                        {"setting": "systemd_boot", "status": "not-declared"}]
