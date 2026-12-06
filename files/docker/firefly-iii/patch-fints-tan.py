#!/usr/bin/env python3
"""Apply upstream FinTS PR 235 to a known TanHandler source block."""

import argparse
import subprocess
import tempfile
from pathlib import Path

OLD = """                if ($this->action->getTanRequest() != null && !$this->fin_ts->checkDecoupledSubmission($this->action)) {
                    $this->action = ($this->create_action_lambda)();
                }"""
NEW = """                if ($this->action->getTanRequest() != null) {
                    $this->fin_ts->checkDecoupledSubmission($this->action);
                }"""
TARGET = "/app/TanHandler.php"


def replacement(source):
    """Return patched text only for the exact, unique vulnerable block."""
    if source.count(OLD) == 1 and NEW not in source:
        return source.replace(OLD, NEW, 1)
    return source


def main():
    """Inspect or patch the container without starting or unpausing it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "TanHandler.php"
        remote = f"{args.container}:{TARGET}"
        subprocess.run(["docker", "cp", remote, str(path)], check=True)
        source = path.read_text(encoding="utf-8")
        patched = replacement(source)
        if patched == source:
            print("unchanged")
            return
        if not args.apply:
            print("needed")
            return
        path.write_text(patched, encoding="utf-8")
        subprocess.run(["docker", "cp", str(path), remote], check=True)
        print("patched")


if __name__ == "__main__":
    main()
