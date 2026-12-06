#!/usr/bin/env python3
"""Apply exact-match FinTS and Firefly reconciliation compatibility fixes."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

def history_block(name):
    """Load exact historical source blocks for installed-patch migration."""
    return "\n".join(PATCH_HISTORY[name])


PATCH_HISTORY = json.loads(
    Path(__file__).with_name("fints-patch-history.json").read_text(encoding="utf-8")
)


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

PENDING_METHOD_NEW = history_block("PENDING_METHOD_NEW")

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

PENDING_PREVIEW_METHOD = history_block("PENDING_PREVIEW_METHOD")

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

SENDER_NEW = history_block("SENDER_NEW")

SENDER_HELPER_OLD = r"""    private $transactions;"""

SENDER_HELPER_NEW = history_block("SENDER_HELPER_NEW")

CAMT_REVIEW_OLD = r"""                    $transactions = array_merge($transactions, $camt_transactions);"""

CAMT_REVIEW_NEW = r"""                    foreach ($camt_transactions as $camt_transaction) {
                        $camt_transaction->setBooked(true);
                    }
                    $transactions = array_merge($transactions, $camt_transactions);"""

SENDER_OUTCOME = history_block("SENDER_OUTCOME")

SENDER_SCOPED_HELPER = history_block("SENDER_SCOPED_HELPER")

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

BALANCE_READ_NEW = history_block("BALANCE_READ_NEW")

BALANCE_BATCH_OLD = r"""function RunImportWithJS()"""

BALANCE_BATCH_NEW = history_block("BALANCE_BATCH_NEW")

BALANCE_JS_OLD = r"""                'fints_persistence' => base64_encode($session->get('persistedFints'))"""

BALANCE_JS_NEW = r"""                'fints_persistence' => base64_encode($session->get('persistedFints')),
                'balance_comparison' => PyinfraBalanceComparison()"""

BALANCE_NOJS_OLD = r"""            'total_num_transactions' => count($transactions)
        )"""

BALANCE_NOJS_NEW = r"""            'total_num_transactions' => count($transactions),
            'balance_comparison' => PyinfraBalanceComparison()
        )"""

BALANCE_TWIG_OLD = r"""    {% if import_messages is not empty %}"""

BALANCE_TWIG_NEW = history_block("BALANCE_TWIG_NEW")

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

BALANCE_BATCH_ADJUST = history_block("BALANCE_BATCH_ADJUST")

BALANCE_JS_ADJUST = r"""                'fints_persistence' => base64_encode($session->get('persistedFints')),
                'balance_comparison' => PyinfraBalanceComparison($import_messages)"""

BALANCE_NOJS_ADJUST = r"""            'total_num_transactions' => count($transactions),
            'balance_comparison' => PyinfraBalanceComparison($import_messages)
        )"""

BALANCE_TWIG_ADJUST = history_block("BALANCE_TWIG_ADJUST")

SENDER_OUTCOME_DIAGNOSTIC = history_block("SENDER_OUTCOME_DIAGNOSTIC")

SENDER_DUPLICATE_HELPER = history_block("SENDER_DUPLICATE_HELPER")

POST_VERIFIED = r"""            if ($response instanceof ValidationErrorResponse) {
                if ($this->pyinfraVerifiedDuplicate($response->errors->all(), $request->getBody())) {
                    error_log('[pyinfra-fints] Import outcome: verified duplicate; unchanged');
                    continue;
                }
                error_log('[pyinfra-fints] Import outcome: rejected by Firefly; not a verified duplicate');"""

BALANCE_BATCH_DIAGNOSTIC = history_block("BALANCE_BATCH_DIAGNOSTIC")

BALANCE_BATCH_FALLBACK = history_block("BALANCE_BATCH_FALLBACK")

BALANCE_BATCH_LEDGER = history_block("BALANCE_BATCH_LEDGER")

BALANCE_TWIG_LEDGER = history_block("BALANCE_TWIG_LEDGER")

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

BALANCE_BATCH_SYNC = history_block("BALANCE_BATCH_SYNC")

BALANCE_TWIG_SYNC = history_block("BALANCE_TWIG_SYNC")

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


# Native Firefly reconciliation keeps historical reconciled journals immutable.
NATIVE_RECONCILIATION = Path(__file__).with_name("fints-reconcile.php").read_text(
    encoding="utf-8"
).removeprefix("<?php\n").rstrip() + "\n\n"
def native_balance_batch(reconciliation):
    """Assemble native reconciliation code while preserving exact migration anchors."""
    return (
        BALANCE_BATCH_BOOKED.split("function PyinfraAdjustBalance(", 1)[0]
        + reconciliation
        + "function PyinfraBalanceComparison("
        + BALANCE_BATCH_BOOKED.split("function PyinfraBalanceComparison(", 1)[1]
    )


BALANCE_BATCH_NATIVE_PREVIOUS = native_balance_batch(history_block("NATIVE_RECONCILIATION_V1"))
BALANCE_BATCH_NATIVE = native_balance_batch(NATIVE_RECONCILIATION)
BALANCE_TWIG_NATIVE = BALANCE_TWIG_BOOKED.replace(
    "Balance adjustment:", "Balance reconciliation:", 1
).replace(
    "Required correction transaction amount:", "Native reconciliation amount:", 1
).replace(
    "Firefly adjustment transaction ID:", "Firefly reconciliation transaction ID:", 1
).replace(
    "{% if balance_comparison.adjustment_difference is defined %}",
    """{% if balance_comparison.legacy_adjustment_removed is defined %}
                        <p>Removed legacy adjustment ID: {{ balance_comparison.legacy_adjustment_removed }}</p>
                    {% endif %}
                    {% if balance_comparison.adjustment_difference is defined %}""", 1
)


# Firefly III 6.7.15: omitted reconciliation accounts are supported by the
# native API, but the placeholder log dereferences a missing account type.
# Do not change validation or substitute a cash account for reconciliation.
CORE_SOURCE_OLD = r"""    public function setSource(?Account $account): void
    {
        if (!$account instanceof Account) {
            Log::debug('AccountValidator source is set to NULL');
        }
        if ($account instanceof Account) {
            Log::debug(sprintf('AccountValidator source is set to #%d: "%s" (%s)', $account->id, $account->name, $account->accountType->type));
        }
        $this->source = $account;
    }"""
CORE_SOURCE_NEW = CORE_SOURCE_OLD.replace(
    "$account->accountType->type", "$account->accountType?->type ?? 'unresolved'", 1
)
CORE_CASH_OLD = r"""        // there is a safety catch here. If either account is NULL, they will be replaced with the cash account.
        if (!$destinationAccount instanceof Account) {
            Log::warning('Destination account is NULL, will replace with cash account.');
            $destinationAccount = $this->accountRepository->getCashAccount();
        }

        // this is the moment for a reconciliation sanity check (again).
        if (TransactionTypeEnum::RECONCILIATION->value === $type->type) {
            [$sourceAccount, $destinationAccount] = $this->reconciliationSanityCheck($sourceAccount, $destinationAccount);
        }"""
CORE_CASH_NEW = CORE_CASH_OLD.replace(
    "if (!$destinationAccount instanceof Account) {",
    "if (!$destinationAccount instanceof Account && TransactionTypeEnum::RECONCILIATION->value !== $type->type) {",
    1,
)

CORE_PATCHES = {
    "/var/www/html/app/Validation/AccountValidator.php": ((CORE_SOURCE_OLD, CORE_SOURCE_NEW),),
    "/var/www/html/app/Factory/TransactionJournalFactory.php": ((CORE_CASH_OLD, CORE_CASH_NEW),),
}


PATCHES = {
    TARGET: ((OLD, NEW),),
    "/app/public/html/macros.twig": ((MACRO_OLD, MACRO_NEW),),
    "/app/GetImportData.php": ((GUARD_OLD, GUARD_NEW), (DONE_OLD, DONE_NEW),
        (REVIEW_OLD, REVIEW_NEW), (CAMT_REVIEW_OLD, CAMT_REVIEW_NEW),
        (BALANCE_SELECT_OLD, BALANCE_SELECT_NEW), (BALANCE_READ_OLD, BALANCE_READ_ADJUST)),
    "/app/public/html/show-transactions.twig": ((TWIG_OLD, TWIG_NEW),),
    "/app/TransactionsToFireflySender.php": ((SENDER_OLD, SENDER_CROSS_STATE),
        (SENDER_HELPER_OLD, SENDER_CROSS_STATE_HELPER), (POST_OLD, POST_VERIFIED), (SUCCESS_OLD, SUCCESS_NEW)),
    "/app/public/html/done.twig": ((CONFIRM_OLD, CONFIRM_NEW), (BALANCE_TWIG_OLD, BALANCE_TWIG_NATIVE)),
    "/app/RunImportBatched.php": ((BALANCE_BATCH_OLD, BALANCE_BATCH_NATIVE),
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
        (BALANCE_BATCH_OLD, BALANCE_BATCH_ADJUST, BALANCE_BATCH_NATIVE),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_DIAGNOSTIC, BALANCE_BATCH_NATIVE),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_FALLBACK, BALANCE_BATCH_NATIVE),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_LEDGER, BALANCE_BATCH_NATIVE),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_SYNC, BALANCE_BATCH_NATIVE),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_BOOKED, BALANCE_BATCH_NATIVE),
        (BALANCE_BATCH_OLD, BALANCE_BATCH_NATIVE_PREVIOUS, BALANCE_BATCH_NATIVE),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_ADJUST, BALANCE_TWIG_NATIVE),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_LEDGER, BALANCE_TWIG_NATIVE),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_SYNC, BALANCE_TWIG_NATIVE),
        (BALANCE_TWIG_OLD, BALANCE_TWIG_BOOKED, BALANCE_TWIG_NATIVE),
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
    parser.add_argument("--firefly-core", action="store_true", help="Patch the Firefly app instead of FinTS")
    args = parser.parse_args()
    patch_groups = CORE_PATCHES if args.firefly_core else PATCHES
    component = "Firefly core" if args.firefly_core else "FinTS"
    changes = []
    unsupported = False
    with tempfile.TemporaryDirectory() as directory:
        for index, (target, patches) in enumerate(patch_groups.items()):
            path = Path(directory) / str(index)
            remote = f"{args.container}:{target}"
            subprocess.run(["docker", "cp", remote, str(path)], check=True,
                           stdout=subprocess.DEVNULL)
            source = path.read_text(encoding="utf-8")
            patched, status = patch_source(source, patches)
            if status == "unsupported":
                unsupported = True
                print(f"Unsupported {component} source: {target}", file=sys.stderr)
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
