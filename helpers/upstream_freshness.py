"""Opt-in public upstream metadata checks; never pull, fetch or update installations."""

import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from urllib import error, parse, request

from helpers import caddy_config, docker_config, docker_discovery

MAX_METADATA = 2 * 1024 * 1024
DIGEST = r"sha256:[0-9a-f]{64}"
COMMIT = r"[0-9a-f]{40}"
REPOSITORY = r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}"
SEMVER = r"v?\d+\.\d+\.\d+"
UNAVAILABLE = (OSError, ValueError, TypeError, KeyError, AttributeError,
               configparser.Error, subprocess.SubprocessError)


class NoRedirect(request.HTTPRedirectHandler):
    """Refuse redirects instead of disclosing requests to unexpected hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise error.HTTPError(req.full_url, code, "Unexpected metadata redirect", headers, fp)


def read_small(path):
    """Read bounded ordinary metadata only, without following symbolic links."""
    if any(parent.is_symlink() for parent in reversed(path.parents)):
        raise ValueError("Unsafe metadata path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_METADATA:
        raise ValueError("Invalid metadata file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        observed = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino) != (observed.st_dev, observed.st_ino):
            raise ValueError("Metadata changed concurrently")
        raw = stream.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA:
        raise ValueError("Oversized metadata")
    return raw.decode("utf-8")


def public_get(url):
    """Retrieve bounded HTTPS metadata anonymously, with no redirects or proxy credentials."""
    parsed = parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in {"api.github.com", "proton.me", "downloads.rclone.org"}:
        raise ValueError("Unsupported metadata host")
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    req = request.Request(url, headers={"User-Agent": "pyinfra-upstream-audit", "Accept": "application/json, text/plain, text/html"})
    with opener.open(req, timeout=10) as response:
        raw = response.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA:
        raise ValueError("Oversized upstream metadata")
    return raw.decode("utf-8")


def github_repository(value):
    """Validate an explicitly public GitHub owner/repository identifier."""
    if not isinstance(value, str) or not re.fullmatch(REPOSITORY, value):
        raise ValueError("Invalid public GitHub repository")
    return value


def release_tag(repository, get):
    """Use GitHub's stable-release endpoint; never download an asset."""
    document = json.loads(get("https://api.github.com/repos/" + github_repository(repository) + "/releases/latest"))
    tag = document.get("tag_name")
    if document.get("draft") is not False or document.get("prerelease") is not False:
        return None
    return tag if isinstance(tag, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", tag) else None


def verdict(local, expected):
    """A different value is not necessarily older; preserve uncertainty."""
    if not local or not expected:
        return "unknown"
    return "current" if local == expected else "different"


def marker_release(path, repository, get):
    """Compare a saved deployment marker with a public stable release."""
    installed = read_small(path)
    if not installed or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", installed.strip()):
        return "unknown"
    return verdict(installed.strip(), release_tag(repository, get))


def proton_release(root, configured, get):
    """Compare the Proton Drive CLI marker against the same source used by deployment."""
    value = configured.get("drive_cli_version", "latest")
    if value != "latest":
        return "pinned" if isinstance(value, str) and re.fullmatch(r"\d+\.\d+\.\d+", value) else "unknown"
    marker = read_small(root / "usr/local/share/pyinfra/proton-drive-version")
    if not marker or not re.fullmatch(r"\d+\.\d+\.\d+", marker.strip()):
        return "unknown"
    page = get("https://proton.me/download/drive/cli/index.html")
    versions = set(re.findall(r"/drive/cli/(\d+\.\d+\.\d+)/linux-x64/proton-drive", page))
    return verdict(marker.strip(), next(iter(versions)) if len(versions) == 1 else None)


def caddy_release(home, config, key, get):
    """Compare saved generated build inputs, not the running custom image."""
    repo, pattern = caddy_config.RELEASE_SOURCES[key]
    wanted = config.get(key, "latest")
    if wanted != "latest":
        return "pinned" if isinstance(wanted, str) and re.fullmatch(SEMVER, wanted) else "unknown"
    raw = read_small(home / ".docker/caddy/build/Dockerfile")
    matches = re.findall(pattern, raw or "")
    if len(matches) != 1:
        return "unknown"
    latest = release_tag(repo, get)
    if not latest or not re.fullmatch(SEMVER, latest):
        return "unknown"
    return verdict(matches[0].removeprefix("v"), latest.removeprefix("v"))


def rclone_release(config, root, query, get):
    """Query only the managed root-owned binary's version; never execute remote operations."""
    wanted = config.get("rclone_version", "latest")
    if wanted != "latest":
        return "pinned" if isinstance(wanted, str) and re.fullmatch(r"v\d+\.\d+\.\d+", wanted) else "unknown"
    binary = root / "usr/local/bin/rclone"
    if root != Path("/") or any(parent.is_symlink() for parent in binary.parents):
        return "unknown"
    info = binary.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or not info.st_mode & 0o111:
        return "unknown"
    for parent in binary.parents:
        info = parent.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            return "unknown"
    lines = query(str(binary), "version").splitlines()
    if not lines or not re.fullmatch(r"rclone v\d+\.\d+\.\d+", lines[0]):
        return "unknown"
    latest = get("https://downloads.rclone.org/version.txt").strip()
    return verdict(lines[0], latest if re.fullmatch(r"rclone v\d+\.\d+\.\d+", latest) else None)


def _valid_local_origin(config, repository):
    """Validate simple local origin metadata without following includes."""
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.read_string(config)
    if any(section.lower().startswith("include") for section in parser.sections()):
        return False
    url = parser.get('remote "origin"', "url", fallback="")
    urls = {prefix + repository + suffix
            for prefix in ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
            for suffix in ("", ".git")}
    return url.casefold() in {value.casefold() for value in urls}


def _local_branch(head):
    """Accept only a safe literal branch reference from HEAD."""
    match = re.fullmatch(r"ref: refs/heads/([A-Za-z0-9][A-Za-z0-9_./-]{0,200})", head.strip())
    if not match or any(part in {"", ".", ".."} for part in match[1].split("/")):
        return None
    return match[1]


def _local_branch_revision(git, reference):
    """Read one loose or uniquely packed branch reference."""
    revision = read_small(git / reference)
    if revision is None:
        packed = read_small(git / "packed-refs")
        matches = [line.split(" ", 1)[0] for line in (packed or "").splitlines()
                   if line.endswith(" " + reference)]
        revision = matches[0] if len(matches) == 1 else None
    return revision.strip() if revision and re.fullmatch(COMMIT, revision.strip()) else None


def local_git_revision(directory, repository):
    """Read simple local clone metadata without executing Git or following includes."""
    git = directory / ".git"
    config, head = read_small(git / "config"), read_small(git / "HEAD")
    if not config or not head or not _valid_local_origin(config, repository):
        return None
    branch = _local_branch(head)
    if branch is None:
        return None
    revision = _local_branch_revision(git, "refs/heads/" + branch)
    return (branch, revision) if revision else None


"""Opt-in public upstream metadata checks; never pull, fetch or update installations."""

import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from urllib import error, parse, request

from helpers import caddy_config, docker_config, docker_discovery

MAX_METADATA = 2 * 1024 * 1024
DIGEST = r"sha256:[0-9a-f]{64}"
COMMIT = r"[0-9a-f]{40}"
REPOSITORY = r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}"
SEMVER = r"v?\d+\.\d+\.\d+"
UNAVAILABLE = (OSError, ValueError, TypeError, KeyError, AttributeError,
               configparser.Error, subprocess.SubprocessError)


class NoRedirect(request.HTTPRedirectHandler):
    """Refuse redirects instead of disclosing requests to unexpected hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise error.HTTPError(req.full_url, code, "Unexpected metadata redirect", headers, fp)


def read_small(path):
    """Read bounded ordinary metadata only, without following symbolic links."""
    if any(parent.is_symlink() for parent in reversed(path.parents)):
        raise ValueError("Unsafe metadata path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_METADATA:
        raise ValueError("Invalid metadata file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        observed = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino) != (observed.st_dev, observed.st_ino):
            raise ValueError("Metadata changed concurrently")
        raw = stream.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA:
        raise ValueError("Oversized metadata")
    return raw.decode("utf-8")


def public_get(url):
    """Retrieve bounded HTTPS metadata anonymously, with no redirects or proxy credentials."""
    parsed = parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in {"api.github.com", "proton.me", "downloads.rclone.org"}:
        raise ValueError("Unsupported metadata host")
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    req = request.Request(url, headers={"User-Agent": "pyinfra-upstream-audit", "Accept": "application/json, text/plain, text/html"})
    with opener.open(req, timeout=10) as response:
        raw = response.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA:
        raise ValueError("Oversized upstream metadata")
    return raw.decode("utf-8")


def github_repository(value):
    """Validate an explicitly public GitHub owner/repository identifier."""
    if not isinstance(value, str) or not re.fullmatch(REPOSITORY, value):
        raise ValueError("Invalid public GitHub repository")
    return value


def release_tag(repository, get):
    """Use GitHub's stable-release endpoint; never download an asset."""
    document = json.loads(get("https://api.github.com/repos/" + github_repository(repository) + "/releases/latest"))
    tag = document.get("tag_name")
    if document.get("draft") is not False or document.get("prerelease") is not False:
        return None
    return tag if isinstance(tag, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", tag) else None


def verdict(local, expected):
    """A different value is not necessarily older; preserve uncertainty."""
    if not local or not expected:
        return "unknown"
    return "current" if local == expected else "different"


def marker_release(path, repository, get):
    """Compare a saved deployment marker with a public stable release."""
    installed = read_small(path)
    if not installed or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", installed.strip()):
        return "unknown"
    return verdict(installed.strip(), release_tag(repository, get))


def proton_release(root, configured, get):
    """Compare the Proton Drive CLI marker against the same source used by deployment."""
    value = configured.get("drive_cli_version", "latest")
    if value != "latest":
        return "pinned" if isinstance(value, str) and re.fullmatch(r"\d+\.\d+\.\d+", value) else "unknown"
    marker = read_small(root / "usr/local/share/pyinfra/proton-drive-version")
    if not marker or not re.fullmatch(r"\d+\.\d+\.\d+", marker.strip()):
        return "unknown"
    page = get("https://proton.me/download/drive/cli/index.html")
    versions = set(re.findall(r"/drive/cli/(\d+\.\d+\.\d+)/linux-x64/proton-drive", page))
    return verdict(marker.strip(), next(iter(versions)) if len(versions) == 1 else None)


def caddy_release(home, config, key, get):
    """Compare saved generated build inputs, not the running custom image."""
    repo, pattern = caddy_config.RELEASE_SOURCES[key]
    wanted = config.get(key, "latest")
    if wanted != "latest":
        return "pinned" if isinstance(wanted, str) and re.fullmatch(SEMVER, wanted) else "unknown"
    raw = read_small(home / ".docker/caddy/build/Dockerfile")
    matches = re.findall(pattern, raw or "")
    if len(matches) != 1:
        return "unknown"
    latest = release_tag(repo, get)
    if not latest or not re.fullmatch(SEMVER, latest):
        return "unknown"
    return verdict(matches[0].removeprefix("v"), latest.removeprefix("v"))


def rclone_release(config, root, query, get):
    """Query only the managed root-owned binary's version; never execute remote operations."""
    wanted = config.get("rclone_version", "latest")
    if wanted != "latest":
        return "pinned" if isinstance(wanted, str) and re.fullmatch(r"v\d+\.\d+\.\d+", wanted) else "unknown"
    binary = root / "usr/local/bin/rclone"
    if root != Path("/") or any(parent.is_symlink() for parent in binary.parents):
        return "unknown"
    info = binary.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or not info.st_mode & 0o111:
        return "unknown"
    for parent in binary.parents:
        info = parent.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            return "unknown"
    lines = query(str(binary), "version").splitlines()
    if not lines or not re.fullmatch(r"rclone v\d+\.\d+\.\d+", lines[0]):
        return "unknown"
    latest = get("https://downloads.rclone.org/version.txt").strip()
    return verdict(lines[0], latest if re.fullmatch(r"rclone v\d+\.\d+\.\d+", latest) else None)


def local_git_revision(directory, repository):
    """Read simple local clone metadata without executing Git or following includes."""
    git = directory / ".git"
    config = read_small(git / "config")
    head = read_small(git / "HEAD")
    if not config or not head:
        return None
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.read_string(config)
    if any(section.lower().startswith("include") for section in parser.sections()):
        return None
    url = parser.get('remote "origin"', "url", fallback="")
    urls = {prefix + repository + suffix for prefix in ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
            for suffix in ("", ".git")}
    if url.casefold() not in {value.casefold() for value in urls}:
        return None
    match = re.fullmatch(r"ref: refs/heads/([A-Za-z0-9][A-Za-z0-9_./-]{0,200})", head.strip())
    if not match or any(part in {"", ".", ".."} for part in match[1].split("/")):
        return None
    branch = match[1]
    reference = "refs/heads/" + branch
    revision = read_small(git / reference)
    if revision is None:
        packed = read_small(git / "packed-refs")
        matches = [line.split(" ", 1)[0] for line in (packed or "").splitlines()
                   if line.endswith(" " + reference)]
        revision = matches[0] if len(matches) == 1 else None
    if not revision or not re.fullmatch(COMMIT, revision.strip()):
        return None
    return branch, revision.strip()


def plugin_current(directory, repository, get):
    """Compare a matching default-branch clone to its public upstream HEAD."""
    local = local_git_revision(directory, repository)
    if local is None:
        return "unknown"
    prefix = "https://api.github.com/repos/" + github_repository(repository)
    info = json.loads(get(prefix))
    branch = info.get("default_branch")
    if info.get("private") is not False or info.get("full_name", "").casefold() != repository.casefold() or branch != local[0]:
        return "unknown"
    upstream = json.loads(get(prefix + "/git/refs/heads/" + parse.quote(branch, safe="/")))
    if upstream.get("ref") != "refs/heads/" + branch:
        return "unknown"
    obj = upstream.get("object", {})
    revision = obj.get("sha")
    if obj.get("type") != "commit" or not isinstance(revision, str) or not re.fullmatch(COMMIT, revision):
        return "unknown"
    return verdict(local[1], revision)


def selected_plugins(configured, home, repository):
    """Map only plain configured or shipped declarations to standard clone paths."""
    result = {}
    if configured.get("zsh") is True and not (os.environ.get("ZPLUG_HOME") or os.environ.get("ZPLUG_REPOS")):
        values = configured.get("zplug_plugins", [])
        if isinstance(values, list):
            for value in values:
                match = re.fullmatch(r"(['\"]?)(" + REPOSITORY + r")\1", value) if isinstance(value, str) else None
                if match:
                    result.setdefault(match[2], []).append(home / ".zplug/repos" / match[2])
    if configured.get("tmux") is True and not os.environ.get("TMUX_PLUGIN_MANAGER_PATH"):
        source = read_small(repository / "files/tmux/tmux.conf")
        for line in (source or "").splitlines():
            match = re.fullmatch(r"set -g @plugin (['\"])(" + REPOSITORY + r")\1", line.strip())
            if match:
                result.setdefault(match[2], []).append(home / ".tmux/plugins" / match[2].split("/")[-1])
    return result


def combined(values):
    """A confirmed difference takes precedence; unobserved evidence stays unknown."""
    if "different" in values:
        return "different"
    return "current" if values and all(value == "current" for value in values) else "unknown"


def canonical_image(value):
    """Accept only explicitly reviewed references on supported public registries."""
    value = docker_discovery.image_reference(value)
    pattern = r"(?:docker\.io|ghcr\.io|codeberg\.org)/[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}|@sha256:[0-9a-f]{64})"
    if len(value) > 400 or not re.fullmatch(pattern, value):
        raise ValueError("Unsupported public image reference")
    return value


def sablier_selected(configured, home, repository):
    """Recognize saved generated Sablier infrastructure before considering its images."""
    settings = configured.get("docker_sablier")
    if not isinstance(settings, dict) or settings.get("enabled") is not True:
        return False
    project = home / ".docker/sablier"
    for filename, template, values in (
        ("sablier.yaml", "templates/sablier/sablier.yaml.j2",
         {"provider_strategy": settings.get("provider_strategy", "pause"),
          "default_duration": settings.get("default_duration", "15m")}),
        ("docker-compose.yml", "templates/docker/sablier/docker-compose.yml.j2",
         {"sablier_version": settings.get("version", "latest"), "homedir": str(home)}),
    ):
        expected = docker_discovery.simple_template(repository, template, values)
        path = project / filename
        if expected is None or not docker_discovery.file_metadata(path, 0o640):
            return False
        if (read_small(path) or "").splitlines() != expected.splitlines():
            return False
    return True


def project_images(configured, home, repository, query):
    """Read immutable image references for configured, recognized local projects."""
    desired = configured.get("docker")
    if not isinstance(desired, dict) or not desired:
        return {}
    projects = set(desired) & set(docker_discovery.managed_units(home)) & docker_config.managed_service_names()
    if sablier_selected(configured, home, repository):
        projects.add("sablier")
    if not projects:
        return {}
    containers = docker_discovery.container_rows(query)
    identities = {}
    for name in projects:
        for service, identity in containers.get(str(home / ".docker" / name), []):
            if identity in identities:
                raise ValueError("Duplicate local container identity")
            identities[identity] = (name, service)
    if not identities:
        return {}
    raw = query(*docker_discovery.DOCKER, "inspect", "--type", "container", "--format", docker_discovery.IMAGE_FORMAT, "--", *sorted(identities))
    result = {}
    seen = set()
    for line in raw.splitlines():
        identity, reference, image_id = (json.loads(value) for value in line.split("\t"))
        if identity not in identities or identity in seen or not isinstance(image_id, str) or not re.fullmatch(DIGEST, image_id):
            raise ValueError("Unexpected local image evidence")
        seen.add(identity)
        try:
            image = canonical_image(reference)
        except ValueError:
            continue
        name, service = identities[identity]
        result.setdefault(name, {}).setdefault(service, set()).add((image, image_id))
    if seen != set(identities):
        raise ValueError("Incomplete local image evidence")
    return result


def local_images(projects):
    """Aggregate recognized local image IDs, not every image on the daemon."""
    result = {}
    for services in projects.values():
        for images in services.values():
            for reference, image_id in images:
                result.setdefault(reference, set()).add(image_id)
    return result


def mdmesh_release(config, projects, get):
    """Compare deployed official MDMesh service tags with its stable upstream release."""
    version = config.get("version", "latest")
    if version != "latest":
        return "pinned" if isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version) else "unknown"
    if config.get("github_repo", "MDMesh-app/MDMesh") != "MDMesh-app/MDMesh" or config.get("image_owner", "mdmesh-app") != "mdmesh-app":
        return "unknown"
    versions = set()
    for service, asset in (("server", "server"), ("caddy", "web"), ("supervisor", "supervisor")):
        images = projects.get("mdmesh", {}).get(service, set())
        if not images:
            return "unknown"
        for reference, _ in images:
            match = re.fullmatch(r"ghcr\.io/mdmesh-app/mdmesh-" + asset + r":(\d+\.\d+\.\d+)", reference)
            if not match:
                return "unknown"
            versions.add(match[1])
    latest = release_tag("MDMesh-app/MDMesh", get)
    if not latest or not re.fullmatch(SEMVER, latest):
        return "unknown"
    return combined([verdict(version, latest.removeprefix("v")) for version in versions])


def manifest(reference, query):
    """Retrieve a raw public registry manifest using anonymous Skopeo, not Docker pull."""
    raw = query("/usr/bin/skopeo", "--command-timeout", "10s", "inspect", "--no-creds",
                "--tls-verify=true", "--raw", "docker://" + reference)
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > MAX_METADATA:
        raise ValueError("Oversized manifest")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("schemaVersion") != 2:
        raise ValueError("Unsupported manifest schema")
    return data, "sha256:" + hashlib.sha256(raw).hexdigest()


def image_platform(image_id, query):
    """Inspect only immutable local OS/architecture/variant metadata."""
    fmt = "{{json .Os}}\t{{json .Architecture}}\t{{json .Variant}}"
    raw = query(*docker_discovery.DOCKER, "image", "inspect", "--format", fmt, "--", image_id)
    values = tuple(json.loads(value) for value in raw.strip().split("\t"))
    if len(values) != 3 or not all(isinstance(value, str) for value in values):
        raise ValueError("Unsupported local image platform")
    return values


def image_verdict(identity, remote, reference, query):
    """Recognize classic config IDs and containerd manifest/index IDs."""
    data, digest = remote
    if identity == digest:
        return "current"
    if "manifests" in data:
        os_name, architecture, variant = image_platform(identity, query)
        candidates = []
        for entry in data["manifests"]:
            target = entry.get("platform", {})
            if target.get("os") == os_name and target.get("architecture") == architecture and (
                    not variant or target.get("variant") == variant):
                candidates.append(entry.get("digest"))
        if len(candidates) != 1 or not isinstance(candidates[0], str) or not re.fullmatch(DIGEST, candidates[0]):
            return "unknown"
        if identity == candidates[0]:
            return "current"
        base = reference.rsplit(":", 1)[0]
        data, digest = manifest(base + "@" + candidates[0], query)
        if digest != candidates[0] or "manifests" in data:
            return "unknown"
    config = data.get("config", {}).get("digest")
    return verdict(identity, config if isinstance(config, str) and re.fullmatch(DIGEST, config) else None)


def image_current(reference, image_ids, query):
    """Compare registry manifest or config digests, including stopped containers."""
    if not image_ids:
        return "unknown"
    if "@sha256:" in reference:
        return "pinned"
    remote = manifest(reference, query)
    return combined([image_verdict(identity, remote, reference, query) for identity in sorted(image_ids)])


def safe_check(function, *args):
    """Suppress only unavailable/unsupported evidence, never expose raw private errors."""
    try:
        return function(*args)
    except UNAVAILABLE:
        return "unknown"


def application_rows(configured, home, root, query, get):
    """Check selected explicit application release sources without arbitrary URLs."""
    rows = []
    limusic = configured.get("limusic")
    if isinstance(limusic, dict) and limusic.get("enabled") is True:
        rows.append(("limusic", safe_check(marker_release, home / ".local/opt/limusic/.release", "SimoHypers/limusic", get)))
    proton = configured.get("proton")
    if isinstance(proton, dict) and proton and proton.get("drive_cli", True) is True:
        rows.append(("proton-drive", safe_check(proton_release, root, proton, get)))
    caddy = configured.get("caddy_versions", {})
    caddy_selected = (configured.get("docker") or configured.get("caddy_config")
                      or caddy or (home / ".docker/caddy/build/Dockerfile").exists())
    if configured.get("caddy_enabled", True) is True and isinstance(caddy, dict) and caddy_selected:
        rows.extend(("caddy-" + key, safe_check(caddy_release, home, caddy, key, get))
                    for key in caddy_config.RELEASE_SOURCES)
    backup = configured.get("backup")
    if isinstance(backup, dict) and backup.get("enabled") is True and backup.get("backend") == "restic" and (
            backup.get("target") in {"rclone", "protondrive"} and backup.get("install_rclone", True) is True):
        rows.append(("rclone", safe_check(rclone_release, backup, root, query, get)))
    return rows


def freshness(configured, home, username, repository, public_images, public_plugins, query, get=public_get, root=Path("/")):
    """Only explicit public selections reach registries; fixed release sources are opt-in via this report."""
    if configured.get("username") != username or configured.get("homedir") != str(home):
        raise ValueError("Select inventory for the current local account")
    images = sorted({canonical_image(value) for value in public_images})
    plugins = sorted({github_repository(value) for value in public_plugins})
    if len(images) + len(plugins) > 32:
        raise ValueError("Select at most 32 public images and plugins per report")
    rows = application_rows(configured, home, root, query, get)
    docker = configured.get("docker")
    mdmesh = docker.get("mdmesh") if isinstance(docker, dict) else None
    if images or isinstance(mdmesh, dict) and mdmesh.get("domain"):
        try:
            projects = project_images(configured, home, repository, query)
        except UNAVAILABLE:
            projects = {}
        if isinstance(mdmesh, dict) and mdmesh.get("domain"):
            rows.append(("mdmesh", safe_check(mdmesh_release, mdmesh, projects, get)))
        installed = local_images(projects)
        rows.extend(("image:" + name, safe_check(image_current, name, installed.get(name), query)) for name in images)
    if plugins:
        try:
            paths = selected_plugins(configured, home, repository)
        except UNAVAILABLE:
            paths = {}
        rows.extend(("plugin:" + name, combined([safe_check(plugin_current, path, name, get) for path in paths.get(name, [])]))
                    for name in plugins)
    return [{"setting": name, "status": status} for name, status in rows]
