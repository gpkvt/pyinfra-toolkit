"""Regression tests for the FinTS container source patch mechanism."""
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest

HELPER = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "files/docker/firefly-iii/patch-fints-tan.py"))


@pytest.mark.parametrize("target", sorted(HELPER["PATCHES"]))
def test_patch_is_idempotent_and_rejects_unknown_source(target):
    patches = HELPER["PATCHES"][target]
    source = "\n".join(old for old, _new in patches)
    expected = "\n".join(new for _old, new in patches)
    patch_source = HELPER["patch_source"]
    assert patch_source(source, patches) == (expected, "needed")
    assert patch_source(expected, patches) == (expected, "already patched")
    assert patch_source(source + source, patches) == (source + source, "unsupported")
    assert patch_source("unknown", patches) == ("unknown", "unsupported")


def test_statement_guard_requires_both_known_anchors():
    patches = HELPER["PATCHES"]["/app/GetImportData.php"]
    source = HELPER["GUARD_OLD"]
    assert HELPER["patch_source"](source, patches) == (source, "unsupported")


def test_upgrade_existing_pending_diagnostic():
    patches = next(value for key, value in HELPER["PATCHES"].items()
                   if key.endswith("/GetStatementOfAccount.php"))
    source = "\n".join(old for old, _new in patches)
    previous = source.replace(HELPER["MT_OLD"], HELPER["MT_NEW"])
    expected = "\n".join(new for _old, new in patches)
    assert HELPER["patch_source"](previous, patches) == (expected, "needed")


def test_upgrade_reference_coverage_patch():
    patches = next(value for key, value in HELPER["PATCHES"].items()
                   if key.endswith("/GetStatementOfAccount.php"))
    source = "\n".join(old for old, _new in patches)
    previous = source.replace(HELPER["PENDING_METHOD_OLD"], HELPER["PENDING_METHOD_NEW"])
    expected = "\n".join(new for _old, new in patches)
    assert HELPER["patch_source"](previous, patches) == (expected, "needed")


def test_upgrade_reconciliation_preview_patch():
    patches = next(value for key, value in HELPER["PATCHES"].items()
                   if key.endswith("/GetStatementOfAccount.php"))
    source = "\n".join(old for old, _new in patches)
    previous = source.replace(HELPER["PENDING_METHOD_OLD"], HELPER["PENDING_PREVIEW_METHOD"])
    expected = "\n".join(new for _old, new in patches)
    assert HELPER["patch_source"](previous, patches) == (expected, "needed")


def test_repair_invalid_php_namespace_escapes():
    patches = HELPER["PATCHES"]["/app/TransactionsToFireflySender.php"]
    expected = "\n".join(new for _old, new in patches)
    broken = expected.replace(HELPER["SENDER_OUTCOME_DIAGNOSTIC"], HELPER["SENDER_NEW"]).replace(
        HELPER["SENDER_DUPLICATE_HELPER"], HELPER["SENDER_HELPER_NEW"]
    ).replace(r"\Error", r"\\Error").replace(r"\RuntimeException", r"\\RuntimeException")
    assert broken != expected
    assert HELPER["patch_source"](broken, patches) == (expected, "needed")
    assert HELPER["patch_source"](expected, patches) == (expected, "already patched")


def test_generated_sender_php_syntax(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for generated PHP syntax check")
    source = (
        "<?php\nclass Sender {\n"
        "public function send_transactions() { foreach ($this->transactions as $transaction) {\n"
        + HELPER["SENDER_OLD"] + "\n"
        + HELPER["POST_OLD"] + "\n" + HELPER["SUCCESS_OLD"] + "\n}\n}}\n"
        + HELPER["SENDER_HELPER_OLD"] + "\n}\n"
    )
    patched, status = HELPER["patch_source"](
        source, HELPER["PATCHES"]["/app/TransactionsToFireflySender.php"]
    )
    assert status == "needed"
    target = tmp_path / "sender.php"
    target.write_text(patched, encoding="utf-8")
    subprocess.run([php, "-l", str(target)], check=True, capture_output=True, text=True)


def test_migrate_pending_sender_and_report_outcomes():
    patches = HELPER["PATCHES"]["/app/TransactionsToFireflySender.php"]
    expected = "\n".join(new for _old, new in patches)
    previous = expected.replace(HELPER["SENDER_OUTCOME_DIAGNOSTIC"], HELPER["SENDER_NEW"]).replace(
        HELPER["SENDER_DUPLICATE_HELPER"], HELPER["SENDER_HELPER_NEW"]
    )
    previous = previous.replace(HELPER["POST_VERIFIED"], HELPER["POST_OLD"]).replace(
        HELPER["SUCCESS_NEW"], HELPER["SUCCESS_OLD"]
    )
    assert HELPER["patch_source"](previous, patches) == (expected, "needed")
    assert HELPER["patch_source"](expected, patches) == (expected, "already patched")


def test_balance_comparison_disabled_and_unavailable(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for balance comparison test")
    helper = HELPER["BALANCE_BATCH_FALLBACK"].replace("function RunImportWithJS()", "")
    source = (
        "<?php\n" + helper + "\n"
        "class FakeSession { function get($key, $default = null) { return $default; } }\n"
        "$session = new FakeSession();\n"
        "putenv('PYINFRA_FINTS_RECONCILE_BALANCE=0');\n"
        "if (PyinfraBalanceComparison() !== null) exit(1);\n"
        "putenv('PYINFRA_FINTS_RECONCILE_BALANCE=1');\n"
        "if (PyinfraBalanceComparison() !== ['status' => 'unavailable']) exit(2);\n"
    )
    target = tmp_path / "balance.php"
    target.write_text(source, encoding="utf-8")
    subprocess.run([php, "-l", str(target)], check=True, capture_output=True, text=True)
    subprocess.run([php, str(target)], check=True, capture_output=True, text=True)


def test_balance_adjustment_target_requires_explicit_credit(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for adjustment test")
    helper = HELPER["BALANCE_BATCH_FALLBACK"].replace("function RunImportWithJS()", "")
    source = (
        "<?php\n" + helper + "\n"
        "$base = ['currency' => 'EUR', 'available' => 1000.12, 'credit' => 200.00];\n"
        "if (PyinfraAdjustmentTarget($base) !== 80012) exit(1);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['credit' => null])) !== null) exit(2);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['available' => 0])) !== null) exit(3);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['currency' => 'USD'])) !== null) exit(4);\n"
        "$fallback = ['currency' => 'EUR', 'booked' => 1000, 'pending' => -100, 'available' => 900, 'credit' => null];\n"
        "if (PyinfraAdjustmentTarget($fallback) !== 90000) exit(6);\n"
        "if (PyinfraAdjustmentTarget(array_replace($fallback, ['available' => 901])) !== null) exit(7);\n"
        "if (PyinfraAdjustmentTarget(array_replace($fallback, ['available' => null])) !== 90000) exit(8);\n"
        "if (PyinfraAdjustmentTarget(array_replace($fallback, ['booked' => 100, 'pending' => -200, 'available' => 0])) !== -10000) exit(9);\n"
        "$result = PyinfraAdjustBalance($base, '1', ['warning']);\n"
        "if ($result['adjustment_status'] !== 'skipped: import warnings require review') exit(5);\n"
    )
    target = tmp_path / "adjustment.php"
    target.write_text(source, encoding="utf-8")
    subprocess.run([php, "-l", str(target)], check=True, capture_output=True, text=True)
    subprocess.run([php, str(target)], check=True, capture_output=True, text=True)


def test_duplicate_recognition_is_strict(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for duplicate classification test")
    helper = HELPER["SENDER_DUPLICATE_HELPER"]
    source = (
        "<?php\nclass Sender {\n" + helper + "\n"
        "public static function classify($errors) { return self::pyinfraDuplicateId($errors); }\n"
        "}\n"
        "if (Sender::classify(['Duplicate of transaction #123.']) !== '123') exit(1);\n"
        "if (Sender::classify(['Duplicate of transaction #0.']) !== null) exit(2);\n"
        "if (Sender::classify(['Duplicate of transaction #123.', 'Other error']) !== null) exit(3);\n"
        "if (Sender::classify(['Internal exception: Duplicate of transaction #123.']) !== null) exit(4);\n"
    )
    target = tmp_path / "duplicate.php"
    target.write_text(source, encoding="utf-8")
    subprocess.run([php, "-l", str(target)], check=True, capture_output=True, text=True)
    subprocess.run([php, str(target)], check=True, capture_output=True, text=True)
