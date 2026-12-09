"""Produce a safe CI test summary without copying assertion values or captured output."""

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def identifier(value):
    """Keep source identifiers, stripping parameter IDs that may contain test values."""
    name = value.split("[", 1)[0]
    return name if re.fullmatch(r"[A-Za-z0-9_.-]+", name) else "unknown"


def summarize(source, destination):
    """Export test identities and statuses only; never export failure text or logs."""
    root = ET.parse(source).getroot()
    suite = ET.Element("testsuite", name="pytest")
    counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    failures = []
    for case in root.iter("testcase"):
        name = identifier(case.get("name", "unknown"))
        module = identifier(case.get("classname", "unknown"))
        clean = ET.SubElement(suite, "testcase", name=name, classname=module)
        counts["tests"] += 1
        for tag, count in (("error", "errors"), ("failure", "failures"), ("skipped", "skipped")):
            if case.find(tag) is not None:
                ET.SubElement(clean, tag, message=f"See CI log for {tag} details.")
                counts[count] += 1
                if tag != "skipped":
                    failures.append((module, name, tag))
                break
    suite.attrib.update({key: str(value) for key, value in counts.items()})
    ET.ElementTree(suite).write(destination, encoding="utf-8", xml_declaration=True)
    lines = ["", "### Test results", "",
             f"- Tests: {counts['tests']}",
             f"- Failures: {counts['failures']}",
             f"- Errors: {counts['errors']}",
             f"- Skipped: {counts['skipped']}"]
    if failures:
        lines.extend(["", "### Failed cases", "",
                      "| Test | Result | Reproduce |", "| --- | --- | --- |"])
        for module, name, tag in sorted(set(failures)):
            lines.append(f"| {module}.{name} | {tag} | uv run --extra dev pytest -k {name} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(summarize(Path(sys.argv[1]), Path(sys.argv[2])), end="")
