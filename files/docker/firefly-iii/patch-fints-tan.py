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

REVIEW_OLD = r"""                $transactions = \App\StatementOfAccountHelper::get_all_transactions($soa);"""

REVIEW_NEW = r"""                $transactions = \App\StatementOfAccountHelper::get_all_transactions($soa);
                if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
                    $pending = $finished_action->pyinfraPendingStatement();
                    if ($pending !== null) {
                        $transactions = array_merge($transactions,
                            \App\StatementOfAccountHelper::get_all_transactions($pending));
                    }
                }"""

PENDING_IMPORT_METHOD = r"""    private $pyinfraPendingStatement = null;

    public function pyinfraPendingStatement(): ?StatementOfAccount
    {
        $this->ensureDone();
        return $this->pyinfraPendingStatement;
    }

    private function pyinfraReportPending(): void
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
            if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
                foreach ($parsed as &$statement) {
                    foreach ($statement['transactions'] ?? [] as $index => $transaction) {
                        $statement['transactions'][$index]['booked'] = false;
                    }
                }
                unset($statement);
                $this->pyinfraPendingStatement = StatementOfAccount::fromMT940Array($parsed);
            }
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

TWIG_OLD = r"""            <strong>"""

TWIG_NEW = r"""            {% if not transaction.getBooked %}<span class="badge badge-warning">Pending</span>{% endif %}
            <strong>"""

SENDER_OLD = r"""            $response = $request->post();"""

SENDER_NEW = r"""            if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
                $body = $request->getBody();
                try {
                    $transaction->getBooked();
                } catch (\Error $error) {
                    $transaction->setBooked(true);
                }
                $handled = $this->pyinfraReconcile($transaction, $body);
                if ($handled) {
                    continue;
                }
                $request->setBody($body);
            }
            $response = $request->post();"""

SENDER_HELPER_OLD = r"""    private $transactions;"""

SENDER_HELPER_NEW = r"""    // Account-scoped API access. Never log response bodies or tokens.
    private function pyinfraApi(string $method, string $path, ?array $body = null): array
    {
        $curl = curl_init(rtrim($this->firefly_url, '/') . '/api/v1/' . $path);
        $headers = ['Authorization: Bearer ' . $this->firefly_access_token,
                    'Accept: application/json', 'Content-Type: application/json'];
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method, CURLOPT_HTTPHEADER => $headers,
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 30,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($body !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($body, JSON_THROW_ON_ERROR));
        }
        try {
            $result = curl_exec($curl);
            $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
            if ($result === false || $status < 200 || $status >= 300) {
                throw new \RuntimeException('FinTS pending reconciliation API request failed');
            }
            return json_decode($result, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
    }

    private function pyinfraPendingEntries(): array
    {
        $entries = [];
        $page = 1;
        do {
            $result = $this->pyinfraApi('GET', 'accounts/' . $this->firefly_account_id .
                '/transactions?limit=100&page=' . $page);
            if (!isset($result['data'], $result['meta']['pagination']['total_pages'])) {
                throw new \RuntimeException('FinTS pending reconciliation could not verify account transactions');
            }
            foreach ($result['data'] as $group) {
                $transactions = $group['attributes']['transactions'] ?? [];
                if (count($transactions) !== 1) {
                    continue;
                }
                $entry = $transactions[0];
                if (in_array('fints-pending', $entry['tags'] ?? [], true) &&
                    str_starts_with($entry['external_id'] ?? '', 'pyinfra-fints-pending:')) {
                    $entries[] = [$group['id'], $entry];
                }
            }
            ++$page;
        } while ($page <= $result['meta']['pagination']['total_pages']);
        return $entries;
    }

    private static function pyinfraFingerprint(array $entry): string
    {
        return hash('sha256', json_encode([
            $entry['type'], substr($entry['date'], 0, 10),
            number_format((float)$entry['amount'], 8, '.', ''),
            $entry['description'], $entry['source_id'] ?? $entry['source_name'] ?? '',
            $entry['destination_id'] ?? $entry['destination_name'] ?? '',
        ], JSON_THROW_ON_ERROR));
    }

    private function pyinfraReconcile(Transaction $transaction, array &$body): bool
    {
        $data = $body['transactions'][0];
        $pending = !$transaction->getBooked();
        $fingerprint = self::pyinfraFingerprint($data);
        $external = 'pyinfra-fints-pending:' . $this->firefly_account_id . ':' . $fingerprint;
        $reference = trim($transaction->getEndToEndID());
        if (in_array(strtoupper($reference), ['NONREF', 'NOTPROVIDED'], true)) {
            $reference = '';
        }
        $exact = [];
        $possible = [];
        foreach ($this->pyinfraPendingEntries() as [$id, $entry]) {
            if (($entry['external_id'] ?? '') === $external) {
                $exact[] = [$id, $entry];
            } elseif (($entry['type'] ?? '') === $data['type'] &&
                (($reference !== '' && ($entry['sepa_ct_id'] ?? '') === $reference) ||
                 ($reference === '' && ($entry['sepa_ct_id'] ?? '') === ''))) {
                $possible[] = [$id, $entry];
            }
        }
        if (count($exact) > 1 || ($exact === [] && $possible !== [])) {
            throw new \RuntimeException('Ambiguous FinTS pending transaction; review pending entries in Firefly before retrying');
        }
        if ($exact !== []) {
            if (!$pending) {
                [$id, $entry] = $exact[0];
                $data['transaction_journal_id'] = $entry['transaction_journal_id'];
                $data['tags'] = array_values(array_diff($entry['tags'], ['fints-pending']));
                $data['external_id'] = 'pyinfra-fints-booked:' . $this->firefly_account_id . ':' . $fingerprint;
                $this->pyinfraApi('PUT', 'transactions/' . $id, [
                    'apply_rules' => false, 'transactions' => [$data],
                ]);
            }
            return true;
        }
        if ($pending) {
            $body['transactions'][0]['external_id'] = $external;
            $body['transactions'][0]['tags'] = ['fints-pending'];
            $body['apply_rules'] = false;
        }
        return false;
    }

    private $transactions;"""

CAMT_REVIEW_OLD = r"""                    $transactions = array_merge($transactions, $camt_transactions);"""

CAMT_REVIEW_NEW = r"""                    foreach ($camt_transactions as $camt_transaction) {
                        $camt_transaction->setBooked(true);
                    }
                    $transactions = array_merge($transactions, $camt_transactions);"""

SENDER_OUTCOME = r"""            if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
                $body = $request->getBody();
                try {
                    $transaction->getBooked();
                } catch (\Error $error) {
                    $transaction->setBooked(true);
                }
                try {
                    $handled = $this->pyinfraReconcile($transaction, $body);
                } catch (\Throwable $error) {
                    // Do not leak bank details or API responses in logs.
                    error_log('[pyinfra-fints] Import outcome: reconciliation failed; review required');
                    $result[] = ['transaction' => $transaction,
                        'messages' => ['Pending reconciliation failed. Review existing Firefly entries before retrying.']];
                    continue;
                }
                if ($handled) {
                    error_log('[pyinfra-fints] Import outcome: existing entry retained or reconciled');
                    continue;
                }
                $request->setBody($body);
            }
            try {
                $response = $request->post();
            } catch (\Throwable $error) {
                error_log('[pyinfra-fints] Import outcome: Firefly request failed; write status unknown');
                $result[] = ['transaction' => $transaction,
                    'messages' => ['Firefly request failed. Check whether the transaction was stored before retrying.']];
                continue;
            }"""

SENDER_SCOPED_HELPER = r"""    // Account-scoped API access. Never log response bodies or tokens.
    private function pyinfraApi(string $method, string $path, ?array $body = null): array
    {
        $curl = curl_init(rtrim($this->firefly_url, '/') . '/api/v1/' . $path);
        $headers = ['Authorization: Bearer ' . $this->firefly_access_token,
                    'Accept: application/json', 'Content-Type: application/json'];
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method, CURLOPT_HTTPHEADER => $headers,
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 30,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($body !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($body, JSON_THROW_ON_ERROR));
        }
        try {
            $result = curl_exec($curl);
            $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
            if ($result === false || $status < 200 || $status >= 300) {
                throw new \RuntimeException('FinTS pending reconciliation API request failed');
            }
            return json_decode($result, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
    }

    private function pyinfraPendingEntries(): array
    {
        $entries = [];
        $page = 1;
        do {
            $result = $this->pyinfraApi('GET', 'accounts/' . $this->firefly_account_id .
                '/transactions?limit=100&page=' . $page);
            if (!isset($result['data'], $result['meta']['pagination']['total_pages'])) {
                throw new \RuntimeException('FinTS pending reconciliation could not verify account transactions');
            }
            foreach ($result['data'] as $group) {
                $transactions = $group['attributes']['transactions'] ?? [];
                if (count($transactions) !== 1) {
                    continue;
                }
                $entry = $transactions[0];
                if (in_array('fints-pending', $entry['tags'] ?? [], true) &&
                    str_starts_with($entry['external_id'] ?? '', 'pyinfra-fints-pending:' . $this->firefly_account_id . ':')) {
                    $entries[] = [$group['id'], $entry];
                }
            }
            ++$page;
        } while ($page <= $result['meta']['pagination']['total_pages']);
        return $entries;
    }

    private static function pyinfraFingerprint(array $entry): string
    {
        return hash('sha256', json_encode([
            $entry['type'], substr($entry['date'], 0, 10),
            number_format((float)$entry['amount'], 8, '.', ''),
            $entry['description'], $entry['source_id'] ?? $entry['source_name'] ?? '',
            $entry['destination_id'] ?? $entry['destination_name'] ?? '',
        ], JSON_THROW_ON_ERROR));
    }

    private function pyinfraSameCounterparty(array $incoming, array $existing): bool
    {
        foreach (['source', 'destination'] as $side) {
            if (isset($incoming[$side . '_id'])) {
                if ((string)$incoming[$side . '_id'] !== (string)($existing[$side . '_id'] ?? '')) {
                    return false;
                }
            } elseif (trim($incoming[$side . '_name'] ?? '') === '' ||
                trim($incoming[$side . '_name']) !== trim($existing[$side . '_name'] ?? '')) {
                return false;
            }
        }
        return true;
    }

    private function pyinfraReconcile(Transaction $transaction, array &$body): bool
    {
        $data = $body['transactions'][0];
        $pending = !$transaction->getBooked();
        $fingerprint = self::pyinfraFingerprint($data);
        $external = 'pyinfra-fints-pending:' . $this->firefly_account_id . ':' . $fingerprint;
        $reference = trim($transaction->getEndToEndID());
        if (in_array(strtoupper($reference), ['NONREF', 'NOTPROVIDED'], true)) {
            $reference = '';
        }
        $exact = [];
        $possible = [];
        foreach ($this->pyinfraPendingEntries() as [$id, $entry]) {
            if (($entry['external_id'] ?? '') === $external) {
                $exact[] = [$id, $entry];
            } elseif (($entry['type'] ?? '') === $data['type'] &&
                (($reference !== '' && ($entry['sepa_ct_id'] ?? '') === $reference) ||
                 ($reference === '' &&
                  in_array(strtoupper(trim($entry['sepa_ct_id'] ?? '')), ['', 'NONREF', 'NOTPROVIDED'], true) &&
                  $this->pyinfraSameCounterparty($data, $entry) &&
                  (number_format((float)$entry['amount'], 8, '.', '') === number_format((float)$data['amount'], 8, '.', '') ||
                   $entry['description'] === $data['description'])))) {
                $possible[] = [$id, $entry];
            }
        }
        if (count($exact) > 1 || ($exact === [] && $possible !== [])) {
            throw new \RuntimeException('Ambiguous FinTS pending transaction; review pending entries in Firefly before retrying');
        }
        if ($exact !== []) {
            if (!$pending) {
                [$id, $entry] = $exact[0];
                $data['transaction_journal_id'] = $entry['transaction_journal_id'];
                $data['tags'] = array_values(array_diff($entry['tags'], ['fints-pending']));
                $data['external_id'] = 'pyinfra-fints-booked:' . $this->firefly_account_id . ':' . $fingerprint;
                $this->pyinfraApi('PUT', 'transactions/' . $id, [
                    'apply_rules' => false, 'transactions' => [$data],
                ]);
            }
            return true;
        }
        if ($pending) {
            $body['transactions'][0]['external_id'] = $external;
            $body['transactions'][0]['tags'] = ['fints-pending'];
            $body['apply_rules'] = false;
        }
        return false;
    }

    private $transactions;"""

POST_OLD = r"""            if ($response instanceof ValidationErrorResponse) {"""

POST_NEW = r"""            if ($response instanceof ValidationErrorResponse) {
                error_log('[pyinfra-fints] Import outcome: rejected by Firefly');"""

SUCCESS_OLD = r"""            } else if ($response instanceof PostTransactionResponse) {
                //everything went fine :)"""

SUCCESS_NEW = r"""            } else if ($response instanceof PostTransactionResponse) {
                error_log('[pyinfra-fints] Import outcome: created');"""

CONFIRM_OLD = r"""    <p>{{ total_num_transactions }} transactions have been sent to Firefly III.</p>"""

CONFIRM_NEW = r"""    <p>{{ total_num_transactions }} transactions processed (including unchanged entries and entries requiring review).</p>"""

BALANCE_SELECT_OLD = r"""                $session->set('firefly_account', $request->request->get('firefly_account'));"""

BALANCE_SELECT_NEW = r"""                $session->set('firefly_account', $request->request->get('firefly_account'));
                $session->set('pyinfra_balance_account', intval($request->request->get('bank_account')));
                $session->remove('pyinfra_bank_balance');"""

BALANCE_READ_OLD = r"""            // Clear fallback flag on success"""

BALANCE_READ_NEW = r"""            // Read the balance while the authenticated dialog is still open.
            if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') === '1') {
                $snapshot = ['status' => 'unavailable'];
                try {
                    $index = $session->get('pyinfra_balance_account');
                    if (!is_int($index) || !isset($accounts[$index])) {
                        throw new \RuntimeException('Missing selected account');
                    }
                    $bankAccount = $accounts[$index];
                    $action = \Fhp\Action\GetBalance::create($bankAccount);
                    $fin_ts->execute($action);
                    if ($action->needsTan()) {
                        $snapshot['status'] = 'authorization required';
                    } elseif ($action->isDone()) {
                        $matches = array_values(array_filter($action->getBalances(), function ($balance) use ($bankAccount) {
                            $number = $balance->getAccountInfo()->getAccountNumber();
                            return $number !== '' && ($number === $bankAccount->getIban() ||
                                ($number === $bankAccount->getAccountNumber() &&
                                 $balance->getAccountInfo()->getBankIdentifier() === $bankAccount->getBlz()));
                        }));
                        if (count($matches) === 1) {
                            $balance = $matches[0];
                            $booked = $balance->getGebuchterSaldo();
                            $snapshot = [
                                'status' => 'available', 'currency' => $booked->getCurrency(),
                                'booked' => $booked->getAmount(),
                                'timestamp' => $booked->getTimestamp()->format('Y-m-d H:i:s'),
                            ];
                            $pending = $balance->getSaldoDerVorgemerktenUmsaetze();
                            $available = $balance->getVerfuegbarerBetrag();
                            $credit = $balance->getKreditlinie();
                            $snapshot['pending'] = $pending !== null && $pending->getCurrency() === $snapshot['currency']
                                ? $pending->getAmount() : null;
                            $snapshot['available'] = $available !== null && $available->waehrung === $snapshot['currency']
                                ? $available->wert : null;
                            $snapshot['credit'] = $credit !== null && $credit->waehrung === $snapshot['currency']
                                ? $credit->wert : null;
                        }
                    }
                } catch (\Throwable $error) {
                    $snapshot = ['status' => 'unavailable'];
                }
                $session->set('pyinfra_bank_balance', $snapshot);
                error_log('[pyinfra-fints] Balance inquiry: ' . $snapshot['status']);
            }

            // Clear fallback flag on success"""

BALANCE_BATCH_OLD = r"""function RunImportWithJS()"""

BALANCE_BATCH_NEW = r"""function PyinfraBalanceComparison()
{
    global $session;
    if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') !== '1') {
        return null;
    }
    $snapshot = $session->get('pyinfra_bank_balance', ['status' => 'unavailable']);
    if ($snapshot['status'] !== 'available') {
        return $snapshot;
    }
    $snapshot['firefly_status'] = 'unavailable';
    try {
        $id = (string)$session->get('firefly_account');
        if (!ctype_digit($id)) {
            return $snapshot;
        }
        $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/accounts/' . $id);
        try {
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => [
                    'Authorization: Bearer ' . $session->get('firefly_access_token'),
                    'Accept: application/json',
                ],
                CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
                CURLOPT_FOLLOWLOCATION => false,
            ]);
            $body = curl_exec($curl);
            if ($body === false || curl_getinfo($curl, CURLINFO_RESPONSE_CODE) !== 200) {
                return $snapshot;
            }
            $account = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
        $attributes = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attributes['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attributes['current_balance'] ?? null)) {
            $snapshot['firefly_status'] = 'account or currency mismatch';
            return $snapshot;
        }
        $snapshot['firefly'] = (float)$attributes['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['firefly_status'] = 'available';
    } catch (\Throwable $error) {
        $snapshot['firefly_status'] = 'unavailable';
    }
    return $snapshot;
}

function RunImportWithJS()"""

BALANCE_JS_OLD = r"""                'fints_persistence' => base64_encode($session->get('persistedFints'))"""

BALANCE_JS_NEW = r"""                'fints_persistence' => base64_encode($session->get('persistedFints')),
                'balance_comparison' => PyinfraBalanceComparison()"""

BALANCE_NOJS_OLD = r"""            'total_num_transactions' => count($transactions)
        )"""

BALANCE_NOJS_NEW = r"""            'total_num_transactions' => count($transactions),
            'balance_comparison' => PyinfraBalanceComparison()
        )"""

BALANCE_TWIG_OLD = r"""    {% if import_messages is not empty %}"""

BALANCE_TWIG_NEW = r"""    {% if balance_comparison is defined and balance_comparison is not null %}
        <h2>Account balance comparison</h2>
        {% if balance_comparison.status == 'available' %}
            <p>Bank snapshot: {{ balance_comparison.timestamp }} (bank local time).</p>
            <dl>
                <dt>Booked balance</dt><dd>{{ balance_comparison.booked | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                <dt>Pending balance</dt><dd>{{ balance_comparison.pending is not null ? balance_comparison.pending | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Available funds (may include credit limit)</dt><dd>{{ balance_comparison.available is not null ? balance_comparison.available | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Credit limit</dt><dd>{{ balance_comparison.credit is not null ? balance_comparison.credit | number_format(2, '.', ',') : 'Not reported' }}</dd>
                {% if balance_comparison.firefly_status == 'available' %}
                    <dt>Firefly current balance</dt><dd>{{ balance_comparison.firefly | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                    <dt>Firefly minus booked balance</dt><dd>{{ balance_comparison.booked_difference | number_format(2, '.', ',') }}</dd>
                    {% if balance_comparison.available_difference is not null %}
                        <dt>Firefly minus available funds (not a ledger correction)</dt><dd>{{ balance_comparison.available_difference | number_format(2, '.', ',') }}</dd>
                    {% endif %}
                {% else %}
                    <dt>Firefly balance</dt><dd>{{ balance_comparison.firefly_status }}</dd>
                {% endif %}
            </dl>
            <p>Balances are snapshots taken at different times. No adjustment has been applied.</p>
        {% else %}
            <p>Bank balance comparison unavailable: {{ balance_comparison.status }}. No adjustment has been applied.</p>
        {% endif %}
    {% endif %}

    {% if import_messages is not empty %}"""

BALANCE_READ_ADJUST = r"""            // Read the balance while the authenticated dialog is still open.
            if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') === '1') {
                $snapshot = ['status' => 'unavailable'];
                try {
                    $index = $session->get('pyinfra_balance_account');
                    if (!is_int($index) || !isset($accounts[$index])) {
                        throw new \RuntimeException('Missing selected account');
                    }
                    $bankAccount = $accounts[$index];
                    $action = \Fhp\Action\GetBalance::create($bankAccount);
                    $fin_ts->execute($action);
                    if ($action->needsTan()) {
                        $snapshot['status'] = 'authorization required';
                    } elseif ($action->isDone()) {
                        $matches = array_values(array_filter($action->getBalances(), function ($balance) use ($bankAccount) {
                            $number = $balance->getAccountInfo()->getAccountNumber();
                            return $number !== '' && ($number === $bankAccount->getIban() ||
                                ($number === $bankAccount->getAccountNumber() &&
                                 $balance->getAccountInfo()->getBankIdentifier() === $bankAccount->getBlz()));
                        }));
                        if (count($matches) === 1) {
                            $balance = $matches[0];
                            $booked = $balance->getGebuchterSaldo();
                            $snapshot = [
                                'status' => 'available', 'currency' => $booked->getCurrency(),
                                'retrieved_at' => time(),
                                'booked' => $booked->getAmount(),
                                'timestamp' => $booked->getTimestamp()->format('Y-m-d H:i:s'),
                            ];
                            $pending = $balance->getSaldoDerVorgemerktenUmsaetze();
                            $available = $balance->getVerfuegbarerBetrag();
                            $credit = $balance->getKreditlinie();
                            $snapshot['pending'] = $pending !== null && $pending->getCurrency() === $snapshot['currency']
                                ? $pending->getAmount() : null;
                            $snapshot['available'] = $available !== null && $available->waehrung === $snapshot['currency']
                                ? $available->wert : null;
                            $snapshot['credit'] = $credit !== null && $credit->waehrung === $snapshot['currency']
                                ? $credit->wert : null;
                        }
                    }
                } catch (\Throwable $error) {
                    $snapshot = ['status' => 'unavailable'];
                }
                $session->set('pyinfra_bank_balance', $snapshot);
                error_log('[pyinfra-fints] Balance inquiry: ' . $snapshot['status']);
            }

            // Clear fallback flag on success"""

BALANCE_BATCH_ADJUST = r"""function PyinfraAdjustmentApi(string $method, string $path, ?array $payload = null): array
{
    global $session;
    $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/' . $path);
    try {
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $session->get('firefly_access_token'),
                'Accept: application/json', 'Content-Type: application/json',
            ],
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($payload !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        $body = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        if ($body === false || $status < 200 || $status >= 300) {
            throw new \RuntimeException('Balance adjustment API request failed');
        }
        return $status === 204 ? [] : json_decode($body, true, 512, JSON_THROW_ON_ERROR);
    } finally {
        curl_close($curl);
    }
}

function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    // Available funds may include credit and may be floored at zero.
    // Do not infer a ledger balance from absent credit information or a zero available amount.
    if (($snapshot['currency'] ?? '') !== 'EUR' ||
        !is_numeric($snapshot['available'] ?? null) || !is_numeric($snapshot['credit'] ?? null) ||
        $snapshot['credit'] < 0 || $snapshot['available'] <= 0) {
        return null;
    }
    return (int)round(($snapshot['available'] - $snapshot['credit']) * 100);
}

function PyinfraAdjustBalance(array $snapshot, string $id, array $importMessages): array
{
    $snapshot['adjustment_status'] = 'not applied';
    if ($importMessages !== []) {
        $snapshot['adjustment_status'] = 'skipped: import warnings require review';
        return $snapshot;
    }
    $target = PyinfraAdjustmentTarget($snapshot);
    if ($target === null || time() - ($snapshot['retrieved_at'] ?? 0) > 900 ||
        ($snapshot['retrieved_at'] ?? 0) > time()) {
        $snapshot['adjustment_status'] = 'skipped: fresh unambiguous EUR available balance required';
        return $snapshot;
    }
    $snapshot['adjustment_target'] = $target / 100;
    $external = 'pyinfra-fints-balance-adjustment:' . $id;
    $tag = 'fints-balance-adjustment';
    $label = 'FinTS balance adjustment';
    // Serialize adjustment requests for this account inside the importer container.
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-adjust-' . hash('sha256', $id) . '.lock', 'c');
    if ($lock === false) {
        $snapshot['adjustment_status'] = 'skipped: cannot acquire lock';
        return $snapshot;
    }
    try {
        if (!flock($lock, LOCK_EX | LOCK_NB)) {
            $snapshot['adjustment_status'] = 'skipped: another adjustment is running';
            return $snapshot;
        }
        $account = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify current Firefly balance');
        }
        $current = (int)round((float)$attrs['current_balance'] * 100);
        $matches = [];
        for ($page = 1; ; ++$page) {
            $response = PyinfraAdjustmentApi('GET', 'accounts/' . $id . '/transactions?limit=100&page=' . $page);
            $total = $response['meta']['pagination']['total_pages'] ?? null;
            if (!is_numeric($total) || !is_array($response['data'] ?? null) || $page > 10000) {
                throw new \RuntimeException('Cannot verify existing adjustments');
            }
            foreach ($response['data'] as $group) {
                $splits = $group['attributes']['transactions'] ?? [];
                foreach ($splits as $entry) {
                    if (($entry['external_id'] ?? '') !== $external) {
                        continue;
                    }
                    if (count($splits) !== 1 || !in_array($tag, $entry['tags'] ?? [], true) ||
                        ($entry['description'] ?? '') !== $label ||
                        ($entry['currency_code'] ?? '') !== $snapshot['currency'] ||
                        !is_numeric($entry['amount'] ?? null) ||
                        !ctype_digit((string)($group['id'] ?? '')) ||
                        !ctype_digit((string)($entry['transaction_journal_id'] ?? ''))) {
                        throw new \RuntimeException('Existing adjustment is not an unmodified owned transaction');
                    }
                    $sign = ($entry['type'] === 'deposit' && (string)$entry['destination_id'] === $id &&
                        $entry['source_name'] === $label) ? 1 :
                        (($entry['type'] === 'withdrawal' && (string)$entry['source_id'] === $id &&
                        $entry['destination_name'] === $label) ? -1 : 0);
                    if ($sign === 0 || !empty($entry['has_attachments']) || !empty($entry['reconciled']) ||
                        !empty($entry['notes']) || count($entry['tags']) !== 1 ||
                        !empty($entry['budget_id']) || !empty($entry['category_id']) || !empty($entry['bill_id'])) {
                        throw new \RuntimeException('Existing adjustment was modified; review required');
                    }
                    $matches[] = [$group['id'], $entry, $sign * (int)round((float)$entry['amount'] * 100)];
                }
            }
            if ($page >= (int)$total) {
                break;
            }
        }
        if (count($matches) > 1) {
            throw new \RuntimeException('Multiple owned adjustments require review');
        }
        $existing = $matches[0] ?? null;
        $old = $existing[2] ?? 0;
        $desired = $target - ($current - $old);
        if ($desired === $old) {
            $snapshot['adjustment_status'] = 'unchanged';
        } else {
            // Firefly may not support changing transaction direction in place.
            // Remove only the precisely identified unmodified adjustment when neutralizing or reversing.
            if ($existing !== null && ($desired === 0 || ($desired > 0) !== ($old > 0))) {
                PyinfraAdjustmentApi('DELETE', 'transactions/' . $existing[0]);
                $existing = null;
            }
            if ($desired !== 0) {
                $entry = [
                    'type' => $desired > 0 ? 'deposit' : 'withdrawal',
                    'date' => date('Y-m-d'), 'amount' => number_format(abs($desired) / 100, 2, '.', ''),
                    'currency_code' => $snapshot['currency'], 'description' => $label,
                    'external_id' => $external, 'tags' => [$tag],
                ];
                if ($desired > 0) {
                    $entry['source_name'] = $label;
                    $entry['destination_id'] = $id;
                } else {
                    $entry['source_id'] = $id;
                    $entry['destination_name'] = $label;
                }
                $payload = ['apply_rules' => false, 'fire_webhooks' => false, 'transactions' => [$entry]];
                if ($existing === null) {
                    $payload['error_if_duplicate_hash'] = true;
                    PyinfraAdjustmentApi('POST', 'transactions', $payload);
                } else {
                    $payload['transactions'][0]['transaction_journal_id'] = $existing[1]['transaction_journal_id'];
                    PyinfraAdjustmentApi('PUT', 'transactions/' . $existing[0], $payload);
                }
            }
            $snapshot['adjustment_status'] = 'updated; verification pending';
        }
        $verified = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $verified['data']['attributes'] ?? [];
        if ((string)($verified['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify adjusted balance');
        }
        $snapshot['firefly'] = (float)$attrs['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['firefly'] - $snapshot['available'];
        $snapshot['adjustment_status'] = (int)round($snapshot['firefly'] * 100) === $target
            ? ($desired === $old ? 'unchanged; verified' : 'updated; verified')
            : 'verification mismatch; review required';
    } catch (\Throwable $error) {
        $snapshot['adjustment_status'] = 'failed or write status uncertain; review before retrying';
    } finally {
        fclose($lock);
    }
    error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
    return $snapshot;
}

function PyinfraBalanceComparison(array $importMessages = [])
{
    global $session;
    if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') !== '1') {
        return null;
    }
    $snapshot = $session->get('pyinfra_bank_balance', ['status' => 'unavailable']);
    if ($snapshot['status'] !== 'available') {
        return $snapshot;
    }
    $snapshot['firefly_status'] = 'unavailable';
    try {
        $id = (string)$session->get('firefly_account');
        if (!ctype_digit($id)) {
            return $snapshot;
        }
        $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/accounts/' . $id);
        try {
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => [
                    'Authorization: Bearer ' . $session->get('firefly_access_token'),
                    'Accept: application/json',
                ],
                CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
                CURLOPT_FOLLOWLOCATION => false,
            ]);
            $body = curl_exec($curl);
            if ($body === false || curl_getinfo($curl, CURLINFO_RESPONSE_CODE) !== 200) {
                return $snapshot;
            }
            $account = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
        $attributes = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attributes['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attributes['current_balance'] ?? null)) {
            $snapshot['firefly_status'] = 'account or currency mismatch';
            return $snapshot;
        }
        $snapshot['firefly'] = (float)$attributes['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['firefly_status'] = 'available';
        if (getenv('PYINFRA_FINTS_AUTO_ADJUST_BALANCE') === '1') {
            $snapshot = PyinfraAdjustBalance($snapshot, $id, $importMessages);
        }
    } catch (\Throwable $error) {
        $snapshot['firefly_status'] = 'unavailable';
    }
    return $snapshot;
}

function RunImportWithJS()"""

BALANCE_JS_ADJUST = r"""                'fints_persistence' => base64_encode($session->get('persistedFints')),
                'balance_comparison' => PyinfraBalanceComparison($import_messages)"""

BALANCE_NOJS_ADJUST = r"""            'total_num_transactions' => count($transactions),
            'balance_comparison' => PyinfraBalanceComparison($import_messages)
        )"""

BALANCE_TWIG_ADJUST = r"""    {% if balance_comparison is defined and balance_comparison is not null %}
        <h2>Account balance comparison</h2>
        {% if balance_comparison.status == 'available' %}
            <p>Bank snapshot: {{ balance_comparison.timestamp }} (bank local time).</p>
            <dl>
                <dt>Booked balance</dt><dd>{{ balance_comparison.booked | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                <dt>Pending balance</dt><dd>{{ balance_comparison.pending is not null ? balance_comparison.pending | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Available funds (may include credit limit)</dt><dd>{{ balance_comparison.available is not null ? balance_comparison.available | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Credit limit</dt><dd>{{ balance_comparison.credit is not null ? balance_comparison.credit | number_format(2, '.', ',') : 'Not reported' }}</dd>
                {% if balance_comparison.firefly_status == 'available' %}
                    <dt>Firefly current balance</dt><dd>{{ balance_comparison.firefly | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                    <dt>Firefly minus booked balance</dt><dd>{{ balance_comparison.booked_difference | number_format(2, '.', ',') }}</dd>
                    {% if balance_comparison.available_difference is not null %}
                        <dt>Firefly minus available funds (not a ledger correction)</dt><dd>{{ balance_comparison.available_difference | number_format(2, '.', ',') }}</dd>
                    {% endif %}
                {% else %}
                    <dt>Firefly balance</dt><dd>{{ balance_comparison.firefly_status }}</dd>
                {% endif %}
            </dl>
            <p>Balances are snapshots taken at different times.</p>
            {% if balance_comparison.adjustment_status is defined %}
                <p>Balance adjustment: {{ balance_comparison.adjustment_status }}</p>
                {% if balance_comparison.adjustment_target is defined %}
                    <p>Target excluding credit: {{ balance_comparison.adjustment_target | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</p>
                {% endif %}
            {% else %}
                <p>No adjustment has been applied.</p>
            {% endif %}
        {% else %}
            <p>Bank balance comparison unavailable: {{ balance_comparison.status }}. No adjustment has been applied.</p>
        {% endif %}
    {% endif %}

    {% if import_messages is not empty %}"""

SENDER_OUTCOME_DIAGNOSTIC = r"""            if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
                $body = $request->getBody();
                try {
                    $transaction->getBooked();
                } catch (\Error $error) {
                    $transaction->setBooked(true);
                }
                try {
                    $handled = $this->pyinfraReconcile($transaction, $body);
                } catch (\Throwable $error) {
                    // Do not leak bank details or API responses in logs.
                    $reason = match ($error->getCode()) {
                        4101 => 'multiple exact pending matches',
                        4102 => 'possible changed pending match',
                        default => 'pending lookup or update failed',
                    };
                    error_log('[pyinfra-fints] Import outcome: reconciliation failed: ' . $reason);
                    $result[] = ['transaction' => $transaction,
                        'messages' => ['Pending reconciliation failed: ' . $reason . '. Review existing Firefly entries before retrying.']];
                    continue;
                }
                if ($handled) {
                    error_log('[pyinfra-fints] Import outcome: existing entry retained or reconciled');
                    continue;
                }
                $request->setBody($body);
            }
            try {
                $response = $request->post();
            } catch (\Throwable $error) {
                error_log('[pyinfra-fints] Import outcome: Firefly request failed; write status unknown');
                $result[] = ['transaction' => $transaction,
                    'messages' => ['Firefly request failed. Check whether the transaction was stored before retrying.']];
                continue;
            }"""

SENDER_DUPLICATE_HELPER = r"""    // Account-scoped API access. Never log response bodies or tokens.
    private function pyinfraApi(string $method, string $path, ?array $body = null): array
    {
        $curl = curl_init(rtrim($this->firefly_url, '/') . '/api/v1/' . $path);
        $headers = ['Authorization: Bearer ' . $this->firefly_access_token,
                    'Accept: application/json', 'Content-Type: application/json'];
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method, CURLOPT_HTTPHEADER => $headers,
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 30,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($body !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($body, JSON_THROW_ON_ERROR));
        }
        try {
            $result = curl_exec($curl);
            $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
            if ($result === false || $status < 200 || $status >= 300) {
                throw new \RuntimeException('FinTS pending reconciliation API request failed');
            }
            return json_decode($result, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
    }

    private function pyinfraPendingEntries(): array
    {
        $entries = [];
        $page = 1;
        do {
            $result = $this->pyinfraApi('GET', 'accounts/' . $this->firefly_account_id .
                '/transactions?limit=100&page=' . $page);
            if (!isset($result['data'], $result['meta']['pagination']['total_pages'])) {
                throw new \RuntimeException('FinTS pending reconciliation could not verify account transactions');
            }
            foreach ($result['data'] as $group) {
                $transactions = $group['attributes']['transactions'] ?? [];
                if (count($transactions) !== 1) {
                    continue;
                }
                $entry = $transactions[0];
                if (in_array('fints-pending', $entry['tags'] ?? [], true) &&
                    str_starts_with($entry['external_id'] ?? '', 'pyinfra-fints-pending:' . $this->firefly_account_id . ':')) {
                    $entries[] = [$group['id'], $entry];
                }
            }
            ++$page;
        } while ($page <= $result['meta']['pagination']['total_pages']);
        return $entries;
    }

    private static function pyinfraFingerprint(array $entry): string
    {
        return hash('sha256', json_encode([
            $entry['type'], substr($entry['date'], 0, 10),
            number_format((float)$entry['amount'], 8, '.', ''),
            $entry['description'], $entry['source_id'] ?? $entry['source_name'] ?? '',
            $entry['destination_id'] ?? $entry['destination_name'] ?? '',
        ], JSON_THROW_ON_ERROR));
    }

    private function pyinfraSameCounterparty(array $incoming, array $existing): bool
    {
        foreach (['source', 'destination'] as $side) {
            if (isset($incoming[$side . '_id'])) {
                if ((string)$incoming[$side . '_id'] !== (string)($existing[$side . '_id'] ?? '')) {
                    return false;
                }
            } elseif (trim($incoming[$side . '_name'] ?? '') === '' ||
                trim($incoming[$side . '_name']) !== trim($existing[$side . '_name'] ?? '')) {
                return false;
            }
        }
        return true;
    }

    private static function pyinfraDuplicateId(array $errors): ?string
    {
        if (count($errors) !== 1 || !is_string($errors[0] ?? null) ||
            !preg_match('/^Duplicate of transaction #([1-9][0-9]*)\.$/D', $errors[0], $match)) {
            return null;
        }
        return $match[1];
    }

    private function pyinfraVerifiedDuplicate(array $errors, array $body): bool
    {
        $id = self::pyinfraDuplicateId($errors);
        if ($id === null || count($body['transactions'] ?? []) !== 1) {
            return false;
        }
        try {
            $response = $this->pyinfraApi('GET', 'transactions/' . $id);
            $entries = $response['data']['attributes']['transactions'] ?? [];
            if ((string)($response['data']['id'] ?? '') !== $id || count($entries) !== 1) {
                return false;
            }
            $entry = $entries[0];
            $incoming = $body['transactions'][0];
            $account = (string)$this->firefly_account_id;
            if (!in_array($account, [(string)($entry['source_id'] ?? ''), (string)($entry['destination_id'] ?? '')], true) ||
                ($entry['type'] ?? '') !== $incoming['type'] ||
                substr($entry['date'] ?? '', 0, 10) !== substr($incoming['date'], 0, 10) ||
                !is_numeric($entry['amount'] ?? null) ||
                number_format((float)$entry['amount'], 8, '.', '') !== number_format((float)$incoming['amount'], 8, '.', '') ||
                (isset($incoming['currency_code']) && ($entry['currency_code'] ?? '') !== $incoming['currency_code']) ||
                !empty($entry['deleted_at']) ||
                in_array('fints-pending', $entry['tags'] ?? [], true)) {
                return false;
            }
            // Firefly explicitly matched the original import hash; rules may have changed the description.
            return true;
        } catch (\Throwable $error) {
            return false;
        }
    }

    private function pyinfraReconcile(Transaction $transaction, array &$body): bool
    {
        $data = $body['transactions'][0];
        $pending = !$transaction->getBooked();
        $fingerprint = self::pyinfraFingerprint($data);
        $external = 'pyinfra-fints-pending:' . $this->firefly_account_id . ':' . $fingerprint;
        $reference = trim($transaction->getEndToEndID());
        if (in_array(strtoupper($reference), ['NONREF', 'NOTPROVIDED'], true)) {
            $reference = '';
        }
        $exact = [];
        $possible = [];
        foreach ($this->pyinfraPendingEntries() as [$id, $entry]) {
            if (($entry['external_id'] ?? '') === $external) {
                $exact[] = [$id, $entry];
            } elseif (($entry['type'] ?? '') === $data['type'] &&
                (($reference !== '' && ($entry['sepa_ct_id'] ?? '') === $reference) ||
                 ($reference === '' &&
                  in_array(strtoupper(trim($entry['sepa_ct_id'] ?? '')), ['', 'NONREF', 'NOTPROVIDED'], true) &&
                  $this->pyinfraSameCounterparty($data, $entry) &&
                  number_format((float)$entry['amount'], 8, '.', '') === number_format((float)$data['amount'], 8, '.', '') &&
                  $entry['description'] === $data['description'] &&
                  abs(strtotime(substr($entry['date'], 0, 10)) - strtotime(substr($data['date'], 0, 10))) <= 7 * 86400))) {
                $possible[] = [$id, $entry];
            }
        }
        if (count($exact) > 1) {
            throw new \RuntimeException('multiple exact pending matches', 4101);
        }
        if ($exact === [] && $possible !== []) {
            throw new \RuntimeException('possible changed pending match', 4102);
        }
        if ($exact !== []) {
            if (!$pending) {
                [$id, $entry] = $exact[0];
                $data['transaction_journal_id'] = $entry['transaction_journal_id'];
                $data['tags'] = array_values(array_diff($entry['tags'], ['fints-pending']));
                $data['external_id'] = 'pyinfra-fints-booked:' . $this->firefly_account_id . ':' . $fingerprint;
                $this->pyinfraApi('PUT', 'transactions/' . $id, [
                    'apply_rules' => false, 'transactions' => [$data],
                ]);
            }
            return true;
        }
        if ($pending) {
            $body['transactions'][0]['external_id'] = $external;
            $body['transactions'][0]['tags'] = ['fints-pending'];
            $body['apply_rules'] = false;
        }
        return false;
    }

    private $transactions;"""

POST_VERIFIED = r"""            if ($response instanceof ValidationErrorResponse) {
                if ($this->pyinfraVerifiedDuplicate($response->errors->all(), $request->getBody())) {
                    error_log('[pyinfra-fints] Import outcome: verified duplicate; unchanged');
                    continue;
                }
                error_log('[pyinfra-fints] Import outcome: rejected by Firefly; not a verified duplicate');"""

BALANCE_BATCH_DIAGNOSTIC = r"""function PyinfraAdjustmentApi(string $method, string $path, ?array $payload = null): array
{
    global $session;
    $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/' . $path);
    try {
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $session->get('firefly_access_token'),
                'Accept: application/json', 'Content-Type: application/json',
            ],
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($payload !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        $body = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        if ($body === false || $status < 200 || $status >= 300) {
            throw new \RuntimeException('Balance adjustment API request failed');
        }
        return $status === 204 ? [] : json_decode($body, true, 512, JSON_THROW_ON_ERROR);
    } finally {
        curl_close($curl);
    }
}

function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    // Available funds may include credit and may be floored at zero.
    // Do not infer a ledger balance from absent credit information or a zero available amount.
    if (($snapshot['currency'] ?? '') !== 'EUR' ||
        !is_numeric($snapshot['available'] ?? null) || !is_numeric($snapshot['credit'] ?? null) ||
        $snapshot['credit'] < 0 || $snapshot['available'] <= 0) {
        return null;
    }
    return (int)round(($snapshot['available'] - $snapshot['credit']) * 100);
}

function PyinfraAdjustBalance(array $snapshot, string $id, array $importMessages): array
{
    $snapshot['adjustment_status'] = 'not applied';
    if ($importMessages !== []) {
        $snapshot['adjustment_status'] = 'skipped: import warnings require review';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $target = PyinfraAdjustmentTarget($snapshot);
    if ($target === null || time() - ($snapshot['retrieved_at'] ?? 0) > 900 ||
        ($snapshot['retrieved_at'] ?? 0) > time()) {
        $snapshot['adjustment_status'] = 'skipped: fresh unambiguous EUR available balance required';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $snapshot['adjustment_target'] = $target / 100;
    $external = 'pyinfra-fints-balance-adjustment:' . $id;
    $tag = 'fints-balance-adjustment';
    $label = 'FinTS balance adjustment';
    // Serialize adjustment requests for this account inside the importer container.
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-adjust-' . hash('sha256', $id) . '.lock', 'c');
    if ($lock === false) {
        $snapshot['adjustment_status'] = 'skipped: cannot acquire lock';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    try {
        if (!flock($lock, LOCK_EX | LOCK_NB)) {
            $snapshot['adjustment_status'] = 'skipped: another adjustment is running';
            error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
            return $snapshot;
        }
        $account = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify current Firefly balance');
        }
        $current = (int)round((float)$attrs['current_balance'] * 100);
        $matches = [];
        for ($page = 1; ; ++$page) {
            $response = PyinfraAdjustmentApi('GET', 'accounts/' . $id . '/transactions?limit=100&page=' . $page);
            $total = $response['meta']['pagination']['total_pages'] ?? null;
            if (!is_numeric($total) || !is_array($response['data'] ?? null) || $page > 10000) {
                throw new \RuntimeException('Cannot verify existing adjustments');
            }
            foreach ($response['data'] as $group) {
                $splits = $group['attributes']['transactions'] ?? [];
                foreach ($splits as $entry) {
                    if (($entry['external_id'] ?? '') !== $external) {
                        continue;
                    }
                    if (count($splits) !== 1 || !in_array($tag, $entry['tags'] ?? [], true) ||
                        ($entry['description'] ?? '') !== $label ||
                        ($entry['currency_code'] ?? '') !== $snapshot['currency'] ||
                        !is_numeric($entry['amount'] ?? null) ||
                        !ctype_digit((string)($group['id'] ?? '')) ||
                        !ctype_digit((string)($entry['transaction_journal_id'] ?? ''))) {
                        throw new \RuntimeException('Existing adjustment is not an unmodified owned transaction');
                    }
                    $sign = ($entry['type'] === 'deposit' && (string)$entry['destination_id'] === $id &&
                        $entry['source_name'] === $label) ? 1 :
                        (($entry['type'] === 'withdrawal' && (string)$entry['source_id'] === $id &&
                        $entry['destination_name'] === $label) ? -1 : 0);
                    if ($sign === 0 || !empty($entry['has_attachments']) || !empty($entry['reconciled']) ||
                        !empty($entry['notes']) || count($entry['tags']) !== 1 ||
                        !empty($entry['budget_id']) || !empty($entry['category_id']) || !empty($entry['bill_id'])) {
                        throw new \RuntimeException('Existing adjustment was modified; review required');
                    }
                    $matches[] = [$group['id'], $entry, $sign * (int)round((float)$entry['amount'] * 100)];
                }
            }
            if ($page >= (int)$total) {
                break;
            }
        }
        if (count($matches) > 1) {
            throw new \RuntimeException('Multiple owned adjustments require review');
        }
        $existing = $matches[0] ?? null;
        $old = $existing[2] ?? 0;
        $desired = $target - ($current - $old);
        if ($desired === $old) {
            $snapshot['adjustment_status'] = 'unchanged';
        } else {
            // Firefly may not support changing transaction direction in place.
            // Remove only the precisely identified unmodified adjustment when neutralizing or reversing.
            if ($existing !== null && ($desired === 0 || ($desired > 0) !== ($old > 0))) {
                PyinfraAdjustmentApi('DELETE', 'transactions/' . $existing[0]);
                $existing = null;
            }
            if ($desired !== 0) {
                $entry = [
                    'type' => $desired > 0 ? 'deposit' : 'withdrawal',
                    'date' => date('Y-m-d'), 'amount' => number_format(abs($desired) / 100, 2, '.', ''),
                    'currency_code' => $snapshot['currency'], 'description' => $label,
                    'external_id' => $external, 'tags' => [$tag],
                ];
                if ($desired > 0) {
                    $entry['source_name'] = $label;
                    $entry['destination_id'] = $id;
                } else {
                    $entry['source_id'] = $id;
                    $entry['destination_name'] = $label;
                }
                $payload = ['apply_rules' => false, 'fire_webhooks' => false, 'transactions' => [$entry]];
                if ($existing === null) {
                    $payload['error_if_duplicate_hash'] = true;
                    PyinfraAdjustmentApi('POST', 'transactions', $payload);
                } else {
                    $payload['transactions'][0]['transaction_journal_id'] = $existing[1]['transaction_journal_id'];
                    PyinfraAdjustmentApi('PUT', 'transactions/' . $existing[0], $payload);
                }
            }
            $snapshot['adjustment_status'] = 'updated; verification pending';
        }
        $verified = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $verified['data']['attributes'] ?? [];
        if ((string)($verified['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify adjusted balance');
        }
        $snapshot['firefly'] = (float)$attrs['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['firefly'] - $snapshot['available'];
        $snapshot['adjustment_status'] = (int)round($snapshot['firefly'] * 100) === $target
            ? ($desired === $old ? 'unchanged; verified' : 'updated; verified')
            : 'verification mismatch; review required';
    } catch (\Throwable $error) {
        $snapshot['adjustment_status'] = 'failed or write status uncertain; review before retrying';
    } finally {
        fclose($lock);
    }
    error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
    return $snapshot;
}

function PyinfraBalanceComparison(array $importMessages = [])
{
    global $session;
    if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') !== '1') {
        return null;
    }
    $snapshot = $session->get('pyinfra_bank_balance', ['status' => 'unavailable']);
    if ($snapshot['status'] !== 'available') {
        return $snapshot;
    }
    $snapshot['firefly_status'] = 'unavailable';
    try {
        $id = (string)$session->get('firefly_account');
        if (!ctype_digit($id)) {
            return $snapshot;
        }
        $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/accounts/' . $id);
        try {
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => [
                    'Authorization: Bearer ' . $session->get('firefly_access_token'),
                    'Accept: application/json',
                ],
                CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
                CURLOPT_FOLLOWLOCATION => false,
            ]);
            $body = curl_exec($curl);
            if ($body === false || curl_getinfo($curl, CURLINFO_RESPONSE_CODE) !== 200) {
                return $snapshot;
            }
            $account = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
        $attributes = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attributes['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attributes['current_balance'] ?? null)) {
            $snapshot['firefly_status'] = 'account or currency mismatch';
            return $snapshot;
        }
        $snapshot['firefly'] = (float)$attributes['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['firefly_status'] = 'available';
        if (getenv('PYINFRA_FINTS_AUTO_ADJUST_BALANCE') === '1') {
            $snapshot = PyinfraAdjustBalance($snapshot, $id, $importMessages);
        }
    } catch (\Throwable $error) {
        $snapshot['firefly_status'] = 'unavailable';
    }
    return $snapshot;
}

function RunImportWithJS()"""

BALANCE_BATCH_FALLBACK = r"""function PyinfraAdjustmentApi(string $method, string $path, ?array $payload = null): array
{
    global $session;
    $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/' . $path);
    try {
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $session->get('firefly_access_token'),
                'Accept: application/json', 'Content-Type: application/json',
            ],
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($payload !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        $body = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        if ($body === false || $status < 200 || $status >= 300) {
            throw new \RuntimeException('Balance adjustment API request failed');
        }
        return $status === 204 ? [] : json_decode($body, true, 512, JSON_THROW_ON_ERROR);
    } finally {
        curl_close($curl);
    }
}

function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    if (($snapshot['currency'] ?? '') !== 'EUR') {
        return null;
    }
    $available = $snapshot['available'] ?? null;
    $credit = $snapshot['credit'] ?? null;
    $booked = $snapshot['booked'] ?? null;
    $pending = $snapshot['pending'] ?? null;
    // Available funds can include credit and can be floored at zero.
    // Where both values are present, subtract the explicitly reported credit.
    if (is_numeric($available) && $available > 0 && is_numeric($credit) && $credit >= 0) {
        return (int)round(($available - $credit) * 100);
    }
    // A signed bank-reported pending balance plus booked balance excludes credit.
    // Do not assume missing pending or credit information means zero.
    if (is_numeric($booked) && is_numeric($pending) && ($credit === null ||
        (is_numeric($credit) && $credit >= 0))) {
        $ledger = (int)round(($booked + $pending) * 100);
        if ($available === null || (is_numeric($available) && $available >= 0 &&
            ($credit === null
                ? (int)round($available * 100) === max(0, $ledger)
                : (int)round($available * 100) === max(0, $ledger + (int)round($credit * 100))))) {
            return $ledger;
        }
    }
    return null;
}

function PyinfraAdjustmentTargetReason(array $snapshot): string
{
    if (($snapshot['currency'] ?? '') !== 'EUR') {
        return 'unsupported currency';
    }
    if (!is_numeric($snapshot['available'] ?? null)) {
        return 'available funds not reported and booked/pending balance insufficient';
    }
    if (!is_numeric($snapshot['credit'] ?? null)) {
        return 'credit limit not reported and booked/pending balance cannot confirm target';
    }
    return 'available funds or credit limit inconsistent with usable bank balance';
}

function PyinfraAdjustBalance(array $snapshot, string $id, array $importMessages): array
{
    $snapshot['adjustment_status'] = 'not applied';
    if ($importMessages !== []) {
        $snapshot['adjustment_status'] = 'skipped: import warnings require review';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $target = PyinfraAdjustmentTarget($snapshot);
    if ($target === null || time() - ($snapshot['retrieved_at'] ?? 0) > 900 ||
        ($snapshot['retrieved_at'] ?? 0) > time()) {
        $reason = $target === null ? PyinfraAdjustmentTargetReason($snapshot) : 'bank snapshot expired';
        $snapshot['adjustment_status'] = 'skipped: ' . $reason;
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $snapshot['adjustment_target'] = $target / 100;
    $external = 'pyinfra-fints-balance-adjustment:' . $id;
    $tag = 'fints-balance-adjustment';
    $label = 'FinTS balance adjustment';
    // Serialize adjustment requests for this account inside the importer container.
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-adjust-' . hash('sha256', $id) . '.lock', 'c');
    if ($lock === false) {
        $snapshot['adjustment_status'] = 'skipped: cannot acquire lock';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    try {
        if (!flock($lock, LOCK_EX | LOCK_NB)) {
            $snapshot['adjustment_status'] = 'skipped: another adjustment is running';
            error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
            return $snapshot;
        }
        $account = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify current Firefly balance');
        }
        $current = (int)round((float)$attrs['current_balance'] * 100);
        $matches = [];
        for ($page = 1; ; ++$page) {
            $response = PyinfraAdjustmentApi('GET', 'accounts/' . $id . '/transactions?limit=100&page=' . $page);
            $total = $response['meta']['pagination']['total_pages'] ?? null;
            if (!is_numeric($total) || !is_array($response['data'] ?? null) || $page > 10000) {
                throw new \RuntimeException('Cannot verify existing adjustments');
            }
            foreach ($response['data'] as $group) {
                $splits = $group['attributes']['transactions'] ?? [];
                foreach ($splits as $entry) {
                    if (($entry['external_id'] ?? '') !== $external) {
                        continue;
                    }
                    if (count($splits) !== 1 || !in_array($tag, $entry['tags'] ?? [], true) ||
                        ($entry['description'] ?? '') !== $label ||
                        ($entry['currency_code'] ?? '') !== $snapshot['currency'] ||
                        !is_numeric($entry['amount'] ?? null) ||
                        !ctype_digit((string)($group['id'] ?? '')) ||
                        !ctype_digit((string)($entry['transaction_journal_id'] ?? ''))) {
                        throw new \RuntimeException('Existing adjustment is not an unmodified owned transaction');
                    }
                    $sign = ($entry['type'] === 'deposit' && (string)$entry['destination_id'] === $id &&
                        $entry['source_name'] === $label) ? 1 :
                        (($entry['type'] === 'withdrawal' && (string)$entry['source_id'] === $id &&
                        $entry['destination_name'] === $label) ? -1 : 0);
                    if ($sign === 0 || !empty($entry['has_attachments']) || !empty($entry['reconciled']) ||
                        !empty($entry['notes']) || count($entry['tags']) !== 1 ||
                        !empty($entry['budget_id']) || !empty($entry['category_id']) || !empty($entry['bill_id'])) {
                        throw new \RuntimeException('Existing adjustment was modified; review required');
                    }
                    $matches[] = [$group['id'], $entry, $sign * (int)round((float)$entry['amount'] * 100)];
                }
            }
            if ($page >= (int)$total) {
                break;
            }
        }
        if (count($matches) > 1) {
            throw new \RuntimeException('Multiple owned adjustments require review');
        }
        $existing = $matches[0] ?? null;
        $old = $existing[2] ?? 0;
        $desired = $target - ($current - $old);
        if ($desired === $old) {
            $snapshot['adjustment_status'] = 'unchanged';
        } else {
            // Firefly may not support changing transaction direction in place.
            // Remove only the precisely identified unmodified adjustment when neutralizing or reversing.
            if ($existing !== null && ($desired === 0 || ($desired > 0) !== ($old > 0))) {
                PyinfraAdjustmentApi('DELETE', 'transactions/' . $existing[0]);
                $existing = null;
            }
            if ($desired !== 0) {
                $entry = [
                    'type' => $desired > 0 ? 'deposit' : 'withdrawal',
                    'date' => date('Y-m-d'), 'amount' => number_format(abs($desired) / 100, 2, '.', ''),
                    'currency_code' => $snapshot['currency'], 'description' => $label,
                    'external_id' => $external, 'tags' => [$tag],
                ];
                if ($desired > 0) {
                    $entry['source_name'] = $label;
                    $entry['destination_id'] = $id;
                } else {
                    $entry['source_id'] = $id;
                    $entry['destination_name'] = $label;
                }
                $payload = ['apply_rules' => false, 'fire_webhooks' => false, 'transactions' => [$entry]];
                if ($existing === null) {
                    $payload['error_if_duplicate_hash'] = true;
                    PyinfraAdjustmentApi('POST', 'transactions', $payload);
                } else {
                    $payload['transactions'][0]['transaction_journal_id'] = $existing[1]['transaction_journal_id'];
                    PyinfraAdjustmentApi('PUT', 'transactions/' . $existing[0], $payload);
                }
            }
            $snapshot['adjustment_status'] = 'updated; verification pending';
        }
        $verified = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $verified['data']['attributes'] ?? [];
        if ((string)($verified['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify adjusted balance');
        }
        $snapshot['firefly'] = (float)$attrs['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['adjustment_status'] = (int)round($snapshot['firefly'] * 100) === $target
            ? ($desired === $old ? 'unchanged; verified' : 'updated; verified')
            : 'verification mismatch; review required';
    } catch (\Throwable $error) {
        $snapshot['adjustment_status'] = 'failed or write status uncertain; review before retrying';
    } finally {
        fclose($lock);
    }
    error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
    return $snapshot;
}

function PyinfraBalanceComparison(array $importMessages = [])
{
    global $session;
    if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') !== '1') {
        return null;
    }
    $snapshot = $session->get('pyinfra_bank_balance', ['status' => 'unavailable']);
    if ($snapshot['status'] !== 'available') {
        return $snapshot;
    }
    $snapshot['firefly_status'] = 'unavailable';
    try {
        $id = (string)$session->get('firefly_account');
        if (!ctype_digit($id)) {
            return $snapshot;
        }
        $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/accounts/' . $id);
        try {
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => [
                    'Authorization: Bearer ' . $session->get('firefly_access_token'),
                    'Accept: application/json',
                ],
                CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
                CURLOPT_FOLLOWLOCATION => false,
            ]);
            $body = curl_exec($curl);
            if ($body === false || curl_getinfo($curl, CURLINFO_RESPONSE_CODE) !== 200) {
                return $snapshot;
            }
            $account = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
        $attributes = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attributes['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attributes['current_balance'] ?? null)) {
            $snapshot['firefly_status'] = 'account or currency mismatch';
            return $snapshot;
        }
        $snapshot['firefly'] = (float)$attributes['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['firefly_status'] = 'available';
        if (getenv('PYINFRA_FINTS_AUTO_ADJUST_BALANCE') === '1') {
            $snapshot = PyinfraAdjustBalance($snapshot, $id, $importMessages);
        }
    } catch (\Throwable $error) {
        $snapshot['firefly_status'] = 'unavailable';
    }
    return $snapshot;
}

function RunImportWithJS()"""

BALANCE_BATCH_LEDGER = r"""function PyinfraAdjustmentApi(string $method, string $path, ?array $payload = null): array
{
    global $session;
    $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/' . $path);
    try {
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $session->get('firefly_access_token'),
                'Accept: application/json', 'Content-Type: application/json',
            ],
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($payload !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        $body = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        if ($body === false || $status < 200 || $status >= 300) {
            throw new \RuntimeException('Balance adjustment API request failed');
        }
        return $status === 204 ? [] : json_decode($body, true, 512, JSON_THROW_ON_ERROR);
    } finally {
        curl_close($curl);
    }
}

function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    // Credit limits and available funds describe spending power, not account assets.
    if (($snapshot['currency'] ?? '') !== 'EUR' || !is_numeric($snapshot['booked'] ?? null)) {
        return null;
    }
    $pending = $snapshot['pending'] ?? null;
    if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
        if (!is_numeric($pending)) {
            return null;
        }
    } else {
        $pending = 0;
    }
    return (int)round(($snapshot['booked'] + $pending) * 100);
}

function PyinfraAdjustmentTargetReason(array $snapshot): string
{
    if (($snapshot['currency'] ?? '') !== 'EUR') {
        return 'unsupported currency';
    }
    if (!is_numeric($snapshot['booked'] ?? null)) {
        return 'booked balance not reported';
    }
    return 'signed pending balance not reported';
}

function PyinfraAdjustBalance(array $snapshot, string $id, array $importMessages): array
{
    $snapshot['adjustment_status'] = 'not applied';
    if ($importMessages !== []) {
        $snapshot['adjustment_status'] = 'skipped: import warnings require review';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $target = PyinfraAdjustmentTarget($snapshot);
    if ($target === null || time() - ($snapshot['retrieved_at'] ?? 0) > 900 ||
        ($snapshot['retrieved_at'] ?? 0) > time()) {
        $reason = $target === null ? PyinfraAdjustmentTargetReason($snapshot) : 'bank snapshot expired';
        $snapshot['adjustment_status'] = 'skipped: ' . $reason;
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $snapshot['adjustment_target'] = $target / 100;
    $external = 'pyinfra-fints-balance-adjustment:' . $id;
    $tag = 'fints-balance-adjustment';
    $label = 'FinTS balance adjustment';
    // Serialize adjustment requests for this account inside the importer container.
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-adjust-' . hash('sha256', $id) . '.lock', 'c');
    if ($lock === false) {
        $snapshot['adjustment_status'] = 'skipped: cannot acquire lock';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    try {
        if (!flock($lock, LOCK_EX | LOCK_NB)) {
            $snapshot['adjustment_status'] = 'skipped: another adjustment is running';
            error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
            return $snapshot;
        }
        $account = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify current Firefly balance');
        }
        $current = (int)round((float)$attrs['current_balance'] * 100);
        $matches = [];
        for ($page = 1; ; ++$page) {
            $response = PyinfraAdjustmentApi('GET', 'accounts/' . $id . '/transactions?limit=100&page=' . $page);
            $total = $response['meta']['pagination']['total_pages'] ?? null;
            if (!is_numeric($total) || !is_array($response['data'] ?? null) || $page > 10000) {
                throw new \RuntimeException('Cannot verify existing adjustments');
            }
            foreach ($response['data'] as $group) {
                $splits = $group['attributes']['transactions'] ?? [];
                foreach ($splits as $entry) {
                    if (($entry['external_id'] ?? '') !== $external) {
                        continue;
                    }
                    if (count($splits) !== 1 || !in_array($tag, $entry['tags'] ?? [], true) ||
                        ($entry['description'] ?? '') !== $label ||
                        ($entry['currency_code'] ?? '') !== $snapshot['currency'] ||
                        !is_numeric($entry['amount'] ?? null) ||
                        !ctype_digit((string)($group['id'] ?? '')) ||
                        !ctype_digit((string)($entry['transaction_journal_id'] ?? ''))) {
                        throw new \RuntimeException('Existing adjustment is not an unmodified owned transaction');
                    }
                    $sign = ($entry['type'] === 'deposit' && (string)$entry['destination_id'] === $id &&
                        $entry['source_name'] === $label) ? 1 :
                        (($entry['type'] === 'withdrawal' && (string)$entry['source_id'] === $id &&
                        $entry['destination_name'] === $label) ? -1 : 0);
                    if ($sign === 0 || !empty($entry['has_attachments']) || !empty($entry['reconciled']) ||
                        !empty($entry['notes']) || count($entry['tags']) !== 1 ||
                        !empty($entry['budget_id']) || !empty($entry['category_id']) || !empty($entry['bill_id'])) {
                        throw new \RuntimeException('Existing adjustment was modified; review required');
                    }
                    $matches[] = [$group['id'], $entry, $sign * (int)round((float)$entry['amount'] * 100)];
                }
            }
            if ($page >= (int)$total) {
                break;
            }
        }
        if (count($matches) > 1) {
            throw new \RuntimeException('Multiple owned adjustments require review');
        }
        $existing = $matches[0] ?? null;
        $old = $existing[2] ?? 0;
        $desired = $target - ($current - $old);
        if ($desired === $old) {
            $snapshot['adjustment_status'] = 'unchanged';
        } else {
            // Firefly may not support changing transaction direction in place.
            // Remove only the precisely identified unmodified adjustment when neutralizing or reversing.
            if ($existing !== null && ($desired === 0 || ($desired > 0) !== ($old > 0))) {
                PyinfraAdjustmentApi('DELETE', 'transactions/' . $existing[0]);
                $existing = null;
            }
            if ($desired !== 0) {
                $entry = [
                    'type' => $desired > 0 ? 'deposit' : 'withdrawal',
                    'date' => date('Y-m-d'), 'amount' => number_format(abs($desired) / 100, 2, '.', ''),
                    'currency_code' => $snapshot['currency'], 'description' => $label,
                    'external_id' => $external, 'tags' => [$tag],
                ];
                if ($desired > 0) {
                    $entry['source_name'] = $label;
                    $entry['destination_id'] = $id;
                } else {
                    $entry['source_id'] = $id;
                    $entry['destination_name'] = $label;
                }
                $payload = ['apply_rules' => false, 'fire_webhooks' => false, 'transactions' => [$entry]];
                if ($existing === null) {
                    $payload['error_if_duplicate_hash'] = true;
                    PyinfraAdjustmentApi('POST', 'transactions', $payload);
                } else {
                    $payload['transactions'][0]['transaction_journal_id'] = $existing[1]['transaction_journal_id'];
                    PyinfraAdjustmentApi('PUT', 'transactions/' . $existing[0], $payload);
                }
            }
            $snapshot['adjustment_status'] = 'updated; verification pending';
        }
        $verified = PyinfraAdjustmentApi('GET', 'accounts/' . $id);
        $attrs = $verified['data']['attributes'] ?? [];
        if ((string)($verified['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify adjusted balance');
        }
        $snapshot['firefly'] = (float)$attrs['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['adjustment_status'] = (int)round($snapshot['firefly'] * 100) === $target
            ? ($desired === $old ? 'unchanged; verified' : 'updated; verified')
            : 'verification mismatch; review required';
    } catch (\Throwable $error) {
        $snapshot['adjustment_status'] = 'failed or write status uncertain; review before retrying';
    } finally {
        fclose($lock);
    }
    error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
    return $snapshot;
}

function PyinfraBalanceComparison(array $importMessages = [])
{
    global $session;
    if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') !== '1') {
        return null;
    }
    $snapshot = $session->get('pyinfra_bank_balance', ['status' => 'unavailable']);
    if ($snapshot['status'] !== 'available') {
        return $snapshot;
    }
    $snapshot['firefly_status'] = 'unavailable';
    try {
        $id = (string)$session->get('firefly_account');
        if (!ctype_digit($id)) {
            return $snapshot;
        }
        $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/accounts/' . $id);
        try {
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => [
                    'Authorization: Bearer ' . $session->get('firefly_access_token'),
                    'Accept: application/json',
                ],
                CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
                CURLOPT_FOLLOWLOCATION => false,
            ]);
            $body = curl_exec($curl);
            if ($body === false || curl_getinfo($curl, CURLINFO_RESPONSE_CODE) !== 200) {
                return $snapshot;
            }
            $account = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
        $attributes = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attributes['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attributes['current_balance'] ?? null)) {
            $snapshot['firefly_status'] = 'account or currency mismatch';
            return $snapshot;
        }
        $snapshot['firefly'] = (float)$attributes['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['firefly_status'] = 'available';
        if (getenv('PYINFRA_FINTS_AUTO_ADJUST_BALANCE') === '1') {
            $snapshot = PyinfraAdjustBalance($snapshot, $id, $importMessages);
        }
    } catch (\Throwable $error) {
        $snapshot['firefly_status'] = 'unavailable';
    }
    return $snapshot;
}

function RunImportWithJS()"""

BALANCE_TWIG_LEDGER = r"""    {% if balance_comparison is defined and balance_comparison is not null %}
        <h2>Account balance comparison</h2>
        {% if balance_comparison.status == 'available' %}
            <p>Bank snapshot: {{ balance_comparison.timestamp }} (bank local time).</p>
            <dl>
                <dt>Booked balance</dt><dd>{{ balance_comparison.booked | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                <dt>Pending balance</dt><dd>{{ balance_comparison.pending is not null ? balance_comparison.pending | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Available funds (may include credit limit)</dt><dd>{{ balance_comparison.available is not null ? balance_comparison.available | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Credit limit</dt><dd>{{ balance_comparison.credit is not null ? balance_comparison.credit | number_format(2, '.', ',') : 'Not reported' }}</dd>
                {% if balance_comparison.firefly_status == 'available' %}
                    <dt>Firefly current balance</dt><dd>{{ balance_comparison.firefly | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                    <dt>Firefly minus booked balance</dt><dd>{{ balance_comparison.booked_difference | number_format(2, '.', ',') }}</dd>
                    {% if balance_comparison.available_difference is not null %}
                        <dt>Firefly minus available funds (not a ledger correction)</dt><dd>{{ balance_comparison.available_difference | number_format(2, '.', ',') }}</dd>
                    {% endif %}
                {% else %}
                    <dt>Firefly balance</dt><dd>{{ balance_comparison.firefly_status }}</dd>
                {% endif %}
            </dl>
            <p>Balances are snapshots taken at different times.</p>
            {% if balance_comparison.adjustment_status is defined %}
                <p>Balance adjustment: {{ balance_comparison.adjustment_status }}</p>
                {% if balance_comparison.adjustment_target is defined %}
                    <p>Account balance target: {{ balance_comparison.adjustment_target | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</p>
                {% endif %}
            {% else %}
                <p>No adjustment has been applied.</p>
            {% endif %}
        {% else %}
            <p>Bank balance comparison unavailable: {{ balance_comparison.status }}. No adjustment has been applied.</p>
        {% endif %}
    {% endif %}

    {% if import_messages is not empty %}"""

SENDER_CROSS_STATE_HELPER = r"""    // Account-scoped API access. Never log response bodies or tokens.
    private function pyinfraApi(string $method, string $path, ?array $body = null): array
    {
        $curl = curl_init(rtrim($this->firefly_url, '/') . '/api/v1/' . $path);
        $headers = ['Authorization: Bearer ' . $this->firefly_access_token,
                    'Accept: application/json', 'Content-Type: application/json'];
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method, CURLOPT_HTTPHEADER => $headers,
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 30,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($body !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($body, JSON_THROW_ON_ERROR));
        }
        try {
            $result = curl_exec($curl);
            $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
            if ($result === false || $status < 200 || $status >= 300) {
                throw new \RuntimeException('FinTS pending reconciliation API request failed');
            }
            return json_decode($result, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
    }

    private function pyinfraAccountEntries(): array
    {
        $entries = [];
        $page = 1;
        do {
            $result = $this->pyinfraApi('GET', 'accounts/' . $this->firefly_account_id .
                '/transactions?limit=100&page=' . $page);
            if (!is_array($result['data'] ?? null) || !is_numeric($result['meta']['pagination']['total_pages'] ?? null) || $page > 10000) {
                throw new \RuntimeException('FinTS pending reconciliation could not verify account transactions');
            }
            foreach ($result['data'] as $group) {
                $transactions = $group['attributes']['transactions'] ?? [];
                if (count($transactions) !== 1) {
                    continue;
                }
                $entry = $transactions[0];
                if (!isset($group['id']) || !is_array($entry)) {
                    throw new \RuntimeException('Invalid Firefly transaction response');
                }
                $entries[] = [$group['id'], $entry];
            }
            ++$page;
        } while ($page <= $result['meta']['pagination']['total_pages']);
        return $entries;
    }

    private static function pyinfraFingerprint(array $entry): string
    {
        return hash('sha256', json_encode([
            $entry['type'], substr($entry['date'], 0, 10),
            number_format((float)$entry['amount'], 8, '.', ''),
            $entry['description'], $entry['source_id'] ?? $entry['source_name'] ?? '',
            $entry['destination_id'] ?? $entry['destination_name'] ?? '',
        ], JSON_THROW_ON_ERROR));
    }

    private function pyinfraSameCounterparty(array $incoming, array $existing): bool
    {
        foreach (['source', 'destination'] as $side) {
            if (isset($incoming[$side . '_id'])) {
                if ((string)$incoming[$side . '_id'] !== (string)($existing[$side . '_id'] ?? '')) {
                    return false;
                }
            } elseif (trim($incoming[$side . '_name'] ?? '') === '' ||
                trim($incoming[$side . '_name']) !== trim($existing[$side . '_name'] ?? '')) {
                return false;
            }
        }
        return true;
    }

    private static function pyinfraDuplicateId(array $errors): ?string
    {
        if (count($errors) !== 1 || !is_string($errors[0] ?? null) ||
            !preg_match('/^Duplicate of transaction #([1-9][0-9]*)\.$/D', $errors[0], $match)) {
            return null;
        }
        return $match[1];
    }

    private function pyinfraVerifiedDuplicate(array $errors, array $body): bool
    {
        $id = self::pyinfraDuplicateId($errors);
        if ($id === null || count($body['transactions'] ?? []) !== 1) {
            return false;
        }
        try {
            $response = $this->pyinfraApi('GET', 'transactions/' . $id);
            $entries = $response['data']['attributes']['transactions'] ?? [];
            if ((string)($response['data']['id'] ?? '') !== $id || count($entries) !== 1) {
                return false;
            }
            $entry = $entries[0];
            $incoming = $body['transactions'][0];
            $account = (string)$this->firefly_account_id;
            if (!in_array($account, [(string)($entry['source_id'] ?? ''), (string)($entry['destination_id'] ?? '')], true) ||
                ($entry['type'] ?? '') !== $incoming['type'] ||
                substr($entry['date'] ?? '', 0, 10) !== substr($incoming['date'], 0, 10) ||
                !is_numeric($entry['amount'] ?? null) ||
                number_format((float)$entry['amount'], 8, '.', '') !== number_format((float)$incoming['amount'], 8, '.', '') ||
                (isset($incoming['currency_code']) && ($entry['currency_code'] ?? '') !== $incoming['currency_code']) ||
                !empty($entry['deleted_at']) ||
                in_array('fints-pending', $entry['tags'] ?? [], true)) {
                return false;
            }
            // Firefly explicitly matched the original import hash; rules may have changed the description.
            return true;
        } catch (\Throwable $error) {
            return false;
        }
    }

    private static function pyinfraReference(array $entry): string
    {
        $reference = trim($entry['sepa_ct_id'] ?? '');
        return in_array(strtoupper($reference), ['NONREF', 'NOTPROVIDED'], true) ? '' : $reference;
    }

    private function pyinfraClassifyExisting(array $incoming, array $entries, bool $pending): array
    {
        $prefix = 'pyinfra-fints-';
        $scope = $this->firefly_account_id . ':';
        $fingerprint = self::pyinfraFingerprint($incoming);
        $reference = self::pyinfraReference($incoming);
        $exactPending = [];
        $exactBooked = [];
        $possible = [];
        foreach ($entries as [$id, $entry]) {
            $external = $entry['external_id'] ?? '';
            $taggedPending = in_array('fints-pending', $entry['tags'] ?? [], true);
            $ownedPending = $taggedPending && str_starts_with($external, $prefix . 'pending:' . $scope);
            $ownedBooked = !$taggedPending && str_starts_with($external, $prefix . 'booked:' . $scope);
            if (($entry['type'] ?? '') !== $incoming['type'] ||
                !is_numeric($entry['amount'] ?? null) ||
                (isset($incoming['currency_code']) && ($entry['currency_code'] ?? '') !== $incoming['currency_code']) ||
                !empty($entry['deleted_at']) ||
                in_array('fints-balance-adjustment', $entry['tags'] ?? [], true)) {
                continue;
            }
            $account = (string)$this->firefly_account_id;
            if (!in_array($account, [(string)($entry['source_id'] ?? ''), (string)($entry['destination_id'] ?? '')], true)) {
                continue;
            }
            $sameAmount = number_format((float)$entry['amount'], 8, '.', '') === number_format((float)$incoming['amount'], 8, '.', '');
            $sameParty = $this->pyinfraSameCounterparty($incoming, $entry);
            $sameDate = substr($entry['date'] ?? '', 0, 10) === substr($incoming['date'], 0, 10);
            $otherReference = self::pyinfraReference($entry);
            $sameReference = $reference !== '' && $reference === $otherReference;
            $compatibleReference = $reference === $otherReference || $reference === '' || $otherReference === '';
            $marker = ($ownedPending && $external === $prefix . 'pending:' . $scope . $fingerprint) ||
                ($ownedBooked && $external === $prefix . 'booked:' . $scope . $fingerprint);
            $sameDescription = ($entry['description'] ?? '') === $incoming['description'];
            $sameFields = $sameAmount && $sameParty && $sameDate && $sameDescription;
            $strongReference = $sameReference && $sameAmount && $sameParty && $sameDate;
            if ($compatibleReference && ($marker || $strongReference || $sameFields)) {
                if ($ownedPending) {
                    $exactPending[] = [$id, $entry];
                } elseif (!$taggedPending) {
                    $exactBooked[] = [$id, $entry];
                } else {
                    $possible[] = [$id, $entry];
                }
                continue;
            }
            // Changed dates/descriptions are not safe to silently treat as new
            // when a cross-state or importer-owned candidate may already exist.
            $nearDate = abs(strtotime(substr($entry['date'] ?? '', 0, 10)) -
                strtotime(substr($incoming['date'], 0, 10))) <= 7 * 86400;
            if (($ownedPending || $ownedBooked || $pending || $taggedPending) && $nearDate &&
                ($sameReference || ($compatibleReference && $sameParty && $sameAmount && $sameDescription))) {
                $possible[] = [$id, $entry];
            }
        }
        if (count($exactPending) + count($exactBooked) > 1) {
            throw new \RuntimeException('multiple exact matches across booked and pending entries', 4101);
        }
        if ($possible !== []) {
            throw new \RuntimeException('possible changed transaction match', 4102);
        }
        return [$exactPending[0] ?? null, $exactBooked[0] ?? null];
    }

    private function pyinfraReconcile(Transaction $transaction, array &$body): bool
    {
        $data = $body['transactions'][0];
        $pending = !$transaction->getBooked();
        $fingerprint = self::pyinfraFingerprint($data);
        $scope = $this->firefly_account_id . ':';
        [$existingPending, $existingBooked] = $this->pyinfraClassifyExisting(
            $data, $this->pyinfraAccountEntries(), $pending
        );
        if ($existingBooked !== null) {
            // A stale pending response must never recreate a booked entry.
            return true;
        }
        if ($existingPending !== null) {
            if (!$pending) {
                [$id, $entry] = $existingPending;
                $data['transaction_journal_id'] = $entry['transaction_journal_id'];
                $data['tags'] = array_values(array_diff($entry['tags'], ['fints-pending']));
                $data['external_id'] = 'pyinfra-fints-booked:' . $scope . $fingerprint;
                $this->pyinfraApi('PUT', 'transactions/' . $id, [
                    'apply_rules' => false, 'fire_webhooks' => false, 'transactions' => [$data],
                ]);
            }
            return true;
        }
        $body['transactions'][0]['external_id'] = 'pyinfra-fints-' .
            ($pending ? 'pending:' : 'booked:') . $scope . $fingerprint;
        if ($pending) {
            $body['transactions'][0]['tags'] = ['fints-pending'];
            $body['apply_rules'] = false;
        }
        return false;
    }

    private $transactions;"""

SENDER_CROSS_STATE = r"""            {
                $body = $request->getBody();
                try {
                    $transaction->getBooked();
                } catch (\Error $error) {
                    $transaction->setBooked(true);
                }
                try {
                    $handled = $this->pyinfraReconcile($transaction, $body);
                } catch (\Throwable $error) {
                    // Do not leak bank details or API responses in logs.
                    $reason = match ($error->getCode()) {
                        4101 => 'multiple exact booked/pending matches',
                        4102 => 'possible changed transaction match',
                        default => 'transaction lookup or update failed',
                    };
                    error_log('[pyinfra-fints] Import outcome: reconciliation failed: ' . $reason);
                    $result[] = ['transaction' => $transaction,
                        'messages' => ['Pending reconciliation failed: ' . $reason . '. Review existing Firefly entries before retrying.']];
                    continue;
                }
                if ($handled) {
                    error_log('[pyinfra-fints] Import outcome: existing entry retained or reconciled');
                    continue;
                }
                $request->setBody($body);
            }
            try {
                $response = $request->post();
            } catch (\Throwable $error) {
                error_log('[pyinfra-fints] Import outcome: Firefly request failed; write status unknown');
                $result[] = ['transaction' => $transaction,
                    'messages' => ['Firefly request failed. Check whether the transaction was stored before retrying.']];
                continue;
            }"""

BALANCE_BATCH_SYNC = r"""function PyinfraAdjustmentApi(string $method, string $path, ?array $payload = null): array
{
    global $session;
    $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/' . $path);
    try {
        curl_setopt_array($curl, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $session->get('firefly_access_token'),
                'Accept: application/json', 'Content-Type: application/json',
            ],
            CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        if ($payload !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        $body = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        if ($body === false || $status < 200 || $status >= 300) {
            throw new \RuntimeException('Balance adjustment API request failed', $status);
        }
        return $status === 204 ? [] : json_decode($body, true, 512, JSON_THROW_ON_ERROR);
    } finally {
        curl_close($curl);
    }
}

function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    // Credit limits and available funds describe spending power, not account assets.
    if (($snapshot['currency'] ?? '') !== 'EUR' || !is_numeric($snapshot['booked'] ?? null)) {
        return null;
    }
    $pending = $snapshot['pending'] ?? null;
    if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
        if (!is_numeric($pending)) {
            return null;
        }
    } else {
        $pending = 0;
    }
    return (int)round(($snapshot['booked'] + $pending) * 100);
}

function PyinfraAdjustmentTargetReason(array $snapshot): string
{
    if (($snapshot['currency'] ?? '') !== 'EUR') {
        return 'unsupported currency';
    }
    if (!is_numeric($snapshot['booked'] ?? null)) {
        return 'booked balance not reported';
    }
    return 'signed pending balance not reported';
}

function PyinfraImportWriteUncertain(array $messages): bool
{
    foreach ($messages as $result) {
        foreach (is_array($result) ? ($result['messages'] ?? []) : [] as $message) {
            if (is_string($message) && (str_starts_with($message, 'Firefly request failed.') ||
                str_starts_with($message, 'Pending reconciliation failed: transaction lookup or update failed') ||
                str_starts_with($message, 'Pending reconciliation failed: pending lookup or update failed') ||
                str_starts_with($message, 'Pending reconciliation failed.'))) {
                return true;
            }
        }
    }
    return false;
}

function PyinfraAdjustBalance(array $snapshot, string $id, array $importMessages, ?callable $api = null): array
{
    $api = $api ?? static fn($method, $path, $payload = null) => PyinfraAdjustmentApi($method, $path, $payload);
    $snapshot['adjustment_status'] = 'not applied';
    // Balance synchronization is independent of rejected imports. An outstanding
    // write with an unknown outcome is different: the balance may still change.
    if (PyinfraImportWriteUncertain($importMessages)) {
        $snapshot['adjustment_status'] = 'skipped: import write status uncertain';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $target = PyinfraAdjustmentTarget($snapshot);
    if ($target === null || time() - ($snapshot['retrieved_at'] ?? 0) > 900 ||
        ($snapshot['retrieved_at'] ?? 0) > time()) {
        $reason = $target === null ? PyinfraAdjustmentTargetReason($snapshot) : 'bank snapshot expired';
        $snapshot['adjustment_status'] = 'skipped: ' . $reason;
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $snapshot['adjustment_target'] = $target / 100;
    $external = 'pyinfra-fints-balance-adjustment:' . $id;
    $tag = 'fints-balance-adjustment';
    $label = 'FinTS balance adjustment';
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-adjust-' . hash('sha256', $id) . '.lock', 'c');
    if ($lock === false) {
        $snapshot['adjustment_status'] = 'skipped: cannot acquire lock';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $stage = 'account lookup';
    try {
        if (!flock($lock, LOCK_EX | LOCK_NB)) {
            $snapshot['adjustment_status'] = 'skipped: another adjustment is running';
            error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
            return $snapshot;
        }
        $account = $api('GET', 'accounts/' . $id);
        $attrs = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify current Firefly balance');
        }
        $current = (int)round((float)$attrs['current_balance'] * 100);
        $snapshot['adjustment_before'] = $current / 100;
        $date = substr($attrs['current_balance_date'] ?? date('Y-m-d'), 0, 10);
        if (!preg_match('/^\d{4}-\d{2}-\d{2}$/D', $date)) {
            throw new \RuntimeException('Invalid balance date');
        }
        $stage = 'existing adjustment lookup';
        $matches = [];
        for ($page = 1; ; ++$page) {
            $response = $api('GET', 'accounts/' . $id . '/transactions?limit=100&page=' . $page);
            $total = $response['meta']['pagination']['total_pages'] ?? null;
            if (!is_numeric($total) || !is_array($response['data'] ?? null) || $page > 10000) {
                throw new \RuntimeException('Cannot verify existing adjustments');
            }
            foreach ($response['data'] as $group) {
                $splits = $group['attributes']['transactions'] ?? [];
                foreach ($splits as $entry) {
                    if (($entry['external_id'] ?? '') !== $external) {
                        continue;
                    }
                    if (count($splits) !== 1 || !in_array($tag, $entry['tags'] ?? [], true) ||
                        ($entry['description'] ?? '') !== $label ||
                        ($entry['currency_code'] ?? '') !== $snapshot['currency'] ||
                        !is_numeric($entry['amount'] ?? null) ||
                        !ctype_digit((string)($group['id'] ?? '')) ||
                        !ctype_digit((string)($entry['transaction_journal_id'] ?? ''))) {
                        throw new \RuntimeException('Existing adjustment is not an unmodified owned transaction');
                    }
                    $sign = ($entry['type'] === 'deposit' && (string)$entry['destination_id'] === $id &&
                        $entry['source_name'] === $label) ? 1 :
                        (($entry['type'] === 'withdrawal' && (string)$entry['source_id'] === $id &&
                        $entry['destination_name'] === $label) ? -1 : 0);
                    if ($sign === 0 || !empty($entry['has_attachments']) || !empty($entry['reconciled']) ||
                        !empty($entry['notes']) || count($entry['tags']) !== 1 ||
                        !empty($entry['budget_id']) || !empty($entry['category_id']) || !empty($entry['bill_id']) ||
                        !isset($entry['date']) || substr($entry['date'], 0, 10) > $date) {
                        throw new \RuntimeException('Existing adjustment was modified or is not in the current balance');
                    }
                    $matches[] = [$group['id'], $entry, $sign * (int)round((float)$entry['amount'] * 100)];
                }
            }
            if ($page >= (int)$total) {
                break;
            }
        }
        if (count($matches) > 1) {
            throw new \RuntimeException('Multiple owned adjustments require review');
        }
        $existing = $matches[0] ?? null;
        $old = $existing[2] ?? 0;
        $desired = $target - ($current - $old);
        $snapshot['adjustment_amount'] = $desired / 100;
        $snapshot['adjustment_id'] = $existing[0] ?? null;
        if ($desired !== $old) {
            if ($existing !== null && ($desired === 0 || ($desired > 0) !== ($old > 0))) {
                $stage = 'remove owned adjustment';
                $api('DELETE', 'transactions/' . $existing[0]);
                $existing = null;
                $snapshot['adjustment_id'] = null;
            }
            if ($desired !== 0) {
                $entry = [
                    'type' => $desired > 0 ? 'deposit' : 'withdrawal',
                    'date' => $date, 'amount' => number_format(abs($desired) / 100, 2, '.', ''),
                    'currency_code' => $snapshot['currency'], 'description' => $label,
                    'external_id' => $external, 'tags' => [$tag],
                ];
                if ($desired > 0) {
                    $entry['source_name'] = $label;
                    $entry['destination_id'] = $id;
                } else {
                    $entry['source_id'] = $id;
                    $entry['destination_name'] = $label;
                }
                $payload = ['apply_rules' => false, 'fire_webhooks' => false, 'transactions' => [$entry]];
                if ($existing === null) {
                    $stage = 'create adjustment';
                    $payload['error_if_duplicate_hash'] = true;
                    $response = $api('POST', 'transactions', $payload);
                } else {
                    $stage = 'update adjustment';
                    $payload['transactions'][0]['transaction_journal_id'] = $existing[1]['transaction_journal_id'];
                    $response = $api('PUT', 'transactions/' . $existing[0], $payload);
                }
                $writtenId = (string)($response['data']['id'] ?? '');
                if (!ctype_digit($writtenId) || ($existing !== null && $writtenId !== (string)$existing[0])) {
                    throw new \RuntimeException('Adjustment response did not identify the written transaction');
                }
                $snapshot['adjustment_id'] = $writtenId;
            }
        }
        $stage = 'verify balance';
        $verified = $api('GET', 'accounts/' . $id);
        $attrs = $verified['data']['attributes'] ?? [];
        if ((string)($verified['data']['id'] ?? '') !== $id ||
            ($attrs['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attrs['current_balance'] ?? null)) {
            throw new \RuntimeException('Cannot verify adjusted balance');
        }
        $snapshot['firefly'] = (float)$attrs['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = ($snapshot['available'] ?? null) !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['adjustment_difference'] = ((int)round($snapshot['firefly'] * 100) - $target) / 100;
        $snapshot['adjustment_status'] = $snapshot['adjustment_difference'] == 0
            ? ($desired === $old ? 'unchanged; verified' : 'updated; verified')
            : 'verification mismatch; review required';
    } catch (\Throwable $error) {
        $status = $error->getCode();
        $snapshot['adjustment_status'] = 'failed: ' . $stage .
            ($status >= 400 && $status <= 599 ? ' (HTTP ' . $status . ')' : '') . '; review before retrying';
    } finally {
        fclose($lock);
    }
    error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
    return $snapshot;
}

function PyinfraBalanceComparison(array $importMessages = [])
{
    global $session;
    if (getenv('PYINFRA_FINTS_RECONCILE_BALANCE') !== '1') {
        return null;
    }
    $snapshot = $session->get('pyinfra_bank_balance', ['status' => 'unavailable']);
    if ($snapshot['status'] !== 'available') {
        return $snapshot;
    }
    $snapshot['firefly_status'] = 'unavailable';
    try {
        $id = (string)$session->get('firefly_account');
        if (!ctype_digit($id)) {
            return $snapshot;
        }
        $curl = curl_init(rtrim($session->get('firefly_url'), '/') . '/api/v1/accounts/' . $id);
        try {
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => [
                    'Authorization: Bearer ' . $session->get('firefly_access_token'),
                    'Accept: application/json',
                ],
                CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15,
                CURLOPT_FOLLOWLOCATION => false,
            ]);
            $body = curl_exec($curl);
            if ($body === false || curl_getinfo($curl, CURLINFO_RESPONSE_CODE) !== 200) {
                return $snapshot;
            }
            $account = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
        $attributes = $account['data']['attributes'] ?? [];
        if ((string)($account['data']['id'] ?? '') !== $id ||
            ($attributes['currency_code'] ?? '') !== $snapshot['currency'] ||
            !is_numeric($attributes['current_balance'] ?? null)) {
            $snapshot['firefly_status'] = 'account or currency mismatch';
            return $snapshot;
        }
        $snapshot['firefly'] = (float)$attributes['current_balance'];
        $snapshot['booked_difference'] = $snapshot['firefly'] - $snapshot['booked'];
        $snapshot['available_difference'] = $snapshot['available'] !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['firefly_status'] = 'available';
        if (getenv('PYINFRA_FINTS_AUTO_ADJUST_BALANCE') === '1') {
            $snapshot = PyinfraAdjustBalance($snapshot, $id, $importMessages);
        }
    } catch (\Throwable $error) {
        $snapshot['firefly_status'] = 'unavailable';
    }
    return $snapshot;
}

function RunImportWithJS()"""

BALANCE_TWIG_SYNC = r"""    {% if balance_comparison is defined and balance_comparison is not null %}
        <h2>Account balance comparison</h2>
        {% if balance_comparison.status == 'available' %}
            <p>Bank snapshot: {{ balance_comparison.timestamp }} (bank local time).</p>
            <dl>
                <dt>Booked balance</dt><dd>{{ balance_comparison.booked | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                <dt>Pending balance</dt><dd>{{ balance_comparison.pending is not null ? balance_comparison.pending | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Available funds (may include credit limit)</dt><dd>{{ balance_comparison.available is not null ? balance_comparison.available | number_format(2, '.', ',') : 'Not reported' }}</dd>
                <dt>Credit limit</dt><dd>{{ balance_comparison.credit is not null ? balance_comparison.credit | number_format(2, '.', ',') : 'Not reported' }}</dd>
                {% if balance_comparison.firefly_status == 'available' %}
                    <dt>Firefly current balance</dt><dd>{{ balance_comparison.firefly | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</dd>
                    <dt>Firefly minus booked balance</dt><dd>{{ balance_comparison.booked_difference | number_format(2, '.', ',') }}</dd>
                    {% if balance_comparison.available_difference is not null %}
                        <dt>Firefly minus available funds (not a ledger correction)</dt><dd>{{ balance_comparison.available_difference | number_format(2, '.', ',') }}</dd>
                    {% endif %}
                {% else %}
                    <dt>Firefly balance</dt><dd>{{ balance_comparison.firefly_status }}</dd>
                {% endif %}
            </dl>
            <p>Balances are snapshots taken at different times.</p>
            {% if balance_comparison.adjustment_status is defined %}
                <p>Balance adjustment: {{ balance_comparison.adjustment_status }}</p>
                {% if balance_comparison.adjustment_target is defined %}
                    <p>Account balance target: {{ balance_comparison.adjustment_target | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</p>
                    {% if balance_comparison.adjustment_before is defined %}
                        <p>Firefly before adjustment: {{ balance_comparison.adjustment_before | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</p>
                    {% endif %}
                    {% if balance_comparison.adjustment_amount is defined %}
                        <p>Required correction transaction amount: {{ balance_comparison.adjustment_amount | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</p>
                    {% endif %}
                    {% if balance_comparison.adjustment_id is defined and balance_comparison.adjustment_id is not null %}
                        <p>Firefly adjustment transaction ID: {{ balance_comparison.adjustment_id }}</p>
                    {% endif %}
                    {% if balance_comparison.adjustment_difference is defined %}
                        <p>Remaining difference from target: {{ balance_comparison.adjustment_difference | number_format(2, '.', ',') }} {{ balance_comparison.currency }}</p>
                    {% endif %}
                    <p>Balance synchronization does not resolve any transaction import warnings shown below.</p>
                {% endif %}
            {% else %}
                <p>No adjustment has been applied.</p>
            {% endif %}
        {% else %}
            <p>Bank balance comparison unavailable: {{ balance_comparison.status }}. No adjustment has been applied.</p>
        {% endif %}
    {% endif %}

    {% if import_messages is not empty %}"""

# Keep previous exact blocks for migrations; change only the target calculation.
BALANCE_BATCH_BOOKED = BALANCE_BATCH_SYNC.replace(r"""function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    // Credit limits and available funds describe spending power, not account assets.
    if (($snapshot['currency'] ?? '') !== 'EUR' || !is_numeric($snapshot['booked'] ?? null)) {
        return null;
    }
    $pending = $snapshot['pending'] ?? null;
    if (getenv('PYINFRA_FINTS_IMPORT_PENDING') === '1') {
        if (!is_numeric($pending)) {
            return null;
        }
    } else {
        $pending = 0;
    }
    return (int)round(($snapshot['booked'] + $pending) * 100);
}

function PyinfraAdjustmentTargetReason(array $snapshot): string
{
    if (($snapshot['currency'] ?? '') !== 'EUR') {
        return 'unsupported currency';
    }
    if (!is_numeric($snapshot['booked'] ?? null)) {
        return 'booked balance not reported';
    }
    return 'signed pending balance not reported';
}

""", r"""function PyinfraAdjustmentTarget(array $snapshot): ?int
{
    // Match the bank-reported booked balance directly. Pending transactions
    // are already reflected in Firefly's current balance after import.
    if (($snapshot['currency'] ?? '') !== 'EUR' || !is_numeric($snapshot['booked'] ?? null)) {
        return null;
    }
    return (int)round($snapshot['booked'] * 100);
}

function PyinfraAdjustmentTargetReason(array $snapshot): string
{
    if (($snapshot['currency'] ?? '') !== 'EUR') {
        return 'unsupported currency';
    }
    return 'booked balance not reported';
}

""", 1)
BALANCE_TWIG_BOOKED = BALANCE_TWIG_SYNC.replace(
    "<dt>Booked balance</dt>", "<dt>Bank booked balance</dt>", 1
).replace(
    "<dt>Pending balance</dt>", "<dt>Pending balance (informational)</dt>", 1
).replace("Account balance target:", "Account balance target (bank booked balance):", 1)


PATCHES = {
    TARGET: ((OLD, NEW),),
    "/app/public/html/macros.twig": ((MACRO_OLD, MACRO_NEW),),
    "/app/GetImportData.php": ((GUARD_OLD, GUARD_NEW), (DONE_OLD, DONE_NEW),
        (REVIEW_OLD, REVIEW_NEW), (CAMT_REVIEW_OLD, CAMT_REVIEW_NEW),
        (BALANCE_SELECT_OLD, BALANCE_SELECT_NEW), (BALANCE_READ_OLD, BALANCE_READ_ADJUST)),
    "/app/public/html/show-transactions.twig": ((TWIG_OLD, TWIG_NEW),),
    "/app/TransactionsToFireflySender.php": ((SENDER_OLD, SENDER_CROSS_STATE),
        (SENDER_HELPER_OLD, SENDER_CROSS_STATE_HELPER), (POST_OLD, POST_VERIFIED), (SUCCESS_OLD, SUCCESS_NEW)),
    "/app/public/html/done.twig": ((CONFIRM_OLD, CONFIRM_NEW), (BALANCE_TWIG_OLD, BALANCE_TWIG_BOOKED)),
    "/app/RunImportBatched.php": ((BALANCE_BATCH_OLD, BALANCE_BATCH_BOOKED),
        (BALANCE_JS_OLD, BALANCE_JS_ADJUST), (BALANCE_NOJS_OLD, BALANCE_NOJS_ADJUST)),
    "/vendor/nemiah/php-fints/lib/Fhp/Action/GetStatementOfAccount.php": ((MT_OLD, MT_EXTENDED),
        (PENDING_PROPERTY_OLD, PENDING_PROPERTY_NEW), (PENDING_END_OLD, PENDING_END_NEW),
        (PENDING_METHOD_OLD, PENDING_IMPORT_METHOD),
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
    if (PENDING_METHOD_OLD, PENDING_IMPORT_METHOD) in patches:
        for previous in (PENDING_METHOD_NEW, PENDING_PREVIEW_METHOD):
            if result.count(previous) == 1:
                result = result.replace(previous, PENDING_METHOD_OLD, 1)
    # Normalize exact earlier sender versions before applying the current patch.
    for old, _current, previous, broken in (
        (SENDER_OLD, SENDER_OUTCOME, SENDER_NEW, SENDER_NEW.replace(r"\Error", r"\\Error")),
        (SENDER_HELPER_OLD, SENDER_SCOPED_HELPER, SENDER_HELPER_NEW,
         SENDER_HELPER_NEW.replace(r"\RuntimeException", r"\\RuntimeException")),
    ):
        if any(anchor == old for anchor, _new in patches):
            for version in (previous, broken):
                if result.count(version) == 1:
                    result = result.replace(version, old, 1)
    # Upgrade installed read-only balance comparison blocks exactly.
    for old, previous, _current in (
        (BALANCE_READ_OLD, BALANCE_READ_NEW, BALANCE_READ_ADJUST),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_NEW, BALANCE_BATCH_ADJUST),
        (BALANCE_JS_OLD, BALANCE_JS_NEW, BALANCE_JS_ADJUST),
        (BALANCE_NOJS_OLD, BALANCE_NOJS_NEW, BALANCE_NOJS_ADJUST),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_NEW, BALANCE_TWIG_ADJUST),
    ):
        if any(anchor == old for anchor, _new in patches) and result.count(previous) == 1:
            result = result.replace(previous, old, 1)
    # Upgrade exact blocks from the previous automatic-adjustment release.
    for old, previous, current in (
        (SENDER_OLD, SENDER_OUTCOME, SENDER_CROSS_STATE),
        (SENDER_OLD, SENDER_OUTCOME_DIAGNOSTIC, SENDER_CROSS_STATE),
        (SENDER_HELPER_OLD, SENDER_SCOPED_HELPER, SENDER_CROSS_STATE_HELPER),
        (SENDER_HELPER_OLD, SENDER_DUPLICATE_HELPER, SENDER_CROSS_STATE_HELPER),
        (POST_OLD, POST_NEW, POST_VERIFIED),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_ADJUST, BALANCE_BATCH_BOOKED),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_DIAGNOSTIC, BALANCE_BATCH_BOOKED),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_FALLBACK, BALANCE_BATCH_BOOKED),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_LEDGER, BALANCE_BATCH_BOOKED),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_SYNC, BALANCE_BATCH_BOOKED),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_ADJUST, BALANCE_TWIG_BOOKED),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_LEDGER, BALANCE_TWIG_BOOKED),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_SYNC, BALANCE_TWIG_BOOKED),
    ):
        if (old, current) in patches and result.count(previous) == 1:
            result = result.replace(previous, old, 1)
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
