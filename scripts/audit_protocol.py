"""Fixed, privacy-safe protocol shared by the audit and its monitor."""

import re


STATUSES = ('current', 'drift', 'unknown', 'not-declared', 'not-managed')
REASONS = {
    'unresolved-declaration', 'unresolved-selector', 'account-mismatch-or-unresolved',
    'permission-denied', 'query-timeout', 'file-or-command-unavailable', 'query-failed',
    'read-failed', 'invalid-or-unsupported-data', 'incomplete-evidence', 'privileged-pass-failed', 'user-pass-failed',
    'conflicting-source-files', 'source-files-unavailable', 'unsupported-component', 'no-selected-evidence',
}


def validate_rows(rows, verbose=False, expected_fields=None):
    """Reject arbitrary child-process data before using or reporting it."""
    seen = set()
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty or invalid audit report")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid audit row")
        expected = {"setting", "status"}
        if verbose and row.get("status") == "unknown":
            expected.add("reason")
            if not isinstance(row.get("reason"), str) or row["reason"] not in REASONS:
                raise ValueError("Invalid audit reason")
        if set(row) != expected:
            raise ValueError("Invalid audit row")
        setting, status = row["setting"], row["status"]
        if (not isinstance(setting, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", setting)
                or setting in seen or not isinstance(status, str) or status not in STATUSES):
            raise ValueError("Invalid audit setting or status")
        seen.add(setting)
    if expected_fields is not None and seen != set(expected_fields):
        raise ValueError("Unexpected audit fields")
    return rows
