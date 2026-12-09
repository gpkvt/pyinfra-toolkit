"""Verify CI reporting preserves status information without exposing fixture values."""

import runpy
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_ci_summary_excludes_failure_values_and_parameter_ids(tmp_path):
    """The sanitized report retains failures but never copies assertion text or logs."""
    source = tmp_path / "raw.xml"
    destination = tmp_path / "summary.xml"
    source.write_text(
        '<testsuites><testsuite><testcase classname="tests.test_example" name="test_ok"/>'
        '<testcase classname="tests.test_example" name="test_failure[SENSITIVE_42]">'
        '<failure message="SENSITIVE_42">SENSITIVE_42</failure>'
        '<system-out>SENSITIVE_42</system-out></testcase>'
        '<testcase classname="tests.test_example" name="test_skip"><skipped/></testcase>'
        '<testcase classname="tests.test_example" name="test_error"><error/></testcase>'
        '</testsuite></testsuites>', encoding="utf-8",
    )
    summarize = runpy.run_path(str(ROOT / ".github/ci/pytest_report.py"))["summarize"]
    summary = summarize(source, destination)
    assert "SENSITIVE_42" not in summary
    assert "SENSITIVE_42" not in destination.read_text(encoding="utf-8")
    suite = ET.parse(destination).getroot()
    assert suite.attrib == {"name": "pytest", "tests": "4", "failures": "1", "errors": "1", "skipped": "1"}
    assert suite.find("./testcase[@name='test_failure']/failure") is not None
    assert suite.find("./testcase[@name='test_error']/error") is not None
    assert "uv run --extra dev pytest -k test_failure" in summary
    assert "uv run --extra dev pytest -k test_error" in summary
