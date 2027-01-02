"""Validate and provision ordinary GitHub checkouts without updating existing work."""

import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import shlex
import stat
import subprocess
import sys


REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]*")
ORIGIN = re.compile(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)")
GIT = "/usr/bin/git"


def valid_branch(value):
    """Accept portable Git branch or tag names, never command-line options."""
    return (isinstance(value, str) and BRANCH.fullmatch(value) and ".." not in value
            and not value.endswith(".") and all(part and not part.startswith(".") and not part.endswith(".lock")
                                              for part in value.split("/")))


def relative_path(value):
    """Keep checkout destinations below home and outside Git metadata."""
    if not isinstance(value, str) or not value or not value.isprintable():
        raise ValueError("Invalid GitHub checkout path")
    if value.startswith(("/", "~")) or "\\" in value or any(
            part in {"", ".", "..", ".git"} for part in value.split("/")):
        raise ValueError("GitHub checkout path must be relative to home without traversal")
    return PurePosixPath(value)


def entries(config):
    """Validate all declarations before any target inspection or mutation."""
    if not isinstance(config, dict):
        raise ValueError("github_repositories must be a mapping")
    result = {}
    paths = []
    for repository, options in config.items():
        if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
            raise ValueError("Use GitHub owner/repository names, not URLs or credentials")
        name = repository.split("/")[1]
        if name in {".", ".."} or name.lower().endswith(".git"):
            raise ValueError("Invalid GitHub repository name")
        if not isinstance(options, dict) or set(options) - {"path", "branch", "ssh"}:
            raise ValueError("Unsupported GitHub checkout options")
        path = relative_path(options.get("path", f"git/{name}"))
        branch = options.get("branch")
        ssh = options.get("ssh", False)
        if not isinstance(ssh, bool) or (branch is not None and not valid_branch(branch)):
            raise ValueError("Invalid GitHub checkout branch or SSH setting")
        if any(path == previous or path.is_relative_to(previous) or previous.is_relative_to(path) for previous in paths):
            raise ValueError("GitHub checkout paths must not overlap")
        paths.append(path)
        result[repository] = {"path": str(path), "branch": branch,
                              "url": ("git@github.com:" if ssh else "https://github.com/") + repository + ".git"}
    return result


def directory_state(path):
    """Inspect directories without following symlinks, including dangling links."""
    for parent in (*reversed(path.parents), path):
        try:
            mode = parent.lstat().st_mode
        except FileNotFoundError:
            return "missing"
        if not stat.S_ISDIR(mode):
            return "conflict"
    return "current"


def read_git(path, *args):
    """Read Git metadata without optional locks, environment overrides or network."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
    return subprocess.run([GIT, "--no-optional-locks", "-C", str(path), *args], env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15, check=False)


def origin_matches(value, repository):
    """Accept the same GitHub identity through HTTPS, SSH or its own SSH host alias."""
    alias = f"git@github.com-{repository.replace('/', '.', 1)}:{repository}"
    if value.removesuffix(".git").casefold() == alias.casefold():
        return True
    match = ORIGIN.fullmatch(value)
    return bool(match and match[1].removesuffix(".git").casefold() == repository.casefold())


def _checkout_origin_state(path, repository):
    """Validate the normal checkout's Git metadata and canonical origin."""
    try:
        mode = (path / ".git/config").lstat().st_mode
    except FileNotFoundError:
        return "conflict"
    if not stat.S_ISREG(mode):
        return "conflict"
    if not os.access(GIT, os.X_OK):
        return "unavailable"
    origin = read_git(path, "config", "--no-includes", "--file", str(path / ".git/config"),
                      "--get-all", "remote.origin.url")
    if origin.returncode == 1:
        return "conflict"
    if origin.returncode != 0:
        raise ValueError("Cannot read GitHub checkout metadata")
    urls = origin.stdout.splitlines()
    if len(urls) != 1 or not origin_matches(urls[0], repository):
        return "conflict"
    top = read_git(path, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise ValueError("Cannot verify GitHub working tree")
    return "current" if top.stdout.rstrip("\n") == str(path) else "conflict"


def checkout_state(home, repository, entry):
    """Classify a normal checkout; never inspect working changes or contact GitHub."""
    path = home / entry["path"]
    state = directory_state(path)
    if state != "current":
        return state
    if directory_state(path / ".git") != "current":
        return "conflict"
    return _checkout_origin_state(path, repository)


def clone_checkout(home, repository, entry):
    """Create only a missing checkout; preserve existing directories and local work."""
    state = checkout_state(home, repository, entry)
    if state == "current":
        return False
    if state == "unavailable":
        raise ValueError("Git is unavailable for checkout verification")
    if state != "missing":
        raise ValueError("GitHub checkout destination conflicts with existing data")
    path = home / entry["path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    if directory_state(path.parent) != "current":
        raise ValueError("Unsafe GitHub checkout parent")
    # Claim the destination exclusively; Git may clone into an empty directory.
    path.mkdir()
    command = [GIT, "clone", "--no-recurse-submodules"]
    if entry["branch"] is not None:
        command.extend(("--branch", entry["branch"]))
    command.extend(("--", entry["url"], str(path)))
    # Honor the account's normal Git and SSH authentication, not an inherited
    # repository context (GIT_DIR, GIT_WORK_TREE, alternate object storage, etc.).
    allowed = {"GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT",
               "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM",
               "GIT_SSL_CAINFO", "GIT_SSL_CAPATH"}
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") or key in allowed}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=900)
    except (OSError, subprocess.SubprocessError):
        # Remove only our own empty directory; never recursively delete data.
        try:
            path.rmdir()
        except OSError:
            pass
        raise ValueError("GitHub clone failed; check authentication, access and connectivity") from None
    if checkout_state(home, repository, entry) != "current":
        raise ValueError("GitHub clone did not produce the expected checkout")
    return True


def target_command(source, mode, home, username, config):
    """Build a quoted, credential-free command for the selected target account."""
    if not isinstance(home, str) or not Path(home).is_absolute():
        raise ValueError("GitHub checkouts require an absolute configured home directory")
    if not isinstance(username, str) or not username:
        raise ValueError("GitHub checkouts require a configured username")
    return shlex.join(["/usr/bin/python3", "-B", "-c", source, mode, home, username, json.dumps(config)])


def main(argv=None):
    """Target-side protocol: status is read-only and apply never updates a checkout."""
    try:
        mode, home, username, payload = sys.argv[1:] if argv is None else argv
        home = Path(home)
        if not home.is_absolute() or ".." in home.parts or directory_state(home) != "current":
            raise ValueError("Unsafe or unavailable GitHub checkout home")
        if pwd.getpwuid(os.geteuid()).pw_name != username or home.stat().st_uid != os.geteuid():
            raise ValueError("GitHub checkouts require the configured unprivileged account")
        selected = entries(json.loads(payload))
        if mode == "status":
            print(json.dumps({repo: checkout_state(home, repo, entry) for repo, entry in selected.items()}))
        elif mode == "apply":
            for repo, entry in selected.items():
                clone_checkout(home, repo, entry)
        else:
            raise ValueError("Invalid GitHub checkout operation")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("GitHub checkout failed: check destination, account, Git installation and repository access.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
