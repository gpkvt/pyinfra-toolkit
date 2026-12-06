<?php
namespace App\StepFunction;

// The importer keeps bank snapshots separate from its permanent booked history.
function PyinfraBankSyncMode(): string
{
    $mode = getenv('PYINFRA_FINTS_BANK_SYNC');
    return in_array($mode, ['booked', 'effective'], true) ? $mode : 'off';
}

final class PyinfraBankException extends \RuntimeException {}

function PyinfraCents($value): int
{
    if (is_float($value)) {
        $rounded = round($value, 2);
        if (!is_finite($value) || abs($value - $rounded) > 0.0000001) {
            throw new PyinfraBankException('Unsupported balance precision');
        }
        $value = number_format($rounded, 2, '.', '');
    }
    if (!preg_match('/^(-?)([0-9]{1,12})(?:\.([0-9]{1,2})0*)?$/D', (string)$value, $parts)) {
        throw new PyinfraBankException('Unsupported balance amount');
    }
    return ($parts[1] === '-' ? -1 : 1) * ((int)$parts[2] * 100 + (int)str_pad($parts[3] ?? '', 2, '0'));
}

function PyinfraMoney(int $cents): string
{
    return ($cents < 0 ? '-' : '') . intdiv(abs($cents), 100) . '.' . sprintf('%02d', abs($cents) % 100);
}

function PyinfraApi(string $url, string $token): callable
{
    return static function (string $method, string $path, ?array $payload = null) use ($url, $token): array {
        $curl = curl_init(rtrim($url, '/') . '/api/v1/' . $path);
        curl_setopt_array($curl, [CURLOPT_CUSTOMREQUEST => $method, CURLOPT_RETURNTRANSFER => true,
            CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . $token, 'Accept: application/json', 'Content-Type: application/json'],
            CURLOPT_CONNECTTIMEOUT => 10, CURLOPT_TIMEOUT => 30, CURLOPT_FOLLOWLOCATION => false]);
        if ($payload !== null) {
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        try {
            $body = curl_exec($curl);
            $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
            if ($body === false || $status < 200 || $status >= 300) {
                throw new PyinfraBankException('Firefly API request failed', $status);
            }
            return $body === '' ? [] : json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } finally {
            curl_close($curl);
        }
    };
}

function PyinfraRows(callable $api, string $path): iterable
{
    for ($page = 1; $page <= 10000; ++$page) {
        $response = $api('GET', $path . (str_contains($path, '?') ? '&' : '?') . 'limit=100&page=' . $page);
        $pages = $response['meta']['pagination']['total_pages'] ?? null;
        if (!is_int($pages) || $pages < 0 || !is_array($response['data'] ?? null)) {
            throw new PyinfraBankException('Invalid Firefly pagination');
        }
        yield from $response['data'];
        if ($page >= $pages) {
            return;
        }
    }
    throw new PyinfraBankException('Firefly pagination limit exceeded');
}

function PyinfraAccount(callable $api, string $id, array $bank): array
{
    $row = $api('GET', 'accounts/' . $id)['data'] ?? [];
    $a = $row['attributes'] ?? [];
    if ((string)($row['id'] ?? '') !== $id || ($a['type'] ?? '') !== 'asset' ||
        ($a['currency_code'] ?? '') !== $bank['currency'] || (int)($a['currency_decimal_places'] ?? -1) !== 2 ||
        str_starts_with($a['notes'] ?? '', 'pyinfra-fints-clearing:v1:')) {
        throw new PyinfraBankException('Selected Firefly account or currency does not match');
    }
    $iban = strtoupper(preg_replace('/\s+/', '', $a['iban'] ?? ''));
    if ($iban !== '' && $iban !== $bank['iban']) {
        throw new PyinfraBankException('Selected Firefly account IBAN does not match');
    }
    $timestamp = $a['current_balance_date'] ?? '';
    if (!is_string($timestamp) ||
        !preg_match('/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/D', $timestamp) ||
        strtotime($timestamp) === false) {
        throw new PyinfraBankException('Missing or invalid Firefly balance timestamp');
    }
    return ['amount' => PyinfraCents($a['current_balance']), 'date' => substr($timestamp, 0, 10),
        'timestamp' => $timestamp, 'opening_balance' => $a['opening_balance'] ?? null,
        'opening_date' => $a['opening_balance_date'] ?? null, 'created_at' => $a['created_at'] ?? null];
}

function PyinfraClearing(callable $api, string $id, string $currency, bool $create): ?string
{
    $name = 'FinTS clearing for account #' . $id;
    $marker = 'pyinfra-fints-clearing:v1:' . $id;
    $matches = [];
    foreach (PyinfraRows($api, 'accounts?type=asset') as $row) {
        $a = $row['attributes'];
        if (($a['name'] ?? '') === $name || ($a['notes'] ?? '') === $marker) {
            $matches[] = $row;
        }
    }
    if (count($matches) === 0 && !$create) {
        return null;
    }
    if (count($matches) === 0) {
        $matches[] = $api('POST', 'accounts', ['name' => $name, 'type' => 'asset', 'account_role' => 'defaultAsset',
            'currency_code' => $currency, 'active' => true, 'include_net_worth' => false, 'notes' => $marker])['data'] ?? [];
    }
    if (count($matches) !== 1) {
        throw new PyinfraBankException('Ambiguous FinTS clearing account');
    }
    $row = $matches[0];
    $a = $row['attributes'] ?? [];
    $clearing = (string)($row['id'] ?? '');
    if (!ctype_digit($clearing) || $clearing === $id || ($a['type'] ?? '') !== 'asset' ||
        ($a['name'] ?? '') !== $name || ($a['notes'] ?? '') !== $marker || ($a['currency_code'] ?? '') !== $currency ||
        ($a['include_net_worth'] ?? null) !== false || ($a['active'] ?? null) !== true || !empty($a['iban'])) {
        throw new PyinfraBankException('FinTS clearing account is not safely identifiable');
    }
    return $clearing;
}

function PyinfraTransfer(string $id, string $clearing, string $currency, string $date, int $amount,
    string $description, string $external, string $notes, string $tag): array
{
    return ['type' => 'transfer', 'date' => $date, 'amount' => PyinfraMoney(abs($amount)), 'currency_code' => $currency,
        'source_id' => $amount > 0 ? $clearing : $id, 'destination_id' => $amount > 0 ? $id : $clearing,
        'description' => $description, 'external_id' => $external, 'notes' => $notes, 'tags' => [$tag], 'reconciled' => false];
}

// Firefly can serialize an explicit timestamp in a different timezone.
function PyinfraMatchesTransactionDate(string $actual, string $expected): bool
{
    if (strlen($expected) === 10) {
        return substr($actual, 0, 10) === $expected;
    }
    $time = strtotime($expected);
    return $time !== false && strtotime($actual) === $time;
}

function PyinfraMatchesTransfer(array $entry, array $expected): bool
{
    foreach (['type', 'currency_code', 'source_id', 'destination_id', 'description', 'external_id', 'notes'] as $key) {
        if ((string)($entry[$key] ?? '') !== (string)$expected[$key]) {
            return false;
        }
    }
    return PyinfraCents($entry['amount'] ?? '') === PyinfraCents($expected['amount']) &&
        PyinfraMatchesTransactionDate($entry['date'] ?? '', $expected['date']) && ($entry['tags'] ?? null) === $expected['tags'] &&
        ($entry['reconciled'] ?? null) === false && empty($entry['category_id']) && empty($entry['budget_id']) &&
        empty($entry['bill_id']) && empty($entry['piggy_bank_id']) && empty($entry['has_attachments']);
}

function PyinfraPostTransfer(callable $api, array $entry): string
{
    $row = $api('POST', 'transactions', ['apply_rules' => false, 'fire_webhooks' => false,
        'error_if_duplicate_hash' => true, 'transactions' => [$entry]])['data'] ?? [];
    $entries = $row['attributes']['transactions'] ?? [];
    if (!ctype_digit((string)($row['id'] ?? '')) || count($entries) !== 1 || !PyinfraMatchesTransfer($entries[0], $entry)) {
        throw new PyinfraBankException('Firefly did not confirm the requested transfer');
    }
    return (string)$row['id'];
}

function PyinfraPendingKey(array $item, int $occurrence): string
{
    return hash('sha256', json_encode($item, JSON_THROW_ON_ERROR)) . ':' . $occurrence;
}

function PyinfraLegacyPendingEntry(string $id, string $clearing, string $currency, array $record): array
{
    $item = $record['item'];
    $key = PyinfraPendingKey($item, $record['occurrence']);
    $description = 'Provisional: ' . mb_substr(trim($item['name'] . ' ' . $item['description']), 0, 180) . ' [' . $record['nonce'] . ']';
    return PyinfraTransfer($id, $clearing, $currency, $record['date'], $item['amount'], $description,
        'pyinfra-fints-pending:v1:' . $id . ':' . $key, json_encode($record, JSON_THROW_ON_ERROR), 'fints-provisional');
}

// Normal provisional transactions use the real counterparty, not the correction account.
function PyinfraPendingEntry(string $id, string $currency, array $record): array
{
    $item = $record['item'];
    $name = mb_substr(trim($item['name']) ?: 'Unknown FinTS counterparty', 0, 255);
    $description = mb_substr(trim($item['description']) ?: $name, 0, 1000);
    $entry = ['type' => $item['amount'] < 0 ? 'withdrawal' : 'deposit', 'date' => $record['date'],
        'amount' => PyinfraMoney(abs($item['amount'])), 'currency_code' => $currency,
        'description' => $description, 'external_id' => 'pyinfra-fints-pending:v1:' . $id . ':' .
            PyinfraPendingKey($item, $record['occurrence']), 'notes' => json_encode($record, JSON_THROW_ON_ERROR),
        'tags' => ['fints-provisional'], 'reconciled' => false];
    if ($item['amount'] < 0) {
        $entry['source_id'] = $id;
        $entry['destination_name'] = $name;
    } else {
        $entry['destination_id'] = $id;
        $entry['source_name'] = $name;
    }
    return $entry;
}

function PyinfraMatchesPending(array $entry, array $expected): bool
{
    foreach (['type', 'currency_code', 'source_id', 'destination_id', 'source_name', 'destination_name',
        'description', 'external_id', 'notes'] as $key) {
        if (isset($expected[$key]) && (string)($entry[$key] ?? '') !== (string)$expected[$key]) {
            return false;
        }
    }
    return ctype_digit((string)($entry['source_id'] ?? '')) && ctype_digit((string)($entry['destination_id'] ?? '')) &&
        (string)$entry['source_id'] !== (string)$entry['destination_id'] &&
        PyinfraCents($entry['amount'] ?? '') === PyinfraCents($expected['amount']) &&
        substr($entry['date'] ?? '', 0, 10) === $expected['date'] && ($entry['tags'] ?? null) === $expected['tags'] &&
        ($entry['reconciled'] ?? null) === false && empty($entry['category_id']) && empty($entry['budget_id']) &&
        empty($entry['bill_id']) && empty($entry['piggy_bank_id']) && empty($entry['has_attachments']);
}

function PyinfraPendingReference(array $item): string
{
    $reference = strtoupper(trim($item['reference'] ?? ''));
    return in_array($reference, ['', 'NOTPROVIDED', 'NOT PROVIDED', 'NONREF', 'N/A', '-'], true) ? '' : $reference;
}

function PyinfraSameBankTransaction(array $a, array $b, bool $requireReference = false): bool
{
    if ($a['amount'] !== $b['amount']) {
        return false;
    }
    $aRef = PyinfraPendingReference($a);
    $bRef = PyinfraPendingReference($b);
    if ($aRef !== '' && $bRef !== '') {
        // An actual bank reference can survive a changed booking date or description.
        return $aRef === $bRef &&
            ($a['counterparty'] === '' || $b['counterparty'] === '' || $a['counterparty'] === $b['counterparty']) &&
            abs(strtotime($a['date']) - strtotime($b['date'])) <= 14 * 86400;
    }
    // Without a usable reference, never infer identity from amount alone.
    return !$requireReference && $a['date'] === $b['date'] && $a['description'] !== '' &&
        $a['description'] === $b['description'] &&
        (($a['counterparty'] !== '' && $a['counterparty'] === $b['counterparty']) ||
            ($a['name'] !== '' && $a['name'] === $b['name']));
}

function PyinfraUniqueBookedMatch(array $item, array $booked, array $candidates, bool $requireReference): bool
{
    $matches = array_values(array_filter($booked, static fn($other) =>
        PyinfraSameBankTransaction($item, $other, $requireReference)));
    return count($matches) === 1 && count(array_filter($candidates, static fn($other) =>
        PyinfraSameBankTransaction($other, $matches[0], $requireReference))) === 1;
}

function PyinfraLivePending(callable $api, array $old): array
{
    $row = $api('GET', 'transactions/' . $old['id'])['data'] ?? [];
    $entries = $row['attributes']['transactions'] ?? [];
    if ((string)($row['id'] ?? '') !== $old['id'] || count($entries) !== 1 ||
        !($old['legacy'] ? PyinfraMatchesTransfer($entries[0], $old['expected']) : PyinfraMatchesPending($entries[0], $old['expected'])) ||
        ($entries[0]['has_attachments'] ?? null) !== false) {
        throw new PyinfraBankException('Provisional transaction changed before update or removal');
    }
    return $entries[0];
}

function PyinfraSyncPending(callable $api, string $id, ?string $clearing, string $currency,
    string $today, array $pending, array &$progress, bool $removeObsolete, array $booked = []): int
{
    $wanted = [];
    $positions = [];
    $counts = [];
    foreach ($pending as $index => $item) {
        // A bank can return a just-booked transaction in both responses. Only a
        // unique real reference is sufficient to suppress a still-reported item.
        if (PyinfraUniqueBookedMatch($item, $booked, $pending, true)) {
            $progress['items'][$index] = 'already booked';
            ++$progress['unchanged'];
            continue;
        }
        $base = PyinfraPendingKey($item, 0);
        $counts[$base] = ($counts[$base] ?? 0) + 1;
        $key = PyinfraPendingKey($item, $counts[$base]);
        $positions[$key] = $index;
        $wanted[$key] = ['item' => $item, 'occurrence' => $counts[$base],
            // Keep the original value date in item/identity, but make the provisional
            // movement count towards Firefly's current balance immediately.
            'date' => min($item['date'], $today), 'nonce' => bin2hex(random_bytes(8))];
    }
    $existing = [];
    $prefix = 'pyinfra-fints-pending:v1:' . $id . ':';
    foreach (PyinfraRows($api, 'accounts/' . $id . '/transactions') as $row) {
        $entries = $row['attributes']['transactions'] ?? [];
        foreach ($entries as $entry) {
            if (!str_starts_with($entry['external_id'] ?? '', $prefix)) {
                if (in_array('fints-provisional', $entry['tags'] ?? [], true)) {
                    throw new PyinfraBankException('Unrecognized provisional transaction; review required');
                }
                continue;
            }
            $key = substr($entry['external_id'], strlen($prefix));
            $record = json_decode($entry['notes'] ?? '', true);
            if (count($entries) !== 1 || isset($existing[$key]) || !ctype_digit((string)($row['id'] ?? '')) ||
                !is_array($record) || !is_array($record['item'] ?? null) || !is_int($record['occurrence'] ?? null) ||
                !is_string($record['nonce'] ?? null) || !preg_match('/^[0-9a-f]{16}$/D', $record['nonce']) ||
                $key !== PyinfraPendingKey($record['item'], $record['occurrence'])) {
                throw new PyinfraBankException('Modified or ambiguous provisional transaction; review required');
            }
            $legacy = ($entry['type'] ?? '') === 'transfer';
            if ($legacy && $clearing === null) {
                throw new PyinfraBankException('Legacy provisional transfer has no verified clearing account');
            }
            $expected = $legacy ? PyinfraLegacyPendingEntry($id, $clearing, $currency, $record) :
                PyinfraPendingEntry($id, $currency, $record);
            if (!($legacy ? PyinfraMatchesTransfer($entry, $expected) : PyinfraMatchesPending($entry, $expected))) {
                throw new PyinfraBankException('Modified or ambiguous provisional transaction; review required');
            }
            $existing[$key] = ['id' => (string)$row['id'], 'expected' => $expected,
                'legacy' => $legacy, 'record' => $record];
        }
    }
    // Keep distinct occurrences; the exact snapshot key is the idempotency key.
    foreach ($wanted as $key => $record) {
        $old = $existing[$key] ?? null;
        $needsDateUpdate = $old !== null && $old['record']['date'] > $today;
        if ($old !== null && !$old['legacy'] && !$needsDateUpdate) {
            $progress['items'][$positions[$key]] = 'already imported';
            ++$progress['unchanged'];
            continue;
        }
        $record = $old['record'] ?? $record;
        $record['date'] = min($record['date'], $today);
        $entry = PyinfraPendingEntry($id, $currency, $record);
        if ($old !== null) {
            // Convert or redate only an unchanged importer-owned entry, in the same journal.
            $live = PyinfraLivePending($api, $old);
            $journal = (string)($live['transaction_journal_id'] ?? '');
            if (!ctype_digit($journal)) {
                throw new PyinfraBankException('Missing provisional journal ID for update');
            }
            // A date-only migration must preserve the existing counterparty and other fields.
            $update = $old['legacy'] ? $entry : ['date' => $entry['date'], 'notes' => $entry['notes']];
            $row = $api('PUT', 'transactions/' . $old['id'], ['apply_rules' => false, 'fire_webhooks' => false,
                'transactions' => [$update + ['transaction_journal_id' => $journal]]])['data'] ?? [];
        } else {
            $row = $api('POST', 'transactions', ['apply_rules' => false, 'fire_webhooks' => false,
                'error_if_duplicate_hash' => true, 'transactions' => [$entry]])['data'] ?? [];
        }
        $entries = $row['attributes']['transactions'] ?? [];
        if (!ctype_digit((string)($row['id'] ?? '')) || ($old !== null && (string)$row['id'] !== $old['id']) ||
            count($entries) !== 1 || !PyinfraMatchesPending($entries[0], $entry)) {
            throw new PyinfraBankException('Firefly did not confirm the requested provisional transaction');
        }
        $progress['items'][$positions[$key]] = $old === null ? 'imported' :
            ($old['legacy'] ? 'converted to normal transaction' : 'future date corrected');
        ++$progress[$old === null ? 'created' : 'unchanged'];
    }
    $obsolete = array_diff_key($existing, $wanted);
    $candidates = array_map(static fn($old) => $old['record']['item'], $existing);
    $retained = 0;
    foreach ($obsolete as $old) {
        // A reported account balance does not prove that the provisional list
        // is complete. Unless explicitly switching to booked-only mode, remove
        // only a uniquely matched, confirmed booked replacement.
        if (!$removeObsolete && !PyinfraUniqueBookedMatch($old['record']['item'], $booked, $candidates, false)) {
            ++$retained;
            continue;
        }
        $group = $old['id'];
        PyinfraLivePending($api, $old);
        $api('DELETE', 'transactions/' . $group);
        try {
            $api('GET', 'transactions/' . $group);
        } catch (\RuntimeException $error) {
            if ($error->getCode() === 404) {
                ++$progress['removed'];
                continue;
            }
            throw $error;
        }
        throw new PyinfraBankException('Provisional transaction removal was not verified');
    }
    return $retained;
}

// Firefly updates the existing opening-balance journal through the account API.
// A zero opening balance is represented by no opening-balance journal.
function PyinfraOpeningBalanceUpdate(array $current, int $delta): array
{
    $old = PyinfraCents($current['opening_balance'] ?? '0');
    $date = $current['opening_date'];
    if ($date === null && $old !== 0) {
        throw new PyinfraBankException('Existing opening balance date is missing');
    }
    if ($date === null) {
        // For an account without an opening entry use its creation date, not
        // a future bank value date. If unavailable, use Firefly's current date.
        $created = $current['created_at'];
        $date = is_string($created) && strtotime($created) !== false &&
            strtotime($created) <= strtotime($current['timestamp']) ? $created : $current['timestamp'];
    }
    if (!is_string($date) || strtotime($date) === false || strtotime($date) > strtotime($current['timestamp'])) {
        throw new PyinfraBankException('Opening balance date is invalid or in the future');
    }
    $new = $old + $delta;
    $payload = $new === 0 ? ['opening_balance' => null, 'opening_balance_date' => null] :
        ['opening_balance' => PyinfraMoney($new), 'opening_balance_date' => $date];
    return ['before' => $old, 'after' => $new, 'date' => $new === 0 ? null : $date, 'payload' => $payload];
}

function PyinfraSyncBalance(callable $api, string $id, array $bank, ?array $pending, string $mode, bool $importOk, array $booked = []): array
{
    $result = ['status' => 'not synchronized', 'target' => null, 'before' => null, 'after' => null, 'opening_balance_before' => null, 'opening_balance_after' => null, 'opening_balance_date' => null,
        'opening_balance_changed' => false, 'provisional' => null,
        'target_source' => null, 'adjustment' => null, 'balance_date' => null, 'warnings' => []];
    $stage = 'validate snapshot';
    try {
        // Transaction outcomes are independent of the authoritative bank balance.
        if (!$importOk) {
            $result['warnings'][] = 'Booked transaction import reported failures; review the import results separately.';
        }
        if (!ctype_digit($id)) {
            throw new PyinfraBankException('Invalid selected Firefly account ID');
        }
        if (!is_string($bank['iban'] ?? null)) {
            throw new PyinfraBankException('Bank account identity is missing or invalid');
        }
        if (($bank['currency'] ?? null) !== 'EUR') {
            throw new PyinfraBankException('Unsupported bank balance currency (EUR required)');
        }
        if (!in_array($mode, ['booked', 'effective'], true)) {
            throw new PyinfraBankException('Unsupported balance synchronization mode');
        }
        // ING supplies the final account balance in the provisional net field.
        // Effective mode opts into using that value directly, not booked + pending.
        // Booked mode retains its explicit booked-balance semantics.
        $target = $bank[$mode === 'effective' ? 'pending' : 'booked'] ?? null;
        $result['target_source'] = $mode === 'effective' ? 'bank provisional net amount' : 'bank booked balance';
        $wantedPending = $mode === 'effective' ? $pending : [];
        $removeObsolete = $mode === 'booked' && $importOk;
        if ($mode === 'effective' && $pending === null) {
            $result['warnings'][] = 'Provisional data unavailable; existing unmatched provisional transactions retained.';
        }
        if (is_int($target)) {
            $result['target'] = PyinfraMoney($target);
        }
        $stage = 'read selected account';
        $before = PyinfraAccount($api, $id, $bank);
        $clearing = null;
        // Finish the provisional import attempt before measuring the balance to correct.
        if ($wantedPending !== null || $booked !== []) {
            $wantedPending = $wantedPending ?? [];
            $result['provisional'] = ['created' => 0, 'unchanged' => 0, 'removed' => 0,
                'items' => array_fill(0, count($wantedPending), 'not confirmed')];
            try {
                $clearing = PyinfraClearing($api, $id, $bank['currency'], false);
                $retained = PyinfraSyncPending($api, $id, $clearing, $bank['currency'], $before['date'], $wantedPending,
                    $result['provisional'], $removeObsolete, $booked);
                if ($retained > 0) {
                    $result['warnings'][] = $retained . ' unmatched provisional transactions retained; no confirmed booked replacement.';
                }
            } catch (\Throwable $error) {
                $result['warnings'][] = 'Provisional import incomplete: ' .
                    ($error instanceof PyinfraBankException ? $error->getMessage() : 'unexpected error') .
                    ($error->getCode() >= 400 && $error->getCode() <= 599 ? ' (HTTP ' . $error->getCode() . ')' : '') .
                    '; review provisional results separately.';
            }
        }
        // All booked and provisional submissions are finished. Read the actual
        // account balance and opening balance together, and update only the latter.
        $stage = 'read balance after all transaction imports';
        $current = PyinfraAccount($api, $id, $bank);
        $result['before'] = PyinfraMoney($current['amount']);
        if (!is_int($target)) {
            $result['after'] = $result['before'];
            $stage = 'select bank balance';
            throw new PyinfraBankException($mode === 'effective' ?
                'Bank provisional net amount unavailable; opening balance unchanged' :
                'Bank booked balance unavailable; opening balance unchanged');
        }
        $delta = $target - $current['amount'];
        $result['adjustment'] = PyinfraMoney($delta);
        $result['balance_date'] = $current['timestamp'];
        $change = null;
        if ($delta !== 0) {
            $stage = 'prepare opening balance update';
            $change = PyinfraOpeningBalanceUpdate($current, $delta);
            $result['opening_balance_before'] = PyinfraMoney($change['before']);
            $result['opening_balance_after'] = PyinfraMoney($change['after']);
            $result['opening_balance_date'] = $change['date'];
            $stage = 'update opening balance';
            $api('PUT', 'accounts/' . $id, $change['payload']);
        }
        $stage = 'verify resulting balance';
        $after = PyinfraAccount($api, $id, $bank);
        $result['after'] = PyinfraMoney($after['amount']);
        if ($after['amount'] !== $target) {
            throw new PyinfraBankException('Firefly balance does not equal bank target');
        }
        if ($change !== null) {
            if (PyinfraCents($after['opening_balance'] ?? '0') !== $change['after'] ||
                ($change['date'] !== null && (!is_string($after['opening_date']) ||
                    !PyinfraMatchesTransactionDate($after['opening_date'], $change['date']))) ||
                ($change['date'] === null && $after['opening_date'] !== null)) {
                throw new PyinfraBankException('Firefly did not confirm the requested opening balance');
            }
            $result['opening_balance_changed'] = true;
        }
        $result['status'] = $delta === 0 ? 'verified; no balance correction needed' : 'verified; balance corrected';
    } catch (\Throwable $error) {
        $result['status'] = 'failed: ' . $stage . ($error instanceof PyinfraBankException ? ': ' . $error->getMessage() : '') .
            ($error->getCode() >= 400 && $error->getCode() <= 599 ? ' (HTTP ' . $error->getCode() . ')' : '') . '; review before retrying';
    }
    return $result;
}

// Firefly reports duplicates as either validation errors or an HTTP exception.
function PyinfraDuplicateReference(array $errors): ?string
{
    $id = null;
    foreach ($errors as $error) {
        if (!is_string($error) || !preg_match('/^(?:Internal exception: )?Duplicate of transaction #([1-9][0-9]*)\.$/D', trim($error), $match) ||
            ($id !== null && $id !== $match[1])) {
            return null;
        }
        $id = $match[1];
    }
    return $id;
}

function PyinfraDuplicateHttpErrors(string $message): array
{
    if (!preg_match('/^Status code is (?:422|500): (.*)$/sD', $message, $match)) {
        return [];
    }
    $body = json_decode($match[1], true);
    if (!is_array($body)) {
        return [];
    }
    $errors = [];
    if (isset($body['errors'])) {
        if (!is_array($body['errors'])) {
            return [];
        }
        foreach ($body['errors'] as $fieldErrors) {
            if (!is_array($fieldErrors)) {
                return [];
            }
            $errors = array_merge($errors, $fieldErrors);
        }
    }
    $summary = $body['message'] ?? null;
    if ($errors === []) {
        return is_string($summary) ? [$summary] : [];
    }
    // A Laravel summary may repeat the first validation error. Do not ignore a conflicting duplicate reference.
    if (is_string($summary) && PyinfraDuplicateReference([$summary]) !== null) {
        $errors[] = $summary;
    }
    return $errors;
}

function PyinfraVerifiedDuplicate(callable $api, array $errors, array $expected): bool
{
    $id = PyinfraDuplicateReference($errors);
    if ($id === null) {
        return false;
    }
    try {
        $row = $api('GET', 'transactions/' . $id)['data'] ?? [];
        $entries = $row['attributes']['transactions'] ?? [];
        if ((string)($row['id'] ?? '') !== $id || !is_array($entries) || $entries === []) {
            return false;
        }
        // Firefly already matched the original import hash. Verify the actual financial
        // effect, not mutable counterparty names, IBAN metadata or SEPA descriptions.
        $source = (string)($expected['source_id'] ?? '');
        $destination = (string)($expected['destination_id'] ?? '');
        if ($source === '' && $destination === '') {
            return false;
        }
        $sum = 0;
        foreach ($entries as $entry) {
            if (!in_array($entry['type'] ?? '', ['withdrawal', 'deposit', 'transfer'], true) ||
                ($source !== '' && (string)($entry['source_id'] ?? '') !== $source) ||
                ($destination !== '' && (string)($entry['destination_id'] ?? '') !== $destination) ||
                ($entry['currency_code'] ?? '') !== ($expected['currency_code'] ?? 'EUR') ||
                substr($entry['date'] ?? '', 0, 10) !== $expected['date'] ||
                str_starts_with($entry['external_id'] ?? '', 'pyinfra-fints-')) {
                return false;
            }
            $amount = PyinfraCents($entry['amount'] ?? '');
            if ($amount <= 0) {
                return false;
            }
            $sum += $amount;
        }
        return $sum === PyinfraCents($expected['amount']);
    } catch (\Throwable $error) {
        return false;
    }
}

function PyinfraRecordBookedOutcome(string $outcome, $transaction): void
{
    global $session;
    $counts = $session->get('pyinfra_booked_counts', ['created' => 0, 'duplicates' => 0]);
    ++$counts[$outcome];
    $session->set('pyinfra_booked_counts', $counts);
    try {
        $booked = $session->get('pyinfra_confirmed_booked', []);
        $booked[] = PyinfraBankItem($transaction);
        $session->set('pyinfra_confirmed_booked', $booked);
    } catch (\Throwable $error) {
        // The booked import is confirmed even if matching metadata is unavailable.
    }
}

function PyinfraBookedFailure(array $errors, int $status = 0): string
{
    $id = PyinfraDuplicateReference($errors);
    if ($id !== null) {
        return 'Firefly reported duplicate #' . $id . ', but the live transaction could not be verified against the imported amount, date, currency and account.';
    }
    return 'Firefly did not confirm the transaction' . ($status >= 400 && $status <= 599 ? ' (HTTP ' . $status . ')' : '') .
        '; not treated as a duplicate.';
}

function PyinfraBankItem($transaction): array
{
    $direction = $transaction->getCreditDebit();
    $date = $transaction->getValutaDate();
    $amount = PyinfraCents($transaction->getAmount());
    if (!in_array($direction, ['credit', 'debit'], true) || !$date instanceof \DateTimeInterface || $amount <= 0) {
        throw new PyinfraBankException('Invalid provisional transaction');
    }
    return ['date' => $date->format('Y-m-d'), 'amount' => $direction === 'debit' ? -$amount : $amount,
        'name' => $transaction->getName(), 'description' => $transaction->getMainDescription() ?: ($transaction->getBookingText() ?: $transaction->getDescription1()),
        'reference' => $transaction->getEndToEndID(), 'counterparty' => $transaction->getAccountNumber()];
}

function PyinfraPendingSnapshot($action, string $format): ?array
{
    try {
        if ($format === 'mt940') {
            $statement = $action->getPyinfraPendingStatement();
            if ($statement === null) {
                return null;
            }
            $transactions = \App\StatementOfAccountHelper::get_all_transactions($statement);
        } else {
            $xml = $action->getPyinfraPendingXML();
            if ($xml === null) {
                return null;
            }
            $transactions = [];
            foreach ($xml as $document) {
                $transactions = array_merge($transactions, \App\StatementOfAccountHelper::parse_camt_xml($document, true));
            }
        }
        $pending = [];
        foreach ($transactions as $transaction) {
            $pending[] = PyinfraBankItem($transaction);
        }
        return $pending;
    } catch (\Throwable $error) {
        return null;
    }
}

function PyinfraReadBankBalance($action, $account): array
{
    $matches = array_values(array_filter($action->getBalances(), static function ($balance) use ($account) {
        $info = $balance->getAccountInfo();
        $number = $info->getAccountNumber();
        return $number !== '' && ($number === $account->getIban() ||
            ($number === $account->getAccountNumber() && $info->getBankIdentifier() === $account->getBlz()));
    }));
    if (count($matches) !== 1) {
        throw new PyinfraBankException('Bank did not return exactly one balance for the selected account');
    }
    $balance = $matches[0];
    $booked = $balance->getGebuchterSaldo();
    $currency = $booked->getCurrency();
    $pending = $balance->getSaldoDerVorgemerktenUmsaetze();
    $available = $balance->getVerfuegbarerBetrag();
    return ['iban' => strtoupper(preg_replace('/\s+/', '', $account->getIban() ?? '')),
        'currency' => $currency, 'captured_at' => time(), 'timestamp' => $booked->getTimestamp()->format('Y-m-d H:i:s'),
        'booked' => PyinfraCents($booked->getAmount()),
        'pending' => $pending !== null && $pending->getCurrency() === $currency ? PyinfraCents($pending->getAmount()) : null,
        'available' => $available !== null && $available->waehrung === $currency ? PyinfraCents($available->wert) : null];
}

function PyinfraSnapshotView(): array
{
    global $session;
    $bank = $session->get('pyinfra_bank_snapshot');
    $pending = $session->get('pyinfra_provisional_snapshot');
    if ($bank !== null) {
        foreach (['booked', 'pending', 'available'] as $key) {
            $bank[$key] = ($bank[$key] ?? null) === null ? null : PyinfraMoney($bank[$key]);
        }
        unset($bank['iban']);
    }
    if ($pending !== null) {
        foreach ($pending as &$item) {
            $item['amount'] = PyinfraMoney($item['amount']);
        }
        unset($item);
    }
    return ['bank' => $bank, 'pending' => $pending, 'mode' => PyinfraBankSyncMode(),
        'balance_error' => $session->get('pyinfra_bank_balance_error')];
}

function PyinfraFinishStatement($currentStep)
{
    global $session, $twig, $fin_ts, $accounts, $request, $automate_without_js;
    if ($session->get('pyinfra_statement_closed', false)) {
        echo $twig->render('error.twig', ['error_header' => 'Statement already retrieved',
            'error_message' => 'Use the existing review page or start a fresh import.']);
        return \App\Step::DONE;
    }
    try {
        $index = $session->get('pyinfra_bank_account_index');
        if (!is_int($index) || !isset($accounts[$index])) {
            throw new PyinfraBankException('Selected bank account is missing');
        }
        $account = $accounts[$index];
        $handler = new \App\TanHandler(static function () use ($fin_ts, $account) {
            $action = \Fhp\Action\GetBalance::create($account);
            $fin_ts->execute($action);
            return $action;
        }, 'pyinfra-balance', $session, $twig, $fin_ts, $currentStep, $request);
        if ($handler->needs_tan()) {
            $handler->pose_and_render_tan_challenge();
            $session->set('persistedFints', $fin_ts->persist());
            return \App\Step::DONE;
        }
        $session->set('pyinfra_bank_snapshot', PyinfraReadBankBalance($handler->get_finished_action(), $account));
    } catch (\Throwable $error) {
        $session->set('pyinfra_bank_snapshot', null);
        $session->set('pyinfra_bank_balance_error', $error instanceof PyinfraBankException ? $error->getMessage() : 'Bank balance inquiry failed');
    }
    $fin_ts->close();
    $session->set('persistedFints', $fin_ts->persist());
    $session->set('pyinfra_statement_closed', true);
    if ($automate_without_js) {
        return \App\Step::STEP5_RUN_IMPORT_BATCHED;
    }
    echo $twig->render('show-transactions.twig', ['transactions' => unserialize($session->get('transactions_to_import')),
        'next_step' => \App\Step::STEP5_RUN_IMPORT_BATCHED, 'skip_transaction_review' => $session->get('skip_transaction_review'),
        'bank_snapshot' => PyinfraSnapshotView()]);
    return \App\Step::DONE;
}

function PyinfraFinishImport(array $messages): ?array
{
    global $session;
    $mode = PyinfraBankSyncMode();
    if ($mode === 'off') {
        return null;
    }
    $view = PyinfraSnapshotView();
    $view['booked_counts'] = $session->get('pyinfra_booked_counts', ['created' => 0, 'duplicates' => 0]);
    $view['booked_counts']['failed'] = $messages === ['No transactions to import.'] ? 0 : count($messages);
    $bank = $session->get('pyinfra_bank_snapshot');
    if ($bank === null) {
        $view['sync'] = ['status' => 'not synchronized: bank balance unavailable'];
        return $view;
    }
    $url = $session->get('firefly_url');
    $id = (string)$session->get('firefly_account');
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-' . hash('sha256', $url . '|' . $id) . '.lock', 'c');
    if ($lock === false || !flock($lock, LOCK_EX | LOCK_NB)) {
        if (is_resource($lock)) {
            fclose($lock);
        }
        $view['sync'] = ['status' => 'not synchronized: another balance synchronization is running'];
        return $view;
    }
    try {
        $view['sync'] = PyinfraSyncBalance(PyinfraApi($url, $session->get('firefly_access_token')), $id, $bank,
            $session->get('pyinfra_provisional_snapshot'), $mode, $messages === [] || $messages === ['No transactions to import.'],
            $session->get('pyinfra_confirmed_booked', []));
        return $view;
    } finally {
        flock($lock, LOCK_UN);
        fclose($lock);
    }
}
