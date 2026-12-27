#!/usr/bin/env python3
"""Preview manually installed APT packages outside known baseline and task packages."""

import ast
from fnmatch import fnmatchcase
import re
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured_packages, merge_additions, read_command, run_sync
from apt_sources_sync import discover_sources, key_urls, source_plan, local_distribution_indexes

PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?")


# Match kernel ABI releases, not major-version application or library names.
KERNEL_RELEASE = re.compile(
    r"linux-(?:image(?:-unsigned)?|headers|modules(?:-extra)?|"
    r"objects(?:-[a-z0-9-]+)?|signatures|tools|cloud-tools|"
    r"buildinfo|kbuild|source|libc-dev|restricted-modules)"
    r"-[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:[-.+~][a-z0-9.+~-]+)?"
)


def release_specific(package):
    """Recognize version-specific kernel artifacts, retaining metapackages."""
    name = package.split(":", 1)[0]
    return bool(KERNEL_RELEASE.fullmatch(name) or re.fullmatch(
        r"linux-(?:modules|objects|signatures)-nvidia-[a-z0-9-]+-"
        r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.-]+)?", name
    ))


def task_packages(root):
    """Conservatively exclude literal package names in deployment task sources."""
    names = set()
    for path in (root / "tasks").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names.update(node.value for node in ast.walk(tree)
                     if isinstance(node, ast.Constant) and isinstance(node.value, str)
                     and PACKAGE.fullmatch(node.value))
    return names


def configured_packages_task_packages(root, inventory, source):
    """Collect configurable package lists consumed by other deployment tasks."""
    names = set()
    if configured_packages(root, inventory, source, "workstation"):
        raise ValueError("Migrate the workstation dictionary before synchronizing APT packages")
    for desktop in configured_packages(root, inventory, source, "desktop"):
        packages = desktop.get("packages", [])
        if not isinstance(packages, list) or not all(
            isinstance(package, str) and PACKAGE.fullmatch(package) for package in packages
        ):
            raise ValueError("Invalid desktop.packages")
        names.update(packages)
    return {name.split(":", 1)[0] for name in names}


def excluded_packages(root, inventory, source, baseline):
    """Collect configured_packages, task-managed and system baseline package names."""
    managed = task_packages(root) | configured_packages_task_packages(root, inventory, source)
    managed.update(item for values in configured_packages(root, inventory, source, "apt_packages")
                   for item in values)
    for path in baseline:
        managed.update(path.read_text(encoding="utf-8").split())
    metadata = read_command("dpkg-query", "-W", "-f=$"+"{binary:Package}\t$"+"{Essential}\t$"+"{Priority}\n")
    for line in metadata.splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and (fields[1] == "yes" or fields[2] in ("required", "important", "standard")):
            managed.add(fields[0])
    return {item.split(":")[0] for item in managed}


def repository_candidates(packages, usable_indexes=None, *, actual_candidates=None):
    """Find install candidates using enabled APT indexes, not installed-only versions."""
    if not packages:
        return set()
    native_arch = (
        read_command("dpkg", "--print-architecture").strip()
        if any(":" in package for package in packages) else None
    )
    # A normal policy lookup can choose an installed local .deb as its candidate.
    # Exclude dpkg status and disable disk cache generation for a read-only query.
    output = read_command(
        "env", "LC_ALL=C", "apt-cache",
        "-o", "Dir::State::status=/dev/null",
        "-o", "Dir::Cache::pkgcache=",
        "-o", "Dir::Cache::srcpkgcache=",
        "policy", *sorted(packages),
    )
    available = set()
    name = None
    candidate = None
    selected = False
    for line in output.splitlines():
        if line and not line[0].isspace():
            name = line[:-1] if line.endswith(":") else None
            candidate = None
            selected = False
        elif name and line.strip().startswith("Candidate:"):
            version = line.strip().partition(":")[2].strip()
            if version and version != "(none)":
                candidate = version
                if actual_candidates is not None:
                    actual_candidates.add(name)
                if usable_indexes is None:
                    available.add(name)
        elif name and candidate:
            version_line = re.fullmatch(r"\s*(?:\*\*\*\s+)?(\S+)\s+(-?\d+)\s*", line)
            if version_line:
                selected = version_line.group(1) == candidate
            elif selected:
                index = re.match(r"\s*\d+\s+(https?://\S+)\s+(\S+)\s+\S+\s+Packages\s*$", line)
                if index and (index.group(1).rstrip("/"), index.group(2)) in (usable_indexes or set()):
                    available.add(name)
    # APT prints unqualified headers for its native architecture.
    if actual_candidates is not None and native_arch:
        actual_candidates.update(package for package in packages
                                 if package.endswith(':' + native_arch)
                                 and package.rsplit(':', 1)[0] in actual_candidates)
    return {
        package for package in packages
        if package in available or (
            native_arch and package.endswith(":" + native_arch)
            and package.rsplit(":", 1)[0] in available
        )
    }


def exclusion_patterns(root, args):
    """Combine optional local defaults, explicit files and CLI patterns."""
    patterns = set(args.exclude)
    default = root / "group_data/apt-sync-exclude.txt"
    paths = ([default] if default.exists() else []) + args.exclude_file
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            pattern = line.partition("#")[0].strip()
            if pattern:
                patterns.add(pattern)
    if any(not re.fullmatch(r"[a-z0-9+.*?:_-]+", pattern) for pattern in patterns):
        raise ValueError("Invalid APT exclusion pattern")
    return patterns


def explicitly_excluded(package, patterns):
    """Match shell-style wildcards; unqualified patterns cover all architectures."""
    return any(fnmatchcase(package if ":" in pattern else package.split(":", 1)[0], pattern)
               for pattern in patterns)


def report_selection(groups):
    """Report each decision without modifying inventory or installed packages."""
    for action, packages in groups:
        for item in sorted(packages):
            print(f"  {action}: {item}")


def _package_candidates(root, inventory, source, args):
    """Classify installed manual packages against inventory exclusions and release rules."""
    managed = excluded_packages(root, inventory, source, args.baseline)
    installed = set(read_command("apt-mark", "showmanual").split())
    candidates = {item for item in installed if PACKAGE.fullmatch(item)
                  and item.split(":")[0] not in managed}
    existing, _ = assignment(source, "apt_packages")
    configured_packages = {item for item in (existing or [])
                 if isinstance(item, str) and PACKAGE.fullmatch(item)}
    patterns = exclusion_patterns(root, args)
    custom = {item for item in candidates if explicitly_excluded(item, patterns)}
    candidates -= custom
    versioned = {item for item in candidates if release_specific(item)}
    candidates -= versioned
    return installed, candidates, configured_packages, patterns, custom, versioned


def _repository_state(source, args):
    """Collect only locally discoverable APT indexes and reviewed source additions."""
    return source_plan(
        source, discover_sources(), sync=getattr(args, "sync_sources", False),
        urls=key_urls(getattr(args, "key_url", [])), distro_indexes=local_distribution_indexes(),
        verbose=getattr(args, "verbose", False), diff=getattr(args, "diff", False))


def _classify_package_candidates(candidates, configured_packages, usable, strict):
    """Separate locally available packages from reproducibly verified candidates."""
    actual = set()
    reproducible = repository_candidates(candidates | configured_packages, usable, actual_candidates=actual)
    additions = sorted(candidates & (reproducible if strict else actual))
    unavailable = candidates - actual
    unverified = actual - reproducible
    skipped_unverified = candidates & unverified if strict else set()
    return {"actual": actual, "unverified": unverified, "additions": additions,
            "unavailable": unavailable, "skipped_unverified": skipped_unverified}


def _report_package_candidates(args, state):
    """Report package portability, exclusion and preservation categories."""
    report_discovery(args, f"APT: {len(state['additions'])} to import, "
          f"{len(state['installed']) - len(state['candidates']) - len(state['versioned']) - len(state['custom'])} excluded "
          f"(managed/baseline), {len(state['versioned'])} release-specific excluded, "
          f"{len(state['custom'])} explicitly excluded, {len(state['skipped_unverified'])} portability excluded, "
          f"{len(state['unavailable'])} unavailable.")
    if getattr(args, "verbose", False):
        report_selection((
            ("Skip release-specific", state["versioned"]),
            ("Skip excluded", state["custom"]), ("Skip unavailable", state["unavailable"]),
            ("Skip repository portability unverified", state["skipped_unverified"]),
            ("Already configured_packages, release-specific (preserved)", filter(release_specific, state["configured_packages"])),
            ("Already configured_packages, excluded (preserved)",
             (item for item in state["configured_packages"] if explicitly_excluded(item, state["patterns"]))),
        ))
        print("APT availability uses local indexes; task exclusions include known literal and configured_packages packages.")
    report_selection((
        ("Warning: repository portability unverified", set(state["additions"]) & state["unverified"]),
        ("Already configured_packages, repository portability unverified (preserved)", state["configured_packages"] & state["unverified"]),
        ("Already configured_packages, unavailable (preserved)", state["configured_packages"] - state["actual"]),
    ))


def collect(root, inventory, source, args):
    """Import manual packages only when current APT indexes provide a candidate."""
    installed, candidates, configured_packages, patterns, custom, versioned = _package_candidates(
        root, inventory, source, args)
    additions_sources, usable = _repository_state(source, args)
    state = _classify_package_candidates(candidates, configured_packages, usable, getattr(args, "exclude_unverified", False))
    state.update({"installed": installed, "candidates": candidates, "versioned": versioned,
                  "custom": custom, "configured_packages": configured_packages, "patterns": patterns})
    _report_package_candidates(args, state)
    source = merge_additions(source, "apt_sources", additions_sources)
    return merge_additions(source, "apt_packages", state["additions"])


def options(parser):
    """Accept an optional administrator-provided baseline of package names."""
    parser.add_argument("--exclude-unverified", action="store_true",
                        help="Exclude new packages whose repository portability cannot be verified")
    parser.add_argument("--sync-sources", action="store_true",
                        help="Import missing supported repository definitions into inventory")
    parser.add_argument("--key-url", action="append", default=[], metavar="KEYRING=HTTPS_URL",
                        help="Optional trusted signing-key download URL override (repeatable)")
    parser.add_argument("--baseline", action="append", type=Path, default=[], metavar="PATH",
                        help="Exclude whitespace-separated package names from this baseline file (repeatable)")
    parser.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                        help="Exclude a package name or wildcard pattern (repeatable)")
    parser.add_argument("--exclude-file", action="append", type=Path, default=[], metavar="PATH",
                        help="Read extra exclusion patterns, one per line (repeatable)")


if __name__ == "__main__":
    run_sync(collect, options=options)
