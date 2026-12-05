#!/usr/bin/env python3
"""Apply exact-match FinTS fixes and privacy-preserving response diagnostics."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

OLD = """                if ($this->action->getTanRequest() != null && !$this->fin_ts->checkDecoupledSubmission($this->action)) {
                    $this->action = ($this->create_action_lambda)();
                }"""
NEW = """                if ($this->action->getTanRequest() != null) {
                    $this->fin_ts->checkDecoupledSubmission($this->action);
                }"""
TARGET = "/app/TanHandler.php"

MACRO_OLD = r"""        window.onload = function() {
            setTimeout(function() {
                document.forms["next-form"].submit();
            }, 2000);
        }
"""

MACRO_NEW = r"""        window.addEventListener("DOMContentLoaded", function () {
            const form = document.forms["next-form"];
            if (!form) return;
            let submitted = false;
            let timer;
            form.addEventListener("submit", function (event) {
                if (submitted) {
                    event.preventDefault();
                    return;
                }
                submitted = true;
                clearTimeout(timer);
                form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach(
                    button => { button.disabled = true; }
                );
            });
            timer = setTimeout(function () {
                if (!submitted) form.requestSubmit();
            }, 2000);
        });
"""

GUARD_OLD = r"""    $fin_ts = FinTsFactory::create_from_session($session);

    $accounts = unserialize($session->get('accounts'));"""

GUARD_NEW = r"""    // A completed statement request must not execute again on a closed dialog.
    if ($session->get('pyinfra_statement_complete', false)) {
        echo $twig->render('error.twig', array(
            'error_header' => 'Statement already retrieved',
            'error_message' => 'This request was already completed. Use the original transaction review page or start a fresh import.'
        ));
        return Step::DONE;
    }

    $fin_ts = FinTsFactory::create_from_session($session);

    $accounts = unserialize($session->get('accounts'));"""

DONE_OLD = r"""            $session->set('import_messages', serialize(array()));

            $fin_ts->close();"""

DONE_NEW = r"""            $session->set('import_messages', serialize(array()));
            $session->set('pyinfra_statement_complete', true);

            $fin_ts->close();"""

MT_OLD = r"""            $this->rawMT940 .= $hikaz->getGebuchteUmsaetze()->getData();
            if ($this->includeUnbooked and $hikaz->getNichtGebuchteUmsaetze() !== null) {"""

MT_NEW = r"""            $this->rawMT940 .= $hikaz->getGebuchteUmsaetze()->getData();
            $pending = $hikaz->getNichtGebuchteUmsaetze();
            error_log('[pyinfra-fints] MT940 pending payload: ' .
                ($pending === null ? 'absent' : (strlen($pending->getData()) > 0 ? 'present' : 'empty')));
            if ($this->includeUnbooked and $hikaz->getNichtGebuchteUmsaetze() !== null) {"""

CAMT_OLD = r"""        // It seems that paginated responses, always contain a whole XML Document
        foreach ($responseHicaz[0]->getGebuchteUmsaetze() as $xml_string) {"""

CAMT_NEW = r"""        $pending = $responseHicaz[0]->nichtGebuchteUmsaetze;
        error_log('[pyinfra-fints] CAMT pending payload: ' .
            ($pending === null ? 'absent' : (strlen($pending->getData()) > 0 ? 'present' : 'empty')));
        // It seems that paginated responses, always contain a whole XML Document
        foreach ($responseHicaz[0]->getGebuchteUmsaetze() as $xml_string) {"""

PENDING_PROPERTY_OLD = r"""    private $rawMT940 = '';"""

PENDING_PROPERTY_NEW = r"""    private $rawMT940 = '';
    private $pyinfraPendingMT940 = '';
    private $pyinfraPendingSeen = false;"""

PENDING_END_OLD = r"""        if (!$this->hasMorePages()) {
            $this->parseMt940();
        }"""

PENDING_END_NEW = r"""        if (!$this->hasMorePages()) {
            $this->parseMt940();
            // The pending stream is separate from the booked statement.
            $this->pyinfraReportPending();
        }"""

PENDING_METHOD_OLD = r"""    private function parseMt940()
    {"""

PENDING_METHOD_NEW = r"""    private function pyinfraReportPending(): void
    {
        if (!$this->pyinfraPendingSeen) {
            error_log('[pyinfra-fints] Pending reference coverage: unavailable');
            return;
        }
        try {
            $raw = $this->pyinfraPendingMT940;
            if ($raw === '') {
                error_log('[pyinfra-fints] Pending reference coverage: empty');
                return;
            }
            if (str_contains(strtolower($this->bankName), 'sparda')) {
                $parser = new SpardaMT940();
            } elseif (str_contains(strtolower($this->bankName), 'postbank')) {
                $parser = new PostbankMT940();
            } else {
                $parser = new MT940();
            }
            if (!mb_detect_encoding($raw, 'UTF-8', true)) {
                $raw = mb_convert_encoding($raw, 'UTF-8', 'ISO-8859-1');
            }
            $parsed = $parser->parse($raw);
            $count = 0;
            $refs = [];
            $balance = false;
            foreach ($parsed as $statement) {
                $balance = $balance || isset($statement['end_balance']['amount']);
                foreach ($statement['transactions'] ?? [] as $transaction) {
                    ++$count;
                    $ref = trim($transaction['description']['description']['EREF'] ?? '');
                    if ($ref !== '' && !in_array(strtoupper($ref), ['NOTPROVIDED', 'NONREF'], true)) {
                        $refs[] = $ref;
                    }
                }
            }
            error_log(sprintf(
                '[pyinfra-fints] Pending reference coverage: transactions=%d references=%d unique=%d closing_balance=%s',
                $count, count($refs), count(array_unique($refs)), $balance ? 'present' : 'absent'
            ));
        } catch (\Throwable $error) {
            // Diagnostics must not interrupt the booked import or leak raw financial data.
            error_log('[pyinfra-fints] Pending reference coverage: parse failed');
        }
    }

    private function parseMt940()
    {"""

MT_EXTENDED = r"""            $this->rawMT940 .= $hikaz->getGebuchteUmsaetze()->getData();
            $pending = $hikaz->getNichtGebuchteUmsaetze();
            error_log('[pyinfra-fints] MT940 pending payload: ' .
                ($pending === null ? 'absent' : (strlen($pending->getData()) > 0 ? 'present' : 'empty')));
            if ($pending !== null) {
                $this->pyinfraPendingSeen = true;
                $this->pyinfraPendingMT940 .= $pending->getData();
            }
            if ($this->includeUnbooked and $hikaz->getNichtGebuchteUmsaetze() !== null) {"""

RECONCILIATION_CLASS_OLD = r"""class GetStatementOfAccount extends PaginateableAction"""

RECONCILIATION_CLASS_NEW = r"""final class PyinfraPendingReconciliation
{
    // Match reference AND direction/amount/counterparty, never a reference alone.
    public static function key(array $entry): ?string
    {
        $ref = trim($entry['reference'] ?? '');
        if ($ref === '' || in_array(strtoupper($ref), ['NONREF', 'NOTPROVIDED'], true)) {
            return null;
        }
        return hash('sha256', json_encode([
            $ref, $entry['direction'], $entry['amount'], $entry['counterparty']
        ], JSON_THROW_ON_ERROR));
    }

    public static function plan(array $pending, array $booked): array
    {
        $counts = ['pending' => count($pending), 'matched' => 0, 'unmatched' => 0, 'ambiguous' => 0];
        $pendingKeys = array_count_values(array_filter(array_map([self::class, 'key'], $pending)));
        $bookedKeys = array_count_values(array_filter(array_map([self::class, 'key'], $booked)));
        foreach ($pending as $entry) {
            $key = self::key($entry);
            if ($key === null || $pendingKeys[$key] !== 1 || ($bookedKeys[$key] ?? 0) > 1) {
                ++$counts['ambiguous'];
            } elseif (($bookedKeys[$key] ?? 0) === 1) {
                ++$counts['matched'];
            } else {
                ++$counts['unmatched'];
            }
        }
        return $counts;
    }

    public static function entries(array $statements): array
    {
        $entries = [];
        foreach ($statements as $statement) {
            foreach ($statement['transactions'] ?? [] as $transaction) {
                $description = $transaction['description'];
                $entries[] = [
                    'reference' => $description['description']['EREF'] ?? '',
                    'direction' => $transaction['credit_debit'],
                    'amount' => $transaction['amount'],
                    'counterparty' => [$description['bank_code'], $description['account_number'], $description['name']],
                ];
            }
        }
        return $entries;
    }
}

class GetStatementOfAccount extends PaginateableAction"""

PENDING_PREVIEW_METHOD = r"""    private function pyinfraReportPending(): void
    {
        if (!$this->pyinfraPendingSeen) {
            error_log('[pyinfra-fints] Pending reference coverage: unavailable');
            return;
        }
        try {
            $raw = $this->pyinfraPendingMT940;
            if ($raw === '') {
                error_log('[pyinfra-fints] Pending reference coverage: empty');
                return;
            }
            if (str_contains(strtolower($this->bankName), 'sparda')) {
                $parser = new SpardaMT940();
            } elseif (str_contains(strtolower($this->bankName), 'postbank')) {
                $parser = new PostbankMT940();
            } else {
                $parser = new MT940();
            }
            if (!mb_detect_encoding($raw, 'UTF-8', true)) {
                $raw = mb_convert_encoding($raw, 'UTF-8', 'ISO-8859-1');
            }
            $parsed = $parser->parse($raw);
            $plan = PyinfraPendingReconciliation::plan(
                PyinfraPendingReconciliation::entries($parsed),
                PyinfraPendingReconciliation::entries($this->parsedMT940)
            );
            error_log(sprintf(
                '[pyinfra-fints] Reconciliation preview: pending=%d booked_matches=%d unmatched=%d ambiguous=%d',
                $plan['pending'], $plan['matched'], $plan['unmatched'], $plan['ambiguous']
            ));
            $count = 0;
            $refs = [];
            $balance = false;
            foreach ($parsed as $statement) {
                $balance = $balance || isset($statement['end_balance']['amount']);
                foreach ($statement['transactions'] ?? [] as $transaction) {
                    ++$count;
                    $ref = trim($transaction['description']['description']['EREF'] ?? '');
                    if ($ref !== '' && !in_array(strtoupper($ref), ['NOTPROVIDED', 'NONREF'], true)) {
                        $refs[] = $ref;
                    }
                }
            }
            error_log(sprintf(
                '[pyinfra-fints] Pending reference coverage: transactions=%d references=%d unique=%d closing_balance=%s',
                $count, count($refs), count(array_unique($refs)), $balance ? 'present' : 'absent'
            ));
        } catch (\Throwable $error) {
            // Diagnostics must not interrupt the booked import or leak raw financial data.
            error_log('[pyinfra-fints] Pending reference coverage: parse failed');
        }
    }

    private function parseMt940()
    {"""

PATCHES = {
    TARGET: ((OLD, NEW),),
    "/app/public/html/macros.twig": ((MACRO_OLD, MACRO_NEW),),
    "/app/GetImportData.php": ((GUARD_OLD, GUARD_NEW), (DONE_OLD, DONE_NEW)),
    "/vendor/nemiah/php-fints/lib/Fhp/Action/GetStatementOfAccount.php": ((MT_OLD, MT_EXTENDED),
        (PENDING_PROPERTY_OLD, PENDING_PROPERTY_NEW), (PENDING_END_OLD, PENDING_END_NEW),
        (PENDING_METHOD_OLD, PENDING_PREVIEW_METHOD),
        (RECONCILIATION_CLASS_OLD, RECONCILIATION_CLASS_NEW)),
    "/vendor/nemiah/php-fints/lib/Fhp/Action/GetStatementOfAccountXML.php": ((CAMT_OLD, CAMT_NEW),),
}


def replacement(source):
    """Return patched text only for the exact, unique vulnerable block."""
    if source.count(OLD) == 1 and NEW not in source:
        return source.replace(OLD, NEW, 1)
    return source


def patch_source(source, patches):
    """Apply a file's patch group atomically or report incompatible source."""
    result = source
    # Upgrade the earlier diagnostic block as well as an unmodified image.
    if (MT_OLD, MT_EXTENDED) in patches and result.count(MT_NEW) == 1:
        result = result.replace(MT_NEW, MT_OLD, 1)
    if (PENDING_METHOD_OLD, PENDING_PREVIEW_METHOD) in patches and result.count(PENDING_METHOD_NEW) == 1:
        result = result.replace(PENDING_METHOD_NEW, PENDING_METHOD_OLD, 1)
    for old, new in patches:
        # Some replacements include the original anchor.
        if result.count(new) == 1 and result.replace(new, "", 1).count(old) == 0:
            continue
        if result.count(old) != 1 or new in result:
            return source, "unsupported"
        result = result.replace(old, new, 1)
    return result, "needed" if result != source else "already patched"


def main():
    """Inspect or patch the container without starting or unpausing it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changes = []
    unsupported = False
    with tempfile.TemporaryDirectory() as directory:
        for index, (target, patches) in enumerate(PATCHES.items()):
            path = Path(directory) / str(index)
            remote = f"{args.container}:{target}"
            subprocess.run(["docker", "cp", remote, str(path)], check=True,
                           stdout=subprocess.DEVNULL)
            source = path.read_text(encoding="utf-8")
            patched, status = patch_source(source, patches)
            if status == "unsupported":
                unsupported = True
                print(f"Unsupported FinTS source: {target}", file=sys.stderr)
            elif status == "needed":
                changes.append((path, remote, patched))
        if unsupported:
            print("unsupported")
            if args.apply:
                raise SystemExit(1)
            return
        if not changes:
            print("already patched")
            return
        if not args.apply:
            print("needed")
            return
        for path, remote, patched in changes:
            path.write_text(patched, encoding="utf-8")
            subprocess.run(["docker", "cp", str(path), remote], check=True,
                           stdout=subprocess.DEVNULL)
        print("patched")


if __name__ == "__main__":
    main()
