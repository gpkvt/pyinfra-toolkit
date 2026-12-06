<?php
namespace App\StepFunction;
require $argv[1];

final class FakeLedger
{
    public int $base = 90000;
    public array $entries = [];
    public int $writes = 0;
    public bool $failWrite = false;
    public bool $ignoreWrite = false;
    public bool $wrongType = false;
    public bool $changeDuringLookup = false;
    public string $accountType = 'asset';
    private int $nextId = 100;

    public function balance(): int
    {
        $balance = $this->base;
        foreach ($this->entries as $entry) {
            $sign = (string)($entry['destination_id'] ?? '') === '77' ? 1 : -1;
            $balance += $sign * (int)round((float)$entry['amount'] * 100);
        }
        return $balance;
    }

    public function __invoke($method, $path, $payload = null): array
    {
        if ($method === 'GET' && $path === 'accounts/77') {
            return ['data' => ['id' => '77', 'attributes' => ['type' => $this->accountType,
                'currency_code' => 'EUR', 'current_balance' => number_format($this->balance() / 100, 2, '.', ''),
                'current_balance_date' => '2026-12-05T23:59:59+01:00']]];
        }
        if ($method === 'GET' && $path === 'accounts/77/transactions?limit=100&page=1') {
            if ($this->changeDuringLookup) {
                ++$this->base;
            }
            $data = [];
            foreach ($this->entries as $id => $entry) {
                $data[] = ['id' => (string)$id, 'attributes' => ['transactions' => [$entry]]];
            }
            return ['data' => $data, 'meta' => ['pagination' => ['total_pages' => 1]]];
        }
        if ($method === 'DELETE' && $path === 'transactions/88' && isset($this->entries[88])) {
            ++$this->writes;
            unset($this->entries[88]);
            return [];
        }
        if ($method === 'POST' && $path === 'transactions') {
            if ($this->failWrite) {
                throw new \RuntimeException('synthetic private data', 422);
            }
            $entry = $payload['transactions'][0];
            $incoming = isset($entry['destination_id']);
            if ($payload['apply_rules'] !== false || $payload['fire_webhooks'] !== false ||
                $payload['error_if_duplicate_hash'] !== true || $entry['type'] !== 'reconciliation' ||
                $entry['reconciled'] !== true || $entry['tags'] !== ['fints-balance-reconciliation'] ||
                !preg_match('/^pyinfra-fints-reconciliation:77:[0-9a-f]{32}$/D', $entry['external_id']) ||
                $entry['date'] !== '2026-12-05' || isset($entry['source_name'], $entry['destination_name']) ||
                isset($entry['source_name']) || isset($entry['destination_name']) ||
                ($incoming && ($entry['destination_id'] !== '77' || isset($entry['source_id']))) ||
                (!$incoming && ($entry['source_id'] !== '77' || isset($entry['destination_id'])))) {
                throw new \LogicException('Invalid native reconciliation payload');
            }
            // Mirror Firefly's factory: it supplies the omitted reconciliation account.
            $entry += $incoming ? ['source_id' => '9', 'source_type' => 'Reconciliation account',
                'destination_type' => 'Asset account'] : ['destination_id' => '9',
                'destination_type' => 'Reconciliation account', 'source_type' => 'Asset account'];
            $id = $this->nextId++;
            $entry['transaction_journal_id'] = (string)($id + 1000);
            ++$this->writes;
            if (!$this->ignoreWrite) {
                $this->entries[$id] = $entry;
            }
            if ($this->wrongType) {
                $entry['type'] = 'deposit';
            }
            return ['data' => ['id' => (string)$id, 'attributes' => ['transactions' => [$entry]]]];
        }
        throw new \LogicException('Unexpected API request: ' . $method . ' ' . $path);
    }
}

function check(bool $condition, string $reason): void
{
    if (!$condition) {
        throw new \RuntimeException($reason);
    }
}

putenv('PYINFRA_FINTS_IMPORT_PENDING=1');
$snapshot = ['currency' => 'EUR', 'booked' => 1000, 'pending' => -100,
    'retrieved_at' => time(), 'available' => null];
$duplicate = [['messages' => ['Duplicate of transaction #123.']]];
$ledger = new FakeLedger();
$result = PyinfraAdjustBalance($snapshot, '77', $duplicate, $ledger);
check($result['adjustment_status'] === 'updated; verified' && $ledger->balance() === 100000 &&
    $result['adjustment_id'] === '100' && $ledger->writes === 1 &&
    $ledger->entries[100]['amount'] === '100.00', 'native credit despite duplicate');
$original = $ledger->entries[100];
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'unchanged; verified' && $ledger->writes === 1, 'repeat no-op');
$result = PyinfraAdjustBalance(array_replace($snapshot, ['pending' => 300]), '77', [], $ledger);
check($result['adjustment_status'] === 'unchanged; verified' && $ledger->balance() === 100000 &&
    $ledger->writes === 1, 'changed pending balance is informational');
putenv('PYINFRA_FINTS_IMPORT_PENDING=0');
$result = PyinfraAdjustBalance(array_replace($snapshot, ['pending' => null]), '77', [], $ledger);
check($result['adjustment_status'] === 'unchanged; verified' && $ledger->writes === 1, 'pending flag ignored');
putenv('PYINFRA_FINTS_IMPORT_PENDING=1');
$ledger->base = 95000;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'updated; verified' && $ledger->balance() === 100000 &&
    $ledger->entries[101]['source_id'] === '77' && $ledger->entries[101]['amount'] === '50.00' &&
    $ledger->entries[100] === $original && $ledger->writes === 2, 'native debit preserves history');
$ledger->base = 85000;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'updated; verified' && $ledger->balance() === 100000 &&
    $ledger->entries[102]['amount'] === '100.00' && $ledger->entries[102]['external_id'] !== $original['external_id'],
    'legitimate repeated correction receives a distinct identity');
$legacy = ['type' => 'deposit', 'date' => '2026-12-05', 'amount' => '100.00', 'currency_code' => 'EUR',
    'description' => 'FinTS balance adjustment', 'source_name' => 'FinTS balance adjustment',
    'destination_id' => '77', 'external_id' => 'pyinfra-fints-balance-adjustment:77',
    'tags' => ['fints-balance-adjustment'], 'transaction_journal_id' => '99'];
$ledger = new FakeLedger();
$ledger->entries[88] = $legacy;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'updated; verified' && $ledger->balance() === 100000 &&
    !isset($ledger->entries[88]) && $result['legacy_adjustment_removed'] === '88' &&
    $ledger->entries[100]['type'] === 'reconciliation' && $ledger->writes === 2, 'migrate legacy without double count');
$ledger = new FakeLedger();
$ledger->entries[88] = $legacy + ['notes' => 'manual note'];
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check(str_starts_with($result['adjustment_status'], 'failed: legacy adjustment lookup') &&
    $ledger->writes === 0 && isset($ledger->entries[88]), 'modified legacy protected');
$ledger = new FakeLedger();
$ledger->entries[88] = $legacy;
$ledger->failWrite = true;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'failed: create reconciliation (HTTP 422); review before retrying' &&
    $result['legacy_adjustment_removed'] === '88' && $ledger->balance() === 90000, 'migration failure is explicit');
$ledger->failWrite = false;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'updated; verified' && $ledger->balance() === 100000, 'migration retry converges');
$ledger = new FakeLedger();
$result = PyinfraAdjustBalance($snapshot, '77', [['messages' => ['Firefly request failed. Check whether stored.']]], $ledger);
check($result['adjustment_status'] === 'skipped: import write status uncertain' && $ledger->writes === 0, 'uncertain write');
$result = PyinfraAdjustBalance(array_replace($snapshot, ['retrieved_at' => time() - 901]), '77', [], $ledger);
check($result['adjustment_status'] === 'skipped: bank snapshot expired' && $ledger->writes === 0, 'expired snapshot');
$ledger->accountType = 'expense';
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check(str_starts_with($result['adjustment_status'], 'failed: account lookup') && $ledger->writes === 0, 'wrong account type');
$ledger->accountType = 'asset';
$ledger->changeDuringLookup = true;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check(str_starts_with($result['adjustment_status'], 'failed: recheck balance') && $ledger->writes === 0, 'concurrent balance change');
$ledger->changeDuringLookup = false;
$ledger->ignoreWrite = true;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'verification mismatch; review required', 'false API success detected');
$ledger->ignoreWrite = false;
$ledger->wrongType = true;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check(str_starts_with($result['adjustment_status'], 'failed: create reconciliation'), 'wrong response type not accepted');
