"""Read-only APT repository discovery and conservative portability checks."""

from dataclasses import dataclass
import re
import os
import platform
import subprocess
import tempfile
import stat
from pathlib import Path
from urllib.parse import urlsplit
import hashlib
from hashlib import sha256

from sync_common import contains_secret
from sync_inventory import assignment, read_command

KEYRING = re.compile(r"/(?:etc/apt/keyrings|usr/share/keyrings)/[A-Za-z0-9_.-]+\.(?:gpg|asc|key)")
FINGERPRINT = re.compile(r"[A-Fa-f0-9]{40}!?")
TOKEN = re.compile(r"[A-Za-z0-9_.+/-]+")
DISTRO_ORIGINS = {
    "debian": {"Debian", "Debian-Security"},
    "ubuntu": {"Ubuntu"},
    "pop": {"Ubuntu", "pop-os-release", "system76"},
}
INDEX_LINE = re.compile(r"\s*-?\d+\s+(https?://\S+)\s+(\S+)\s+\S+\s+Packages\s*$")


def public_url(value, *, https_only=False):
    """Reject credentials, query strings, fragments and unsafe source syntax."""
    if not isinstance(value, str) or not re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::[0-9]+)?/[A-Za-z0-9._~+/-]*", value):
        return False
    parsed = urlsplit(value)
    return (not https_only or parsed.scheme == "https") and not contains_secret(value)


def signing_definition(value):
    """Preserve every keyring and explicit fingerprint restriction."""
    if value.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----"):
        if not value.rstrip().endswith("-----END PGP PUBLIC KEY BLOCK-----"):
            return None
        return {"inline_key": value.rstrip() + "\n"}
    tokens = re.split(r"[\s,]+", value.strip())
    paths = sorted({item for item in tokens if KEYRING.fullmatch(item)})
    selectors = sorted({item.upper() for item in tokens if FINGERPRINT.fullmatch(item)})
    if not (paths or selectors) or any(not (KEYRING.fullmatch(item) or FINGERPRINT.fullmatch(item))
                        for item in tokens):
        return None
    if len(paths) == 1 and not selectors:
        return {"key": {"path": paths[0]}}
    if not paths:
        return {"keys": [], "signed_by_fingerprints": selectors, "global_fingerprint_source": True}
    return {"keys": [{"path": path} for path in paths], "signed_by_fingerprints": selectors}


def signing_keys(definition):
    """Return all key mappings without weakening legacy single-key configuration."""
    return definition.get("keys", [definition["key"]] if "key" in definition else [])


@dataclass(frozen=True)
class SourceOptions:
    """APT source suite, architecture, component and signing policy."""

    components: tuple | list
    architectures: tuple | list
    types: tuple | list
    key: str


def source_definition(url, suite, *args, options=None):
    """Represent only options supported without weakening APT verification."""
    if options is not None and args:
        raise ValueError("Pass APT source options either positionally or by keyword")
    if options is None and args:
        if isinstance(args[0], SourceOptions) and len(args) == 1:
            options = args[0]
        else:
            options = SourceOptions(*args)
    if not isinstance(options, SourceOptions):
        raise ValueError("APT source options must be a SourceOptions instance")
    if not public_url(url) or not TOKEN.fullmatch(suite):
        return None
    if not all(TOKEN.fullmatch(value) for value in options.components + options.architectures):
        return None
    if not options.types or not set(options.types) <= {"deb", "deb-src"}:
        return None
    signing = signing_definition(options.key)
    if signing is None:
        return None
    return {
        **signing,
        "repository": {
            "url": url.rstrip("/"), "distribution": suite,
            "components": options.components, "architectures": options.architectures, "types": options.types,
        },
    }


# Map traditional one-line names to equivalent Deb822 fields.
OPTION_NAMES = {
    "arch+": "Architectures-Add", "arch-": "Architectures-Remove",
    "lang": "Languages", "lang+": "Languages-Add", "lang-": "Languages-Remove",
    "target": "Targets", "target+": "Targets-Add", "target-": "Targets-Remove",
}
CORE_FIELDS = {"types", "uris", "suites", "components", "architectures", "signed-by", "enabled"}
SAFE_FALSE = {"trusted", "allow-insecure", "allow-weak", "allow-downgrade-to-insecure"}
SAFE_TRUE = {"check-valid-until", "check-date"}


def repository_options(fields):
    """Preserve syntactically valid fields but reject unsafe authentication overrides."""
    options = {}
    for name, value in fields.items():
        name = OPTION_NAMES.get(name.lower(), name.title())
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", name):
            print("Warning: skipped APT source with invalid option name.")
            return None
        value = " ".join(value.split())
        lower = name.lower()
        invalid_value = (not value or contains_secret(value)
                         or not re.fullmatch(r"[A-Za-z0-9_.,:/+@!% =~-]+", value))
        unsafe_override = ((lower in SAFE_FALSE and value.lower() != "no")
                           or (lower in SAFE_TRUE and value.lower() != "yes"))
        if invalid_value or unsafe_override or lower in CORE_FIELDS:
            print(f"Warning: skipped APT source with unsafe or unsupported option {name}.")
            return None
        if lower in {"valid-until-min", "valid-until-max", "date-max-future"} and not value.isdecimal():
            print(f"Warning: skipped APT source with invalid numeric option {name}.")
            return None
        options[name] = value
    return options


def add_source_options(definition, options, enabled=True):
    """Attach canonical source options without changing the legacy schema."""
    if options:
        definition["repository"]["options"] = options
    if not enabled:
        definition["enabled"] = False
    return definition


def list_sources(text):
    """Yield supported traditional definitions; do not broaden unknown options."""
    for line in text.splitlines():
        line = line.partition("#")[0].strip()
        match = re.fullmatch(r"(deb(?:-src)?)\s+\[([^\]]+)\]\s+(\S+)\s+(\S+)(?:\s+(.*))?", line)
        if not match:
            continue
        kind, raw_options, url, suite, components = match.groups()
        options = {}
        for item in raw_options.split():
            key, separator, value = item.partition("=")
            if not separator or key in options:
                break
            options[key] = value
        else:
            definition = source_definition(url, suite, SourceOptions(
                (components or "").split(), options["arch"].split(",") if options.get("arch") else [],
                [kind], options.get("signed-by", "")))
            extra = repository_options({key: value.replace(",", " ") if key in OPTION_NAMES else value
                                        for key, value in options.items() if key not in {"arch", "signed-by"}})
            if definition and extra is not None:
                yield add_source_options(definition, extra)


def deb822_sources(text):
    """Read simple enabled Deb822 stanzas, refusing unrepresentable fields."""
    for paragraph in re.split(r"\n\s*\n", text):
        fields = {}
        key = None
        for line in paragraph.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line[0].isspace():
                if key is None:
                    break
                continuation = line.strip()
                fields[key] += "\n" + ("" if continuation == "." else continuation)
                continue
            key, separator, value = line.partition(":")
            key = key.lower()
            if not separator or not re.fullmatch(r"[a-z][a-z0-9-]*", key) or key in fields:
                break
            fields[key] = value.strip()
        else:
            enabled = fields.get("enabled", "yes").lower()
            if enabled not in {"yes", "no"}:
                continue
            extra = repository_options({key: value for key, value in fields.items() if key not in CORE_FIELDS})
            if extra is None:
                continue
            urls = fields.get("uris", "").split()
            suites = fields.get("suites", "").split()
            for url in urls:
                for suite in suites:
                    definition = source_definition(url, suite, SourceOptions(
                        fields.get("components", "").split(), fields.get("architectures", "").split(),
                        fields.get("types", "").split(), fields.get("signed-by", "").strip()))
                    if definition:
                        yield add_source_options(definition, extra, enabled == "yes")


def discover_sources(apt_dir=Path("/etc/apt")):
    """Read standard source files, without reading key material or writing APT state."""
    paths = [apt_dir / "sources.list", *sorted((apt_dir / "sources.list.d").glob("*.list")),
             *sorted((apt_dir / "sources.list.d").glob("*.sources"))]
    for path in paths:
        if path.is_file():
            parse = deb822_sources if path.suffix == ".sources" else list_sources
            yield from parse(path.read_text(encoding="utf-8"))


def distribution_indexes(policy, os_id, codename):
    """Classify current distribution indexes using APT release metadata.

    Origin is a portability hint, not a substitute for APT authentication.
    """
    origins = DISTRO_ORIGINS.get(os_id, set())
    result = set()
    index = None
    for line in policy.splitlines():
        match = INDEX_LINE.fullmatch(line)
        if match:
            index = (match.group(1).rstrip("/"), match.group(2))
        elif index and line.strip().startswith("release "):
            fields = dict(item.split("=", 1) for item in line.strip()[8:].split(",") if "=" in item)
            if (codename and fields.get("o") in origins
                    and fields.get("n") in {codename, codename + "-security", codename + "-updates",
                                            codename + "-backports", codename + "-proposed"}):
                result.add(index)
            index = None
        elif not line.strip().startswith("origin "):
            index = None
    return result


def local_distribution_indexes():
    """Use the host's OS identity and release codename without executing shell files."""
    policy = read_command("env", "LC_ALL=C", "apt-cache", "-o", "Dir::Cache::pkgcache=",
                          "-o", "Dir::Cache::srcpkgcache=", "policy")
    release = platform.freedesktop_os_release()
    return distribution_indexes(policy, release.get("ID", ""),
                                release.get("VERSION_CODENAME", release.get("UBUNTU_CODENAME", "")))


def public_key_material(path):
    """Read a bounded keyring and validate public OpenPGP packets using isolated GnuPG."""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            data = stream.read(1024 * 1024 + 1)
        return validate_public_key(data, Path(path).suffix)
    except OSError:
        return None


def validate_public_key(data, suffix):
    """Validate public packets without importing into the user keyring."""
    try:
        if not data or len(data) > 1024 * 1024:
            return None
        # Reject keybox files, secret packets and non-public packet types. GPG
        # validates the structure below; no key is imported into a real keyring.
        with tempfile.TemporaryDirectory(prefix="pyinfra-apt-key-") as home:
            command = ["gpg", "--no-options", "--homedir", home, "--batch", "--no-tty"]
            packets = subprocess.run(
                [*command, "--list-packets"], input=data, capture_output=True, timeout=15, check=True,
                env={**os.environ, "LC_ALL": "C"},
            ).stdout
            tags = re.findall(rb"^:([^:\n]+):", packets, re.MULTILINE)
            if not tags or b"public key packet" not in tags or not set(tags) <= {
                b"public key packet", b"public sub key packet", b"user ID packet",
                b"signature packet", b"user attribute packet",
            }:
                return None
            shown = subprocess.run(
                [*command, "--with-colons", "--show-keys"], input=data,
                capture_output=True, timeout=15, check=True,
            ).stdout
        fingerprints = sorted({line.split(b":")[9].decode("ascii")
                               for line in shown.splitlines() if line.startswith(b"fpr:")})
        if not fingerprints or not all(re.fullmatch(r"[A-F0-9]{40}|[A-F0-9]{64}", item)
                                       for item in fingerprints):
            return None
        # ASCII armor is stored directly; binary keys are represented by hex
        # so the existing literal inventory writer can commit both atomically.
        armored = data.startswith(b"-----BEGIN PGP PUBLIC KEY BLOCK-----")
        if (suffix == ".asc" and not armored) or (suffix == ".gpg" and armored):
            return None
        return {"public_data": data.hex(), "fingerprints": fingerprints}
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        return None


def source_id(definition):
    """Stable identity includes suite and trust configuration, not local filenames."""
    repo = definition["repository"]
    return (repo["url"].rstrip("/"), repo["distribution"],
            tuple(sorted(repo.get("components", []))),
            tuple(sorted(repo.get("architectures", []))),
            tuple(sorted(repo.get("options", {}).items())),
            tuple(sorted(repo.get("types", ["deb"]))),
            tuple(sorted(key["path"] for key in signing_keys(definition))) if not definition.get("global_fingerprint_source") else (),
            tuple(sorted(definition.get("signed_by_fingerprints", []))),
            sha256(definition["inline_key"].encode()).hexdigest() if "inline_key" in definition else None)


def repository_indexes(definition):
    """Return APT policy URI/suite-component pairs for binary packages."""
    repo = definition["repository"]
    if "deb" not in repo.get("types", ["deb"]):
        return set()
    suite = repo["distribution"]
    return {(repo["url"].rstrip("/"), suite + "/" + component)
            for component in repo.get("components", [])} or {(repo["url"].rstrip("/"), suite)}


def key_urls(values):
    """Require an explicitly supplied HTTPS signing-key download URL per keyring."""
    urls = {}
    for value in values:
        path, separator, url = value.partition("=")
        if not separator or not KEYRING.fullmatch(path) or not public_url(url, https_only=True):
            raise ValueError("Invalid APT signing-key mapping")
        if path in urls and urls[path] != url:
            raise ValueError("Conflicting APT signing-key mapping")
        urls[path] = url
    return urls


def configured_signing(definition):
    """Check that every referenced key has a deployment source."""
    if "inline_key" in definition:
        return bool(definition.get("inline_fingerprints"))
    keys = signing_keys(definition)
    return bool(keys) and all(key.get("url") or key.get("public_data") for key in keys)


def export_selected_keys(selectors):
    """Export only specified public keys from the conventional global APT trust files."""
    try:
        paths = [Path("/etc/apt/trusted.gpg"), *sorted(Path("/etc/apt/trusted.gpg.d").glob("*.gpg")),
                 *sorted(Path("/etc/apt/trusted.gpg.d").glob("*.asc"))]
        with tempfile.TemporaryDirectory(prefix="pyinfra-apt-trust-") as home:
            command = ["gpg", "--no-options", "--homedir", home, "--batch", "--no-tty"]
            for path in paths:
                if not path.is_file():
                    continue
                material = public_key_material(str(path))
                if material:
                    subprocess.run([*command, "--import"], input=bytes.fromhex(material["public_data"]),
                                   capture_output=True, check=True, timeout=15)
            exported = []
            for selector in selectors:
                fingerprint = selector.rstrip("!")
                data = subprocess.run([*command, "--export", fingerprint], capture_output=True,
                                      check=True, timeout=15).stdout
                material = validate_public_key(data, ".gpg")
                if not material or fingerprint not in material["fingerprints"]:
                    return None
                exported.append(data)
        material = validate_public_key(b"".join(exported), ".gpg")
        if material:
            path = "/etc/apt/keyrings/pyinfra-selected-" + sha256(repr(selectors).encode()).hexdigest()[:20] + ".gpg"
            return {"keys": [{"path": path, **material}]}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def _import_inline_signing(definition):
    """Validate and retain only reviewed inline public-key material."""
    try:
        data = definition["inline_key"].encode("ascii")
    except UnicodeError:
        return None
    material = validate_public_key(data, ".asc")
    return {"inline_fingerprints": material["fingerprints"]} if material else None


def _import_global_signing(definition):
    """Export only public keys matching explicit global fingerprint selectors."""
    return export_selected_keys(definition["signed_by_fingerprints"])


def _import_repository_keys(definition, urls, cached_keys):
    """Validate all selected keyrings and preserve every signing restriction."""
    keys = []
    for key in signing_keys(definition):
        path = key["path"]
        if path not in cached_keys:
            cached_keys[path] = {"url": urls[path]} if path in urls else public_key_material(path)
        if not cached_keys[path]:
            return None
        keys.append({**key, **cached_keys[path]})
    if not keys:
        return None
    return {"key": keys[0]} if "key" in definition else {"keys": keys}


def import_signing(definition, urls, cached_keys):
    """Import all keyrings atomically; never omit one of the signing restrictions."""
    if "inline_key" in definition:
        return _import_inline_signing(definition)
    if definition.get("global_fingerprint_source"):
        return _import_global_signing(definition)
    return _import_repository_keys(definition, urls, cached_keys)


@dataclass(frozen=True)
class SourcePlanOptions:
    """Explicit source import, trust, and reporting controls."""

    sync: bool = False
    urls: dict | None = None
    distro_indexes: tuple | set = ()
    verbose: bool = False
    diff: bool = False


def _index_existing_sources(source):
    """Index inventory source identities without losing duplicate names."""
    existing, _ = assignment(source, "apt_sources")
    existing = existing if existing is not None else {}
    if not isinstance(existing, dict):
        raise ValueError("apt_sources must be a mapping")
    known = {}
    for name, definition in existing.items():
        known.setdefault(source_id(definition), []).append((name, definition))
    return existing, known


def _record_existing_source(identity, known, state):
    """Reuse enabled, explicitly configured signing sources for package indexes."""
    if identity not in known:
        return False
    for _, current in known[identity]:
        if current.get("enabled", True) and configured_signing(current):
            state["usable"].update(repository_indexes(current))
    return True


def _stage_source_import(definition, options, state, known, existing):
    """Stage a reviewed source and signing keys, without writing inventory."""
    identity = source_id(definition)
    if _record_existing_source(identity, known, state):
        return
    state["missing"] += 1
    if not options.sync:
        return
    name = "imported-" + hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
    if name in existing or name in state["additions"]:
        return
    signing = import_signing(definition, options.urls or {}, state["cached_keys"])
    if signing is None:
        return
    definition = {**definition, **signing, "enabled": definition.get("enabled", True)}
    state["additions"][name] = definition
    known[identity] = [(name, definition)]
    if definition["enabled"]:
        state["usable"].update(repository_indexes(definition))


def _report_source_plan(options, state):
    """Print a stable summary and warn when some sources remain unimported."""
    missing, additions = state["missing"], state["additions"]
    if options.verbose or not options.diff:
        print(f"APT sources: {missing} missing, {len(additions)} proposed.")
    if missing > len(additions):
        print("Warning: some sources were not imported; use --sync-sources, or review unsupported or unreadable public keys.")


def source_plan(source, definitions, options=None, **legacy_options):
    """Preserve existing entries and return additions and reproducible index pairs."""
    if options is None and legacy_options:
        options = SourcePlanOptions(**legacy_options)
    options = SourcePlanOptions() if options is None else options
    existing, known = _index_existing_sources(source)
    state = {"additions": {}, "usable": set(options.distro_indexes), "missing": 0, "cached_keys": {}}
    for definition in definitions:
        indexes = repository_indexes(definition)
        if definition.get("enabled", True) and indexes and indexes <= set(options.distro_indexes):
            continue
        _stage_source_import(definition, options, state, known, existing)
    _report_source_plan(options, state)
    return state["additions"], state["usable"]
