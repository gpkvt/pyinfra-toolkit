"""Shared APT source rendering and signing reference validation."""

import re


def signing_references(name, repo):
    """Validate signing references without accessing keyrings."""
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
        paths.append(path)
    return keys, [f"signed-by={','.join(paths + selectors)}"]


def deb822_text(repo, signed_by=None):
    """Render the managed Deb822 file without side effects."""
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
    return "\n".join(fields) + "\n"


def list_lines(repository, options):
    """Render traditional managed APT source lines."""
    options = list(options)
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
    return source_lines
