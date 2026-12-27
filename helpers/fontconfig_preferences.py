"""Validate, render and discover reviewed Fontconfig rules and aliases."""

import re
import xml.etree.ElementTree as ET

SCHEMA = {
    "antialias": bool, "hinting": bool, "autohint": bool, "embeddedbitmap": bool,
    "lcdfilter": {"lcdnone", "lcddefault", "lcdlight", "lcdlegacy"},
    "aliases": "font-aliases", "rules": "font-rules",
    "hintstyle": {"hintnone", "hintslight", "hintmedium", "hintfull"},
    "rgba": {"none", "rgb", "bgr", "vrgb", "vbgr"},
    "sans-serif": "fonts", "serif": "fonts", "monospace": "fonts",
}

def valid(value, rule):
    """Validate selected font names, alias lists, rendering values and rules."""
    if rule is bool:
        result = isinstance(value, bool)
    elif isinstance(rule, set):
        result = isinstance(value, str) and value in rule
    elif rule == "font-name":
        result = (isinstance(value, str) and value == value.strip()
                  and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .,_+-]{0,80}", value))
                  and not re.search(r"(?i)\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}", value))
    elif rule == "fonts":
        result = isinstance(value, list) and bool(value) and all(valid(item, "font-name") for item in value)
    elif rule == "font-aliases":
        result = isinstance(value, dict) and all(
            valid(key, "font-name") and key not in {"sans-serif", "serif", "monospace"}
            and valid(fonts, "fonts") and key not in fonts for key, fonts in value.items())
    elif rule == "font-rules":
        result = isinstance(value, list) and bool(value) and all(valid_font_rule(item) for item in value)
    else:
        result = False
    return result

FONT_EDITS = {"antialias", "hinting", "autohint", "embeddedbitmap", "lcdfilter", "hintstyle", "rgba"}
FONT_NUMERIC_TESTS = {"size", "pixelsize", "dpi"}
FONT_TEXT_TESTS = {"family", "style", "lang"}
FONT_ORDER_COMPARISONS = {"eq", "not_eq", "less", "less_eq", "more", "more_eq"}


def valid_font_test(test):
    """Allow explicit scalar predicates, not arbitrary Fontconfig expressions."""
    if not isinstance(test, dict) or set(test) != {"name", "compare", "value"}:
        return False
    name, compare, value = test["name"], test["compare"], test["value"]
    if not isinstance(name, str) or not isinstance(compare, str):
        return False
    if name in FONT_NUMERIC_TESTS:
        return (compare in FONT_ORDER_COMPARISONS and isinstance(value, (int, float))
                and not isinstance(value, bool) and 0 < value <= 10000)
    if name not in FONT_TEXT_TESTS or compare not in {"eq", "not_eq", "contains", "not_contains"}:
        return False
    if name == "lang":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", value))
    return valid(value, "font-name")


def valid_font_rule(rule):
    """Validate a nonempty ordered match with allowlisted rendering assignments."""
    if not isinstance(rule, dict) or set(rule) != {"target", "tests", "edits"}:
        return False
    target, tests, edits = rule["target"], rule["tests"], rule["edits"]
    return (target in ("pattern", "font") and isinstance(tests, list) and bool(tests)
            and all(valid_font_test(test) for test in tests)
            and isinstance(edits, dict) and bool(edits) and set(edits) <= FONT_EDITS
            and all(valid(value, SCHEMA[key]) for key, value in edits.items()))


def render_font_edits(match, edits):
    """Append typed assignments in deterministic order."""
    for key, value in sorted(edits.items()):
        edit = ET.SubElement(match, "edit", {"name": key, "mode": "assign"})
        ET.SubElement(edit, "bool" if isinstance(value, bool) else "const").text = ("true" if value else "false") if isinstance(value, bool) else value


def render_font_rule(root, rule):
    """Keep rule and predicate order; append after the default assignments."""
    match = ET.SubElement(root, "match", {"target": rule["target"]})
    for test in rule["tests"]:
        node = ET.SubElement(match, "test", {"name": test["name"], "compare": test["compare"]})
        numeric = test["name"] in FONT_NUMERIC_TESTS
        value = float(test["value"]) if numeric else test["value"]
        ET.SubElement(node, "double" if numeric else "string").text = str(value)
    render_font_edits(match, rule["edits"])


def _font_test(child, edits):
    """Parse one supported Fontconfig condition or reject it."""
    if len(child) != 1 or child[0].attrib or len(child[0]) or child[0].text is None:
        return None
    name, raw = child.get("name"), child[0].text
    if child.tag != "test" or edits or set(child.attrib) != {"name", "compare"}:
        return None
    if name in FONT_NUMERIC_TESTS and child[0].tag == "double":
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", raw):
            return None
        value = float(raw)
    elif name in FONT_TEXT_TESTS and child[0].tag == "string":
        value = raw
    else:
        return None
    return {"name": name, "compare": child.get("compare"), "value": value}


def _font_edit(child, edits):
    """Parse one supported Fontconfig assignment without duplicate keys."""
    if (len(child) != 1 or child[0].attrib or len(child[0]) or child[0].text is None
            or child.tag != "edit" or set(child.attrib) != {"name", "mode"}
            or child.get("mode") != "assign"):
        return None
    name, raw = child.get("name"), child[0].text
    if name not in FONT_EDITS or name in edits:
        return None
    schema = SCHEMA[name]
    if child[0].tag != ("bool" if schema is bool else "const"):
        return None
    if schema is bool and raw not in {"true", "false"}:
        return None
    return raw == "true" if schema is bool else raw


def read_font_rule(match):
    """Import a complete supported rule, or skip it without changing its meaning."""
    if set(match.attrib) != {"target"} or match.get("target") not in {"pattern", "font"}:
        return None
    tests, edits = [], {}
    for child in match:
        test = _font_test(child, edits)
        if test is not None:
            tests.append(test)
            continue
        value = _font_edit(child, edits)
        if value is None:
            return None
        edits[child.get("name")] = value
    rule = {"target": match.get("target"), "tests": tests, "edits": edits}
    return rule if valid_font_rule(rule) else None


def render_fonts(options):
    """Generate a dedicated Fontconfig XML fragment using structured XML elements."""
    root = ET.Element("fontconfig")
    attributes = {key: value for key, value in options.items() if key in FONT_EDITS}
    if attributes:
        render_font_edits(ET.SubElement(root, "match", {"target": "font"}), attributes)
    aliases = {name: options[name] for name in ("sans-serif", "serif", "monospace") if name in options}
    aliases.update(sorted(options.get("aliases", {}).items()))
    for name, fonts in aliases.items():
        alias = ET.SubElement(root, "alias")
        ET.SubElement(alias, "family").text = name
        preferred = ET.SubElement(alias, "prefer")
        for font in fonts:
            ET.SubElement(preferred, "family").text = font
    for rule in options.get("rules", []):
        render_font_rule(root, rule)
    ET.indent(root, space="  ")
    return '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n<!-- Managed by pyinfra-toolkit -->\n' + ET.tostring(root, encoding="unicode") + "\n"


def _font_xml(text):
    """Parse Fontconfig XML or raise a fixed safe syntax diagnostic."""
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise ValueError("Invalid Fontconfig XML") from None


def _collect_font_assignments(root):
    """Collect only complete supported unconditional font-target assignments."""
    raw = {}
    for match in root.findall("match"):
        if any(child.tag == "test" for child in match):
            continue
        if match.attrib != {"target": "font"} or any(child.tag != "edit" for child in match):
            continue
        for edit in match:
            key = edit.get("name")
            if key in FONT_EDITS and edit.get("mode") == "assign" and len(edit) == 1:
                raw[key] = edit[0].text or ""
    return raw


def _font_alias_entry(alias):
    """Return one safe Fontconfig alias declaration, otherwise skip it."""
    if alias.attrib or [child.tag for child in alias] != ["family", "prefer"]:
        return None
    family_node, preferred = alias
    if (family_node.attrib or len(family_node) or preferred.attrib
            or any(child.tag != "family" or child.attrib or len(child) for child in preferred)):
        return None
    return family_node.text, [element.text for element in alias.findall("prefer/family")]


def _add_font_alias(name, fonts, result):
    """Add a valid generic or custom alias and reject duplicate selected names."""
    if name in {"sans-serif", "serif", "monospace"} and valid(fonts, "fonts"):
        if name in result:
            raise ValueError("Duplicate selected Fontconfig alias")
        result[name] = fonts
    elif valid(name, "font-name") and valid({name: fonts}, "font-aliases"):
        aliases = result.setdefault("aliases", {})
        if name in aliases:
            raise ValueError("Duplicate selected Fontconfig alias")
        aliases[name] = fonts


def _apply_font_assignments(raw, result):
    """Convert and validate selected unconditional font assignments."""
    for key, value in raw.items():
        parsed = value
        if SCHEMA[key] is bool:
            if value.lower() not in {"true", "false", "yes", "no"}:
                raise ValueError("Unsupported boolean")
            parsed = value.lower() in {"true", "yes"}
        if valid(parsed, SCHEMA[key]):
            result[key] = parsed


def discover(text):
    """Import supported assignments, aliases and complete conditional matches."""
    root = _font_xml(text)
    result = {}
    for match in root.findall("match"):
        if any(child.tag == "test" for child in match):
            rule = read_font_rule(match)
            if rule is not None:
                result.setdefault("rules", []).append(rule)
    for alias in root.findall("alias"):
        entry = _font_alias_entry(alias)
        if entry is not None:
            _add_font_alias(*entry, result)
    _apply_font_assignments(_collect_font_assignments(root), result)
    return result"""Validate, render and discover reviewed Fontconfig rules and aliases."""

import re
import xml.etree.ElementTree as ET

SCHEMA = {
    "antialias": bool, "hinting": bool, "autohint": bool, "embeddedbitmap": bool,
    "lcdfilter": {"lcdnone", "lcddefault", "lcdlight", "lcdlegacy"},
    "aliases": "font-aliases", "rules": "font-rules",
    "hintstyle": {"hintnone", "hintslight", "hintmedium", "hintfull"},
    "rgba": {"none", "rgb", "bgr", "vrgb", "vbgr"},
    "sans-serif": "fonts", "serif": "fonts", "monospace": "fonts",
}

def valid(value, rule):
    """Validate selected font names, alias lists, rendering values and rules."""
    if rule is bool:
        result = isinstance(value, bool)
    elif isinstance(rule, set):
        result = isinstance(value, str) and value in rule
    elif rule == "font-name":
        result = (isinstance(value, str) and value == value.strip()
                  and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .,_+-]{0,80}", value))
                  and not re.search(r"(?i)\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}", value))
    elif rule == "fonts":
        result = isinstance(value, list) and bool(value) and all(valid(item, "font-name") for item in value)
    elif rule == "font-aliases":
        result = isinstance(value, dict) and all(
            valid(key, "font-name") and key not in {"sans-serif", "serif", "monospace"}
            and valid(fonts, "fonts") and key not in fonts for key, fonts in value.items())
    elif rule == "font-rules":
        result = isinstance(value, list) and bool(value) and all(valid_font_rule(item) for item in value)
    else:
        result = False
    return result

FONT_EDITS = {"antialias", "hinting", "autohint", "embeddedbitmap", "lcdfilter", "hintstyle", "rgba"}
FONT_NUMERIC_TESTS = {"size", "pixelsize", "dpi"}
FONT_TEXT_TESTS = {"family", "style", "lang"}
FONT_ORDER_COMPARISONS = {"eq", "not_eq", "less", "less_eq", "more", "more_eq"}


def valid_font_test(test):
    """Allow explicit scalar predicates, not arbitrary Fontconfig expressions."""
    if not isinstance(test, dict) or set(test) != {"name", "compare", "value"}:
        return False
    name, compare, value = test["name"], test["compare"], test["value"]
    if not isinstance(name, str) or not isinstance(compare, str):
        return False
    if name in FONT_NUMERIC_TESTS:
        return (compare in FONT_ORDER_COMPARISONS and isinstance(value, (int, float))
                and not isinstance(value, bool) and 0 < value <= 10000)
    if name not in FONT_TEXT_TESTS or compare not in {"eq", "not_eq", "contains", "not_contains"}:
        return False
    if name == "lang":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", value))
    return valid(value, "font-name")


def valid_font_rule(rule):
    """Validate a nonempty ordered match with allowlisted rendering assignments."""
    if not isinstance(rule, dict) or set(rule) != {"target", "tests", "edits"}:
        return False
    target, tests, edits = rule["target"], rule["tests"], rule["edits"]
    return (target in ("pattern", "font") and isinstance(tests, list) and bool(tests)
            and all(valid_font_test(test) for test in tests)
            and isinstance(edits, dict) and bool(edits) and set(edits) <= FONT_EDITS
            and all(valid(value, SCHEMA[key]) for key, value in edits.items()))


def render_font_edits(match, edits):
    """Append typed assignments in deterministic order."""
    for key, value in sorted(edits.items()):
        edit = ET.SubElement(match, "edit", {"name": key, "mode": "assign"})
        ET.SubElement(edit, "bool" if isinstance(value, bool) else "const").text = ("true" if value else "false") if isinstance(value, bool) else value


def render_font_rule(root, rule):
    """Keep rule and predicate order; append after the default assignments."""
    match = ET.SubElement(root, "match", {"target": rule["target"]})
    for test in rule["tests"]:
        node = ET.SubElement(match, "test", {"name": test["name"], "compare": test["compare"]})
        numeric = test["name"] in FONT_NUMERIC_TESTS
        value = float(test["value"]) if numeric else test["value"]
        ET.SubElement(node, "double" if numeric else "string").text = str(value)
    render_font_edits(match, rule["edits"])


def _font_test(child, edits):
    """Parse one supported Fontconfig condition or reject it."""
    if len(child) != 1 or child[0].attrib or len(child[0]) or child[0].text is None:
        return None
    name, raw = child.get("name"), child[0].text
    if child.tag != "test" or edits or set(child.attrib) != {"name", "compare"}:
        return None
    if name in FONT_NUMERIC_TESTS and child[0].tag == "double":
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", raw):
            return None
        value = float(raw)
    elif name in FONT_TEXT_TESTS and child[0].tag == "string":
        value = raw
    else:
        return None
    return {"name": name, "compare": child.get("compare"), "value": value}


def _font_edit(child, edits):
    """Parse one supported Fontconfig assignment without duplicate keys."""
    if (len(child) != 1 or child[0].attrib or len(child[0]) or child[0].text is None
            or child.tag != "edit" or set(child.attrib) != {"name", "mode"}
            or child.get("mode") != "assign"):
        return None
    name, raw = child.get("name"), child[0].text
    if name not in FONT_EDITS or name in edits:
        return None
    schema = SCHEMA[name]
    if child[0].tag != ("bool" if schema is bool else "const"):
        return None
    if schema is bool and raw not in {"true", "false"}:
        return None
    return raw == "true" if schema is bool else raw


def read_font_rule(match):
    """Import a complete supported rule, or skip it without changing its meaning."""
    if set(match.attrib) != {"target"} or match.get("target") not in {"pattern", "font"}:
        return None
    tests, edits = [], {}
    for child in match:
        test = _font_test(child, edits)
        if test is not None:
            tests.append(test)
            continue
        value = _font_edit(child, edits)
        if value is None:
            return None
        edits[child.get("name")] = value
    rule = {"target": match.get("target"), "tests": tests, "edits": edits}
    return rule if valid_font_rule(rule) else None


def render_fonts(options):
    """Generate a dedicated Fontconfig XML fragment using structured XML elements."""
    root = ET.Element("fontconfig")
    attributes = {key: value for key, value in options.items() if key in FONT_EDITS}
    if attributes:
        render_font_edits(ET.SubElement(root, "match", {"target": "font"}), attributes)
    aliases = {name: options[name] for name in ("sans-serif", "serif", "monospace") if name in options}
    aliases.update(sorted(options.get("aliases", {}).items()))
    for name, fonts in aliases.items():
        alias = ET.SubElement(root, "alias")
        ET.SubElement(alias, "family").text = name
        preferred = ET.SubElement(alias, "prefer")
        for font in fonts:
            ET.SubElement(preferred, "family").text = font
    for rule in options.get("rules", []):
        render_font_rule(root, rule)
    ET.indent(root, space="  ")
    return '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n<!-- Managed by pyinfra-toolkit -->\n' + ET.tostring(root, encoding="unicode") + "\n"


def discover(text):
    """Import supported assignments, aliases and complete conditional matches."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise ValueError("Invalid Fontconfig XML") from None
    result = {}
    raw = {}
    for match in root.findall("match"):
        if any(child.tag == "test" for child in match):
            rule = read_font_rule(match)
            if rule is not None:
                result.setdefault("rules", []).append(rule)
            continue
        if match.attrib != {"target": "font"} or any(child.tag != "edit" for child in match):
            continue
        for edit in match:
            key = edit.get("name")
            if key in FONT_EDITS and edit.get("mode") == "assign" and len(edit) == 1:
                raw[key] = edit[0].text or ""
    for alias in root.findall("alias"):
        if alias.attrib or [child.tag for child in alias] != ["family", "prefer"]:
            continue
        family_node, preferred = alias
        if (family_node.attrib or len(family_node) or preferred.attrib
                or any(child.tag != "family" or child.attrib or len(child) for child in preferred)):
            continue
        name = family_node.text
        fonts = [element.text for element in alias.findall("prefer/family")]
        if name in {"sans-serif", "serif", "monospace"} and valid(fonts, "fonts"):
            if name in result:
                raise ValueError("Duplicate selected Fontconfig alias")
            result[name] = fonts
        elif valid(name, "font-name") and valid({name: fonts}, "font-aliases"):
            aliases = result.setdefault("aliases", {})
            if name in aliases:
                raise ValueError("Duplicate selected Fontconfig alias")
            aliases[name] = fonts
    for key, value in raw.items():
        if SCHEMA[key] is bool:
            if value.lower() not in {"true", "false", "yes", "no"}:
                raise ValueError("Unsupported boolean")
            parsed = value.lower() in {"true", "yes"}
        else:
            parsed = value
        if valid(parsed, SCHEMA[key]):
            result[key] = parsed
    return result
