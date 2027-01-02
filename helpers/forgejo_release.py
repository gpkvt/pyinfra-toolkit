"""Resolve the newest stable Forgejo release line, because Forgejo has no `latest` image tag."""

import re
import shlex

from common import command_output

IMAGE = "codeberg.org/forgejo/forgejo"
RELEASES_URL = (
    "https://codeberg.org/api/v1/repos/forgejo/forgejo/releases?draft=false&pre-release=false&limit=50"
)
# Used for a new installation when Codeberg cannot be reached.
FALLBACK_MAJOR = 17


def release_query(url=RELEASES_URL):
    """Build the read-only query printing one stable release tag per line."""
    script = (
        "import json, urllib.request; "
        f"request = urllib.request.Request({url!r}, headers={{'User-Agent': 'pyinfra-forgejo-task'}}); "
        "releases = json.load(urllib.request.urlopen(request, timeout=15)); "
        "print('\\n'.join(item['tag_name'] for item in releases "
        "if not item.get('prerelease') and not item.get('draft')))"
    )
    return f"python3 -c {shlex.quote(script)} 2>/dev/null || true"


def newest_forgejo_image(host, compose_path):
    """Follow the newest stable major and never go below the deployed one.

    Patch releases of older long-term lines are published after newer majors,
    so the highest version counts rather than the most recent release.
    """
    tags = command_output(host, release_query(), _sudo=False).split()
    majors = [int(match[1]) for tag in tags if (match := re.fullmatch(r"v(\d+)\.\d+\.\d+", tag))]
    deployed = command_output(
        host, f"grep -F 'image: {IMAGE}:' {shlex.quote(compose_path)} 2>/dev/null || true", _sudo=False,
    )
    current = re.search(re.escape(IMAGE) + r":(\d+)", deployed)
    if current:
        majors.append(int(current[1]))
    return f"{IMAGE}:{max(majors, default=FALLBACK_MAJOR)}"
