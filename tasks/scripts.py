# pylint: disable=C0301, E0401
"""
Deploy custom scripts and create system-wide symbolic links using pyinfra.

This module synchronizes scripts from the local files/scripts/ directory to the user's home directory and creates symbolic links in /usr/local/bin/ so the scripts can be executed from anywhere.

Configuration: homedir (str): User's home directory, used as the destination for deployed scripts.

username (str): Owner of deployed scripts.
    Retrieved from `host.data.username`. Defaults to "root".

usergroup (str): Group ownership of deployed scripts.
    Retrieved from `host.data.usergroup`. Defaults to "root".

Operations:

1. Synchronize scripts from `files/scripts/` to `~/scripts/`.
2. Preserve existing destination files that are not present in
   the source directory by disabling deletion.
3. Recursively discover scripts, excluding Python bytecode and cache trees.
4. Create symbolic links in `/usr/local/bin/` pointing to their
   corresponding deployed files.

File permissions:

- Deployed scripts: 0750.
- Symbolic links retain the permissions of their target files.

Notes:

- Script deployment runs without sudo.
- System-wide symbolic links are created with sudo.
- Symlink names use the original filename.
- Generated __pycache__ directories and *.pyc/*.pyo files are excluded from
  synchronization and command links.
- Existing destination files and links, including legacy sync utilities, are preserved.

"""

from fnmatch import fnmatch
from pathlib import Path

from pyinfra import host
from pyinfra.operations import files

from common import initialize

if not hasattr(__import__('builtins'), 'homedir'):
    initialize(host)

src = Path("files/scripts/")
CACHE_DIR = "__pycache__"
BYTECODE_PATTERNS = ("*.pyc", "*.pyo")

files.sync(
    name="Install scripts",
    src="files/scripts/",
    dest=f"{homedir}/scripts/", # pylint: disable=undefined-variable
    delete=False,
    exclude=BYTECODE_PATTERNS,
    exclude_dir=(CACHE_DIR, f"*/{CACHE_DIR}"),
    user=host.data.get("username", "root"),
    group=host.data.get("usergroup", "root"),
    mode="750",
    _sudo=False,
)

for file in src.rglob("*"):
    relative = file.relative_to(src)
    if CACHE_DIR in relative.parts[:-1] or any(fnmatch(file.name, pattern) for pattern in BYTECODE_PATTERNS):
        continue
    if file.is_file():
        files.link(
            name=f"Symlink {file.name}",
            path=f"/usr/local/bin/{file.name}",
            target=f"{homedir}/scripts/{relative}", # pylint: disable=undefined-variable
            _sudo=True,
        )
