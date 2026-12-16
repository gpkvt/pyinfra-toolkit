"""Exercise Manager CI package setup without changing the local APT configuration."""

import json
import os
from pathlib import Path
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "/etc/apt/sources.list.d/ubuntu.sources"
OPTIONS = ["-o", f"Dir::Etc::sourcelist={SOURCE}", "-o", "Dir::Etc::sourceparts=-"]
PACKAGES = ["cmake", "libexpat1-dev", "libfontconfig-dev", "libfreetype-dev",
            "libxkbcommon-dev", "libwayland-dev", "pkgconf"]


@pytest.mark.parametrize("filename", ["manager-check.yml", "manager-full-validation.yml"])
@pytest.mark.parametrize("failure", ["", "test", "update", "install"])
def test_manager_apt_uses_only_ubuntu_sources_and_fails_closed(tmp_path, filename, failure):
    workflow = yaml.safe_load((ROOT / ".github/workflows" / filename).read_text(encoding="utf-8"))
    step = next(step for job in workflow["jobs"].values() for step in job["steps"]
                if step["name"] == "Install native development dependencies")
    fake = tmp_path / "sudo"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['CALL_LOG'], 'a', encoding='utf-8') as stream:\n"
        "    stream.write(json.dumps(args) + '\\n')\n"
        "stage = 'test' if args[0] == 'test' else 'update' if 'update' in args else 'install'\n"
        "sys.exit(1 if stage == os.environ['FAIL_STAGE'] else 0)\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]], cwd=tmp_path,
                            env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
                                 "CALL_LOG": str(log), "FAIL_STAGE": failure},
                            capture_output=True, text=True, timeout=10, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    expected = [["test", "-s", SOURCE],
                ["apt-get", *OPTIONS, "--error-on=any", "update"],
                ["apt-get", *OPTIONS, "install", "-y", "--no-install-recommends", *PACKAGES]]
    count = {"test": 1, "update": 2, "install": 3, "": 3}[failure]
    assert calls == expected[:count]
    assert (result.returncode == 0) is (not failure)
