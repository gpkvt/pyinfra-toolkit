<?php
function PyinfraReconciliationBalance(callable $api, string $id, string $currency): array
{
    $account = $api('GET', 'accounts/' . $id);
    $attrs = $account['data']['attributes'] ?? [];
    $date = substr($attrs['current_balance_date'] ?? '', 0, 10);
    if ((string)($account['data']['id'] ?? '') !== $id ||
        ($attrs['type'] ?? '') !== 'asset' ||
        ($attrs['currency_code'] ?? '') !== $currency ||
        !is_numeric($attrs['current_balance'] ?? null) ||
        !preg_match('/^\d{4}-\d{2}-\d{2}$/D', $date)) {
        throw new \RuntimeException('Cannot verify current Firefly asset balance');
    }
    return [(int)round((float)$attrs['current_balance'] * 100), $date];
}

function PyinfraLegacyAdjustment(callable $api, string $id, string $currency, string $date): ?string
{
    $external = 'pyinfra-fints-balance-adjustment:' . $id;
    $label = 'FinTS balance adjustment';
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
                $sign = (($entry['type'] ?? '') === 'deposit' && (string)($entry['destination_id'] ?? '') === $id &&
                    ($entry['source_name'] ?? '') === $label) ? 1 :
                    ((($entry['type'] ?? '') === 'withdrawal' && (string)($entry['source_id'] ?? '') === $id &&
                    ($entry['destination_name'] ?? '') === $label) ? -1 : 0);
                if (count($splits) !== 1 || ($entry['tags'] ?? []) !== ['fints-balance-adjustment'] ||
                    ($entry['description'] ?? '') !== $label ||
                    ($entry['currency_code'] ?? '') !== $currency ||
                    !is_numeric($entry['amount'] ?? null) || $entry['amount'] <= 0 ||
                    !ctype_digit((string)($group['id'] ?? '')) ||
                    !ctype_digit((string)($entry['transaction_journal_id'] ?? '')) ||
                    $sign === 0 || !empty($entry['has_attachments']) || !empty($entry['reconciled']) ||
                    !empty($entry['notes']) || !empty($entry['budget_id']) ||
                    !empty($entry['category_id']) || !empty($entry['bill_id']) ||
                    !isset($entry['date']) || substr($entry['date'], 0, 10) > $date) {
                    throw new \RuntimeException('Legacy adjustment is not an unmodified owned transaction');
                }
                $matches[] = (string)$group['id'];
            }
        }
        if ($page >= (int)$total) {
            break;
        }
    }
    if (count($matches) > 1) {
        throw new \RuntimeException('Multiple owned adjustments require review');
    }
    return $matches[0] ?? null;
}

function PyinfraVerifyLegacyRemoval(callable $api, string $legacyId): void
{
    try {
        $api('GET', 'transactions/' . $legacyId);
    } catch (\RuntimeException $error) {
        if ($error->getCode() === 404) {
            return;
        }
        throw $error;
    }
    throw new \RuntimeException('Legacy adjustment is still present');
}

function PyinfraAdjustBalance(array $snapshot, string $id, array $importMessages, ?callable $api = null): array
{
    $api = $api ?? static fn($method, $path, $payload = null) => PyinfraAdjustmentApi($method, $path, $payload);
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
    $lock = fopen(sys_get_temp_dir() . '/pyinfra-fints-adjust-' . hash('sha256', $id) . '.lock', 'c');
    if ($lock === false) {
        $snapshot['adjustment_status'] = 'skipped: cannot acquire lock';
        error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
        return $snapshot;
    }
    $stage = 'account lookup';
    $changed = false;
    try {
        if (!flock($lock, LOCK_EX | LOCK_NB)) {
            $snapshot['adjustment_status'] = 'skipped: another adjustment is running';
            error_log('[pyinfra-fints] Balance adjustment: ' . $snapshot['adjustment_status']);
            return $snapshot;
        }
        [$current, $date] = PyinfraReconciliationBalance($api, $id, $snapshot['currency']);
        $snapshot['adjustment_before'] = $current / 100;
        $stage = 'legacy adjustment lookup';
        $legacy = PyinfraLegacyAdjustment($api, $id, $snapshot['currency'], $date);
        $stage = 'recheck balance before writing';
        if (PyinfraReconciliationBalance($api, $id, $snapshot['currency']) !== [$current, $date]) {
            throw new \RuntimeException('Balance changed during reconciliation');
        }
        if ($legacy !== null) {
            $stage = 'remove owned legacy adjustment';
            $api('DELETE', 'transactions/' . $legacy);
            $stage = 'verify legacy adjustment absence';
            PyinfraVerifyLegacyRemoval($api, $legacy);
            $snapshot['legacy_adjustment_removed'] = $legacy;
            $changed = true;
            // Verify deletion independently of the reported balance change. The
            // current balance can differ from the inferred pre-delete balance.
            $stage = 'read stable balance after legacy removal';
            [$current, $date] = PyinfraReconciliationBalance($api, $id, $snapshot['currency']);
            if (PyinfraReconciliationBalance($api, $id, $snapshot['currency']) !== [$current, $date]) {
                throw new \RuntimeException('Balance changed after removing legacy adjustment');
            }
            $snapshot['firefly'] = $current / 100;
            $snapshot['booked_difference'] = ($current - $target) / 100;
            $snapshot['available_difference'] = ($snapshot['available'] ?? null) !== null
                ? $snapshot['firefly'] - $snapshot['available'] : null;
            $snapshot['adjustment_difference'] = ($current - $target) / 100;
        }
        $difference = $target - $current;
        $snapshot['adjustment_amount'] = $difference / 100;
        $snapshot['adjustment_id'] = null;
        if ($difference !== 0) {
            // The public API creates the opposite reconciliation account itself.
            // Reconciled journals are immutable; record only the outstanding delta.
            $stage = 'create reconciliation';
            $entry = [
                'type' => 'reconciliation', 'reconciled' => true,
                'date' => $date, 'amount' => number_format(abs($difference) / 100, 2, '.', ''),
                'currency_code' => $snapshot['currency'], 'description' => 'FinTS balance reconciliation',
                'external_id' => 'pyinfra-fints-reconciliation:' . $id . ':' . bin2hex(random_bytes(16)),
                'tags' => ['fints-balance-reconciliation'],
            ];
            $entry[$difference > 0 ? 'destination_id' : 'source_id'] = $id;
            $response = $api('POST', 'transactions', [
                'apply_rules' => false, 'fire_webhooks' => false,
                'error_if_duplicate_hash' => true, 'transactions' => [$entry],
            ]);
            $writtenId = (string)($response['data']['id'] ?? '');
            $splits = $response['data']['attributes']['transactions'] ?? [];
            $stored = $splits[0] ?? [];
            $accountSide = $difference > 0 ? 'destination' : 'source';
            $otherSide = $difference > 0 ? 'source' : 'destination';
            if (!ctype_digit($writtenId) || count($splits) !== 1 ||
                ($stored['type'] ?? '') !== 'reconciliation' || ($stored['reconciled'] ?? false) !== true ||
                ($stored['external_id'] ?? '') !== $entry['external_id'] ||
                ($stored['currency_code'] ?? '') !== $snapshot['currency'] ||
                (string)($stored[$accountSide . '_id'] ?? '') !== $id ||
                ($stored[$otherSide . '_type'] ?? '') !== 'Reconciliation account' ||
                !is_numeric($stored['amount'] ?? null) ||
                (int)round((float)$stored['amount'] * 100) !== abs($difference)) {
                throw new \RuntimeException('Cannot verify native reconciliation transaction');
            }
            $snapshot['adjustment_id'] = $writtenId;
            $changed = true;
        }
        $stage = 'verify balance';
        [$verified, $verifiedDate] = PyinfraReconciliationBalance($api, $id, $snapshot['currency']);
        $snapshot['firefly'] = $verified / 100;
        $snapshot['booked_difference'] = ($verified - $target) / 100;
        $snapshot['available_difference'] = ($snapshot['available'] ?? null) !== null
            ? $snapshot['firefly'] - $snapshot['available'] : null;
        $snapshot['adjustment_difference'] = ($verified - $target) / 100;
        $snapshot['adjustment_status'] = $verified === $target && $verifiedDate === $date
            ? ($changed ? 'updated; verified' : 'unchanged; verified')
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
