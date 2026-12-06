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
    broken = expected.replace(HELPER["SENDER_CROSS_STATE"], HELPER["SENDER_NEW"]).replace(
        HELPER["SENDER_CROSS_STATE_HELPER"], HELPER["SENDER_HELPER_NEW"]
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
    previous = expected.replace(HELPER["SENDER_CROSS_STATE"], HELPER["SENDER_NEW"]).replace(
        HELPER["SENDER_CROSS_STATE_HELPER"], HELPER["SENDER_HELPER_NEW"]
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
    helper = HELPER["BALANCE_BATCH_NATIVE"].replace("function RunImportWithJS()", "")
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


def test_balance_adjustment_target_uses_only_booked_balance(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for adjustment test")
    helper = HELPER["BALANCE_BATCH_NATIVE"].replace("function RunImportWithJS()", "")
    source = (
        "<?php\n" + helper + "\n"
        "putenv('PYINFRA_FINTS_IMPORT_PENDING=1');\n"
        "$base = ['currency' => 'EUR', 'booked' => 1000.12, 'pending' => -200.00];\n"
        "if (PyinfraAdjustmentTarget($base) !== 100012) exit(1);\n"
        "if (PyinfraAdjustmentTarget($base + ['credit' => 5000, 'available' => 5800]) !== 100012) exit(2);\n"
        "if (PyinfraAdjustmentTarget($base + ['available' => 0]) !== 100012) exit(3);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['currency' => 'USD'])) !== null) exit(4);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['pending' => null])) !== 100012) exit(6);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['pending' => 0])) !== 100012) exit(7);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['booked' => -100, 'pending' => -200])) !== -10000) exit(8);\n"
        "if (PyinfraAdjustmentTarget(['currency' => 'EUR', 'booked' => 1000.12]) !== 100012) exit(10);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['pending' => 200])) !== 100012) exit(11);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['booked' => null])) !== null) exit(12);\n"
        "if (PyinfraAdjustmentTarget(array_replace($base, ['booked' => 0])) !== 0) exit(13);\n"
        "putenv('PYINFRA_FINTS_IMPORT_PENDING=0');\n"
        "if (PyinfraAdjustmentTarget($base) !== 100012) exit(9);\n"
        "$result = PyinfraAdjustBalance($base, '1', [['messages' => ['Firefly request failed.']]]);\n"
        "if ($result['adjustment_status'] !== 'skipped: import write status uncertain') exit(5);\n"
    )
    target = tmp_path / "adjustment.php"
    target.write_text(source, encoding="utf-8")
    subprocess.run([php, "-l", str(target)], check=True, capture_output=True, text=True)
    subprocess.run([php, str(target)], check=True, capture_output=True, text=True)


def test_duplicate_recognition_is_strict(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for duplicate classification test")
    helper = HELPER["SENDER_CROSS_STATE_HELPER"]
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


def test_cross_state_duplicate_classification(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for cross-state reconciliation test")
    helper = HELPER["SENDER_CROSS_STATE_HELPER"]
    source = (
        "<?php\nclass Sender {\n" + helper + "\n"
        "private $firefly_account_id = 1;\n"
        "public function classify($incoming, $entries, $pending) {\n"
        "return $this->pyinfraClassifyExisting($incoming, $entries, $pending); }\n"
        "}\n"
        "$sender = new Sender();\n"
        "$incoming = ['type'=>'withdrawal','date'=>'2026-12-05','amount'=>'12.34',"
        "'description'=>'Example','source_id'=>1,'destination_name'=>'Merchant','currency_code'=>'EUR'];\n"
        "$booked = $incoming + ['destination_id'=>2,'tags'=>[]];\n"
        "if ($sender->classify($incoming, [['5',$booked]], true) !== [null,['5',$booked]]) exit(1);\n"
        "if ($sender->classify($incoming, [['5',$booked]], false) !== [null,['5',$booked]]) exit(2);\n"
        "$pending = array_replace($booked, ['tags'=>['fints-pending'],"
        "'external_id'=>'pyinfra-fints-pending:1:legacy']);\n"
        "if ($sender->classify($incoming, [['6',$pending]], false) !== [['6',$pending],null]) exit(3);\n"
        "try { $sender->classify($incoming, [['5',$booked],['6',$pending]], false); exit(4); }"
        " catch (RuntimeException $e) { if ($e->getCode() !== 4101) exit(5); }\n"
        "$different = array_replace($booked, ['amount'=>'13.34']);\n"
        "if ($sender->classify($incoming, [['7',$different]], true) !== [null,null]) exit(6);\n"
        "$changed = array_replace($pending, ['date'=>'2026-12-04']);\n"
        "try { $sender->classify($incoming, [['6',$changed]], false); exit(7); }"
        " catch (RuntimeException $e) { if ($e->getCode() !== 4102) exit(8); }\n"
        "$other = array_replace($booked, ['source_id'=>9]);\n"
        "if ($sender->classify($incoming, [['8',$other]], true) !== [null,null]) exit(9);\n"
    )
    target = tmp_path / "cross_state.php"
    target.write_text(source, encoding="utf-8")
    subprocess.run([php, "-l", str(target)], check=True, capture_output=True, text=True)
    subprocess.run([php, str(target)], check=True, capture_output=True, text=True)


def test_balance_synchronization_lifecycle(tmp_path):
    php = shutil.which("php")
    if php is None:
        pytest.skip("PHP CLI required for balance synchronization test")
    helper = HELPER["BALANCE_BATCH_NATIVE"].replace("function RunImportWithJS()", "")
    source = tmp_path / "balance-sync.php"
    source.write_text("<?php\nnamespace App\\StepFunction;\n" + helper, encoding="utf-8")
    fixture = Path(__file__).with_name("fixtures") / "fints_balance_sync.php"
    subprocess.run([php, "-l", str(source)], check=True, capture_output=True, text=True)
    subprocess.run([php, "-d", f"sys_temp_dir={tmp_path}", str(fixture), str(source)],
                   check=True, capture_output=True, text=True)


@pytest.mark.parametrize("target,old,new", [
    ("/app/RunImportBatched.php", "BALANCE_BATCH_ADJUST", "BALANCE_BATCH_NATIVE"),
    ("/app/RunImportBatched.php", "BALANCE_BATCH_DIAGNOSTIC", "BALANCE_BATCH_NATIVE"),
    ("/app/RunImportBatched.php", "BALANCE_BATCH_FALLBACK", "BALANCE_BATCH_NATIVE"),
    ("/app/RunImportBatched.php", "BALANCE_BATCH_LEDGER", "BALANCE_BATCH_NATIVE"),
    ("/app/RunImportBatched.php", "BALANCE_BATCH_BOOKED", "BALANCE_BATCH_NATIVE"),
    ("/app/RunImportBatched.php", "BALANCE_BATCH_SYNC", "BALANCE_BATCH_NATIVE"),
    ("/app/RunImportBatched.php", "BALANCE_BATCH_NATIVE_PREVIOUS", "BALANCE_BATCH_NATIVE"),
    ("/app/public/html/done.twig", "BALANCE_TWIG_ADJUST", "BALANCE_TWIG_NATIVE"),
    ("/app/public/html/done.twig", "BALANCE_TWIG_LEDGER", "BALANCE_TWIG_NATIVE"),
    ("/app/public/html/done.twig", "BALANCE_TWIG_BOOKED", "BALANCE_TWIG_NATIVE"),
    ("/app/public/html/done.twig", "BALANCE_TWIG_SYNC", "BALANCE_TWIG_NATIVE"),
])
def test_migrate_previous_balance_sync(target, old, new):
    patches = HELPER["PATCHES"][target]
    expected = "\n".join(value for _anchor, value in patches)
    previous = expected.replace(HELPER[new], HELPER[old])
    assert previous != expected
    assert HELPER["patch_source"](previous, patches) == (expected, "needed")
    assert HELPER["patch_source"](expected, patches) == (expected, "already patched")
