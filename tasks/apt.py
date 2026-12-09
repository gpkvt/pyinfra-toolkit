"""
Manage APT package updates, upgrades, and installations.

This module provides package management for Debian-based Linux hosts
using pyinfra.

Configuration:
    apt_packages (list[str]): Packages to install, retrieved from
        host.data.apt_packages. Defaults to an empty list.

    apt_sources (dict): Third-party APT repositories to configure,
        including their signing keys and repository definitions. Signing key paths must end in `.gpg`, `.asc`, or `.key`.
        Entries with enabled=False are retained as configuration fixtures
        but are not downloaded or added to the system.

Execution:
    1. Ensure the APT keyrings directory exists.
    2. Install downloaded or imported public signing keys and configure repositories.
    3. Update APT sources and upgrade packages when appropriate.
    4. Install configured packages and enabled Zsh dependencies in a single operation.
"""

import re
from io import BytesIO, StringIO

from pyinfra import host
from pyinfra.operations import apt, files
from pyinfra.operations.util import any_changed

from helpers.apt_state import apt_change_needed


def update_apt_sources(repository_operations):
    """Update APT, forcing an update when repositories have changed."""
    repositories_changed = any_changed(*repository_operations)

    forced_update = apt.update(
        name="Force APT update (repositories changed)",
        _if=repositories_changed,
    )

    cached_update = apt.update(
        name="Update APT sources",
        cache_time=14400,
        _if=lambda: not repositories_changed(),
    )

    return forced_update, cached_update


def upgrade_apt_packages(update_operations):
    """Upgrade packages only when an APT index update changed the index."""
    apt.upgrade(
        name="Update apt packages",
        auto_remove=True,
        _if=any_changed(*update_operations),
    )


def install_signing_key(name, key):
    """Deploy a single public keyring using the existing native operations."""
    key_path = key["path"]
    if not isinstance(key_path, str) or not key_path.endswith((".gpg", ".asc", ".key")):
        raise ValueError(
            f"APT keyring path for {name!r} must end in .gpg, .asc, or .key"
        )

    if "public_data" in key:
        if "url" in key or not re.fullmatch(
            r"/(?:etc/apt/keyrings|usr/share/keyrings)/[A-Za-z0-9_.-]+\.(?:gpg|asc|key)", key_path
        ):
            raise ValueError("Invalid imported APT signing-key configuration")
        public_data = bytes.fromhex(key["public_data"])
        if not public_data or len(public_data) > 1024 * 1024:
            raise ValueError("Invalid imported APT public key size")
        key_operation = files.put(
            name=f"Install {name} imported APT signing key",
            src=BytesIO(public_data),
            dest=key_path,
            user="root",
            group="root",
            mode="0644",
        )
    else:
        key_operation = apt.key(
            name=f"Install {name} APT signing key",
            src=key["url"],
            dest=key_path,
            keyid=key.get("keyid"),
        )
    return key_operation


def signing_options(name, repo, operations, installed_keys):
    """Preserve separate keyrings and fingerprint selectors, deduplicating installations."""
    keys = repo.get("keys", [repo["key"]] if "key" in repo else [])
    selectors = repo.get("signed_by_fingerprints", [])
    if not isinstance(keys, list) or not keys or not all(isinstance(key, dict) for key in keys):
        raise ValueError(f"APT repository {name!r} requires key and repository mappings")
    if not isinstance(selectors, list) or not all(
        isinstance(value, str) and re.fullmatch(r"[A-Fa-f0-9]{40}!?", value) for value in selectors
    ):
        raise ValueError("Invalid APT signing fingerprint selectors")
    paths = []
    for key in keys:
        path = key["path"]
        if not isinstance(path, str) or not re.fullmatch(
            r"/(?:etc/apt/keyrings|usr/share/keyrings)/[A-Za-z0-9_.-]+\.(?:gpg|asc|key)", path
        ):
            raise ValueError("APT signing keyring path must end in .gpg, .asc, or .key and use an allowed directory")
        if path in installed_keys:
            if installed_keys[path] != key:
                raise ValueError("Conflicting APT signing key definitions")
        else:
            operations.append(install_signing_key(name, key))
            installed_keys[path] = key
        paths.append(path)
    return [f"signed-by={','.join(paths + selectors)}"]


def deb822_repository(name, repo, signed_by=None):
    """Render a Deb822 source retaining its inline public key."""
    repository = repo["repository"]
    armor = repo.get("inline_key")
    if armor is not None and (not isinstance(armor, str) or not armor.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----\n") or not armor.rstrip().endswith("-----END PGP PUBLIC KEY BLOCK-----")):
        raise ValueError("Invalid inline APT signing key")
    fields = [
        "Types: " + " ".join(repository.get("types", ["deb"])),
        "URIs: " + repository["url"],
        "Suites: " + repository["distribution"],
        "Components: " + " ".join(repository.get("components", [])),
    ]
    if repository.get("architectures"):
        fields.append("Architectures: " + " ".join(repository["architectures"]))
    extra = repository.get("options", {})
    if not isinstance(extra, dict):
        raise ValueError("APT repository options must be a mapping")
    for field, value in extra.items():
        if isinstance(value, list):
            value = " ".join(value)
        valid_syntax = (re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", field)
                        and isinstance(value, str)
                        and re.fullmatch(r"[A-Za-z0-9_.,:/+@!% =~-]+", value))
        if not valid_syntax:
            raise ValueError("Unsafe or invalid APT repository option")
        reserved = field.lower() in {"types", "uris", "suites", "components", "architectures", "signed-by", "enabled"}
        unsafe_override = (
            (field.lower() in {"trusted", "allow-insecure", "allow-weak", "allow-downgrade-to-insecure"}
             and value.lower() != "no")
            or (field.lower() in {"check-date", "check-valid-until"} and value.lower() != "yes")
        )
        if reserved or unsafe_override:
            raise ValueError("Unsafe or invalid APT repository option")
        fields.append(f"{field}: {value}")
    if armor is not None:
        fields.append("Signed-By:")
        fields.extend(" " + (line or ".") for line in armor.rstrip().splitlines())
    else:
        fields.append("Signed-By: " + signed_by.replace(",", " "))
    return files.put(
        name=f"Configure {name} inline APT repository",
        src=StringIO("\n".join(fields) + "\n"),
        dest=f"/etc/apt/sources.list.d/{name}.sources",
        user="root", group="root", mode="0644",
    )


def deploy_apt():
    """Schedule repository, key and package operations in dependency order."""
    apt_sources = host.data.get("apt_sources", {})
    if not isinstance(apt_sources, dict):
        raise ValueError("apt_sources must be a mapping")

    # Repository names become filenames under /etc/apt/sources.list.d. Reject
    # path separators and traversal components before scheduling any operations.
    for name, repo in apt_sources.items():
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", name)
            or name in {".", ".."}
        ):
            raise ValueError(f"Invalid APT repository name: {name!r}")
        if not isinstance(repo, dict):
            raise ValueError(f"APT repository {name!r} configuration must be a mapping")

    files.directory(
        name="Ensure APT keyrings directory exists",
        path="/etc/apt/keyrings",
        mode="0755",
    )

    apt_repository_operations = []
    installed_keys = {}

    for name, repo in apt_sources.items():
        if repo.get("enabled", True) is False:
            continue

        repository = repo.get("repository")
        if not isinstance(repository, dict):
            raise ValueError(f"APT repository {name!r} requires key and repository mappings")
        if "inline_key" in repo:
            if "key" in repo or "keys" in repo or repo.get("signed_by_fingerprints"):
                raise ValueError("Inline signing key cannot be combined with external keyrings")
            apt_repository_operations.append(deb822_repository(name, repo))
            continue
        options = signing_options(name, repo, apt_repository_operations, installed_keys)
        if repository.get("options"):
            apt_repository_operations.append(deb822_repository(name, repo, options[0].partition("=")[2]))
            continue
        architectures = repository.get("architectures", [])
        components = repository.get("components", [])

        if architectures:
            options.append(f"arch={','.join(architectures)}")

        source_lines = []
        for repo_type in repository.get("types", ["deb"]):
            source = (
                f"{repo_type} "
                f"[{' '.join(options)}] "
                f"{repository['url']} "
                f"{repository['distribution']}"
            )
            if components:
                source += " " + " ".join(components)
            source_lines.append(source)

        repository_operation = files.template(
            name=f"Configure {name} APT repository",
            src="templates/apt_repository.list.j2",
            dest=f"/etc/apt/sources.list.d/{name}.list",
            mode="0644",
            repo_lines=source_lines,
        )
        apt_repository_operations.append(repository_operation)

    apt_packages = list(host.data.get("apt_packages", []))
    if host.data.get("zsh"):
        apt_packages.extend(["zsh", "playerctl", "zplug"])
    if host.data.get("local_network_cidr") and host.data.get("wireguard_interface") and host.data.get("vpn_enabled", True):
        apt_packages.append("wireguard-tools")
    if host.data.get("mullvad_extensions") and host.data.get("mullvad_browser_enabled", True):
        # Native files.download requires a downloader on the target.
        apt_packages.append("curl")
    if host.data.get("powerline_fonts"):
        apt_packages.extend(["curl", "unzip"])
    apt_packages = list(dict.fromkeys(apt_packages))
    apt_update = update_apt_sources(apt_repository_operations)
    upgrade_apt_packages(apt_update)

    if apt_packages:
        apt.packages(
            name="Install APT packages",
            packages=apt_packages,
            _if=lambda: apt_change_needed(host, apt_packages),
        )


deploy_apt()
