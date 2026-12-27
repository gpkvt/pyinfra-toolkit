"""Manage selected Mullvad Browser bookmarks/search policies and read saved resources."""

import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import sys
import tempfile
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

FOLDER = "Pyinfra Toolkit"
SECRET = re.compile(r"(?i)password|passwd|passphrase|secret|token|credential|api[._-]?key|session[._-]?id|auth|signature")
SECRET_VALUE = re.compile(r"(?i)(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}|-----BEGIN |Bearer\s+")
MAX_BYTES = 16 * 1024 * 1024


def title(value):
    """Use printable reviewed labels, not arbitrary browser metadata."""
    return isinstance(value, str) and bool(value.strip()) and value.isprintable() and len(value) <= 256 and not SECRET_VALUE.search(value)


def checked_url(value, search=False):
    """Reject credentials, unsafe schemes and sensitive query parameters."""
    if not isinstance(value, str) or not value.isprintable() or len(value) > 4096 or SECRET_VALUE.search(value):
        raise ValueError("Invalid browser URL")
    parsed = urlsplit(value)
    if not parsed.hostname or parsed.scheme not in ({"https"} if search else {"http", "https"}):
        raise ValueError("Unsupported browser URL scheme")
    if parsed.username or parsed.password or any(SECRET.search(key) or SECRET_VALUE.search(item) for key, item in parse_qsl(parsed.query, keep_blank_values=True)):
        raise ValueError("Potential credential in browser URL")
    if SECRET.search(parsed.fragment) or SECRET_VALUE.search(parsed.fragment):
        raise ValueError("Potential credential in browser URL")
    return value


def bookmark_entries(entries, depth=0):
    """Validate a reviewed ordered tree; never import history or bookmarklets."""
    if not isinstance(entries, list) or depth > 20 or len(entries) > 10000:
        raise ValueError("Invalid bookmark tree")
    names = set()
    for entry in entries:
        if not isinstance(entry, dict) or not title(entry.get("name")) or entry["name"] in names:
            raise ValueError("Invalid or ambiguous bookmark name")
        names.add(entry["name"])
        if set(entry) == {"name", "url"}:
            checked_url(entry["url"])
        elif set(entry) == {"name", "children"}:
            bookmark_entries(entry["children"], depth + 1)
        else:
            raise ValueError("Unsupported bookmark entry")
    return entries


def search_entries(entries):
    """Validate simple reviewed HTTPS search engines; no telemetry/suggestions added."""
    if not isinstance(entries, dict):
        raise ValueError("Search engines must be a mapping")
    aliases = set()
    for name, entry in entries.items():
        if not title(name) or not isinstance(entry, dict) or set(entry) - {"url", "alias", "post_data"}:
            raise ValueError("Invalid search engine")
        url = checked_url(entry.get("url"), search=True)
        if "post_data" in entry:
            data = entry["post_data"]
            if not isinstance(data, str) or not data.isprintable() or "{searchTerms}" not in data:
                raise ValueError("Search POST data requires a search placeholder")
            if any(SECRET.search(key) or SECRET_VALUE.search(value) for key, value in parse_qsl(data, keep_blank_values=True)):
                raise ValueError("Potential credential in search POST data")
        elif "{searchTerms}" not in url:
            raise ValueError("Search URL requires a search placeholder")
        if "alias" in entry:
            alias = entry["alias"]
            if not isinstance(alias, str) or not re.fullmatch(r"[A-Za-z0-9_@.-]{1,50}", alias) or alias in aliases:
                raise ValueError("Invalid or duplicate search alias")
            aliases.add(alias)
    return entries


def normalize(settings):
    """Validate both selected policy families."""
    if not isinstance(settings, dict) or set(settings) - {"bookmarks", "search_engines"}:
        raise ValueError("Invalid browser resource mapping")
    bookmark_entries(settings.get("bookmarks", []))
    search_entries(settings.get("search_engines", {}))
    return settings


def unique_object(pairs):
    """Reject duplicate keys in JSON rather than silently overwrite policies."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate browser policy key")
        result[key] = value
    return result


def merge_bookmarks(current, wanted):
    """Append missing bookmarks and recurse into selected folders; refuse name conflicts."""
    result = list(current)
    for entry in wanted:
        matches = [index for index, previous in enumerate(result) if isinstance(previous, dict) and previous.get("name") == entry["name"]]
        if len(matches) > 1:
            raise ValueError("Ambiguous existing bookmark")
        if not matches:
            result.append(entry)
            continue
        index = matches[0]
        previous = result[index]
        if previous == entry:
            continue
        if isinstance(previous.get("children"), list) and "children" in entry:
            result[index] = {**previous, "children": merge_bookmarks(previous["children"], entry["children"])}
        else:
            raise ValueError("Conflicting existing managed bookmark")
    return result


def merge_policy(original, settings):
    """Preserve all unrelated policies; manage only additive toolkit bookmarks/searches."""
    normalize(settings)
    document = json.loads(original, object_pairs_hook=unique_object) if original else {"policies": {}}
    if not isinstance(document, dict) or not isinstance(document.get("policies"), dict):
        raise ValueError("Invalid browser distribution policy")
    policies = dict(document["policies"])
    if settings.get("bookmarks"):
        bookmarks = policies.get("ManagedBookmarks", [])
        if not isinstance(bookmarks, list):
            raise ValueError("Invalid existing managed bookmarks")
        policies["ManagedBookmarks"] = merge_bookmarks(bookmarks, [{"name": FOLDER, "children": settings["bookmarks"]}])
    if settings.get("search_engines"):
        engines = policies.get("SearchEngines", {})
        if not isinstance(engines, dict) or not isinstance(engines.get("Add", []), list):
            raise ValueError("Invalid existing search policy")
        current = list(engines.get("Add", []))
        for name, entry in sorted(settings["search_engines"].items()):
            wanted = {"Name": name, "URLTemplate": entry["url"], "Method": "POST" if "post_data" in entry else "GET"}
            if "post_data" in entry:
                wanted["PostData"] = entry["post_data"]
            if "alias" in entry:
                wanted["Alias"] = entry["alias"]
            matches = [item for item in current if isinstance(item, dict) and item.get("Name") == name]
            if matches:
                if len(matches) != 1 or any(matches[0].get(key, "GET" if key == "Method" else None) != value for key, value in wanted.items()):
                    raise ValueError("Conflicting existing search engine")
            else:
                if "Alias" in wanted and any(isinstance(item, dict) and item.get("Alias") == wanted["Alias"] for item in current):
                    raise ValueError("Conflicting existing search alias")
                current.append(wanted)
        policies["SearchEngines"] = {**engines, "Add": current}
    updated = {**document, "policies": policies}
    return original if updated == document else json.dumps(updated, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def safe_file(path, maximum=MAX_BYTES):
    """Reject links, foreign owners, special files and oversized input."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe browser resource path")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_size > maximum:
        raise ValueError("Unsafe browser resource")
    return info


def reconcile(path, settings, apply=False):
    """Compare privately and atomically update only the distribution policy on drift."""
    normalize(settings)
    if not any(settings.values()):
        return False
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise ValueError("Unsafe browser distribution directory")
    if any(item.is_symlink() for item in path.parents):
        raise ValueError("Unsafe browser distribution path")
    try:
        info = safe_file(path)
    except FileNotFoundError:
        info = None
    original = path.read_text(encoding="utf-8") if info else None
    updated = merge_policy(original, settings)
    if updated == original:
        return False
    if not apply:
        return True
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-policy-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else 0o644)
            if info and os.fstat(handle.fileno()).st_gid != info.st_gid:
                os.fchown(handle.fileno(), -1, info.st_gid)
            handle.write(updated.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
            if info is None:
                os.link(temporary, path)
            else:
                current = safe_file(path)
                if current.st_ino != info.st_ino or path.read_text(encoding="utf-8") != original:
                    raise ValueError("Browser policy changed during deployment")
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return True


def bookmark_tree(connection, parent, seen, depth=0):
    """Read only bookmarked URLs via the selected folder's descendants."""
    if depth > 20 or parent in seen:
        raise ValueError("Invalid bookmark folder nesting")
    result = []
    seen = seen | {parent}
    rows = connection.execute(
        "SELECT b.id,b.type,b.title,p.url FROM moz_bookmarks b LEFT JOIN moz_places p ON b.fk=p.id "
        "WHERE b.parent=? ORDER BY b.position,b.id", (parent,)
    )
    for identifier, kind, name, url in rows:
        if kind == 1:
            result.append({"name": name, "url": url})
        elif kind == 2:
            result.append({"name": name, "children": bookmark_tree(connection, identifier, seen, depth + 1)})
    return result


def discover_bookmarks(path, folders):
    """Read a closed browser's saved bookmark database, never its history."""
    safe_file(path, maximum=2**31)
    for suffix in ("-wal", "-journal"):
        pending = Path(str(path) + suffix)
        if pending.exists() and pending.stat().st_size:
            raise ValueError("Close the browser before reading saved bookmarks")
    uri = path.absolute().as_uri() + "?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    try:
        result = []
        for name in folders:
            rows = connection.execute("SELECT id,title FROM moz_bookmarks WHERE type=2 AND (title=? OR guid=?)", (name, name)).fetchall()
            if len(rows) != 1:
                raise ValueError("Select a unique bookmark folder title or GUID")
            identifier, label = rows[0]
            result.append({"name": label or name, "children": bookmark_tree(connection, identifier, set())})
        return bookmark_entries(result)
    finally:
        connection.close()


def decompress_search(source):
    """Decode Mozilla's bounded mozLz4 JSON block without external commands."""
    if not source.startswith(b"mozLz40\0") or len(source) < 12:
        raise ValueError("Unsupported Mozilla search file")
    size = struct.unpack_from("<I", source, 8)[0]
    if size > MAX_BYTES:
        raise ValueError("Mozilla search file too large")
    data = source[12:]
    output = bytearray()
    position = 0

    def length(initial):
        nonlocal position
        if initial == 15:
            while position < len(data):
                extra = data[position]
                position += 1
                initial += extra
                if extra != 255:
                    return initial
            raise ValueError("Truncated Mozilla search data")
        return initial

    while position < len(data):
        token = data[position]
        position += 1
        literals = length(token >> 4)
        if position + literals > len(data) or len(output) + literals > size:
            raise ValueError("Invalid Mozilla search literal length")
        output.extend(data[position:position + literals])
        position += literals
        if position == len(data):
            break
        if position + 2 > len(data):
            raise ValueError("Invalid Mozilla search offset")
        offset = struct.unpack_from("<H", data, position)[0]
        position += 2
        count = length(token & 15) + 4
        if offset == 0 or offset > len(output) or len(output) + count > size:
            raise ValueError("Invalid Mozilla search match")
        for _ in range(count):
            output.append(output[-offset])
    if len(output) != size:
        raise ValueError("Invalid Mozilla search decoded size")
    return json.loads(output, object_pairs_hook=unique_object)


def _selected_search_engine(document, name):
    """Resolve one unique user/policy search engine by its explicit name."""
    matches = [item for item in document["engines"] if isinstance(item, dict)
               and item.get("_name") == name and item.get("_loadPath") in {"[user]", "[policy]"}]
    if len(matches) != 1:
        raise ValueError("Select a unique user-created search engine")
    return matches[0]


def _search_html_url(engine):
    """Select the sole HTML search URL from a reviewed engine definition."""
    urls = [item for item in engine.get("_urls", []) if item.get("type", "text/html") == "text/html"]
    if len(urls) != 1:
        raise ValueError("Unsupported search URL definition")
    return urls[0]


def _search_parameters(url):
    """Validate and encode only literal name/value search parameters."""
    params = url.get("params", [])
    if not isinstance(params, list) or any(set(item) != {"name", "value"} for item in params):
        raise ValueError("Unsupported dynamic search parameters")
    return urlencode([(item["name"], item["value"]) for item in params], safe="{}")


def _search_engine_entry(engine, url, encoded):
    """Build one supported GET/POST search entry with safe query preservation."""
    template = url["template"].replace("%7BsearchTerms%7D", "{searchTerms}")
    entry = {"url": template}
    method = url.get("method", "GET")
    if method == "POST":
        entry["post_data"] = encoded
    elif method == "GET":
        parsed = urlsplit(template)
        query = "&".join(filter(None, (parsed.query, encoded)))
        entry["url"] = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))
    else:
        raise ValueError("Unsupported search method")
    aliases = engine.get("_definedAliases", [])
    alias = engine.get("_metaData", {}).get("alias") or (aliases[0] if len(aliases) == 1 else None)
    if alias:
        entry["alias"] = alias
    return entry


def discover_search(source, names):
    """Extract explicitly selected user/policy search definitions, not built-in engines."""
    document = decompress_search(source)
    if not isinstance(document, dict) or not isinstance(document.get("engines"), list):
        raise ValueError("Unsupported saved search engine schema")
    result = {}
    for name in names:
        engine = _selected_search_engine(document, name)
        url = _search_html_url(engine)
        result[name] = _search_engine_entry(engine, url, _search_parameters(url))
    return search_entries(result)


def main():
    """Private policy deployment status/apply protocol."""
    try:
        mode, filename = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Invalid browser policy mode")
        changed = reconcile(Path(filename), json.load(sys.stdin), apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError):
        print("Cannot safely manage selected browser resources; review policy privately.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
