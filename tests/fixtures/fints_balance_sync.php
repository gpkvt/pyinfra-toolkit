<?php
namespace App\StepFunction;
require $argv[1];

final class FakeLedger
{
    public int $base = 90000;
    public ?array $adjustment = null;
    public int $writes = 0;
    public bool $failWrite = false;
    public bool $ignoreWrite = false;

    public function balance(): int
    {
        if ($this->adjustment === null) {
            return $this->base;
        }
        return $this->base + ($this->adjustment['type'] === 'deposit' ? 1 : -1) *
            (int)round((float)$this->adjustment['amount'] * 100);
    }

    public function __invoke($method, $path, $payload = null): array
    {
        if ($method === 'GET' && $path === 'accounts/77') {
            return ['data' => ['id' => '77', 'attributes' => ['currency_code' => 'EUR',
                'current_balance' => number_format($this->balance() / 100, 2, '.', ''),
                'current_balance_date' => '2026-12-05T23:59:59+01:00']]];
        }
        if ($method === 'GET' && $path === 'accounts/77/transactions?limit=100&page=1') {
            $data = $this->adjustment === null ? [] : [['id' => '88',
                'attributes' => ['transactions' => [$this->adjustment]]]];
            return ['data' => $data, 'meta' => ['pagination' => ['total_pages' => 1]]];
        }
        if ($method === 'DELETE' && $path === 'transactions/88' && $this->adjustment !== null) {
            ++$this->writes;
            $this->adjustment = null;
            return [];
        }
        if (($method === 'POST' && $path === 'transactions' && $this->adjustment === null) ||
            ($method === 'PUT' && $path === 'transactions/88' && $this->adjustment !== null)) {
            if ($this->failWrite) {
                throw new \RuntimeException('synthetic private data', 422);
            }
            $entry = $payload['transactions'][0];
            if ($payload['apply_rules'] !== false || $payload['fire_webhooks'] !== false ||
                $entry['external_id'] !== 'pyinfra-fints-balance-adjustment:77' ||
                $entry['date'] !== '2026-12-05' ||
                ($method === 'POST' && $payload['error_if_duplicate_hash'] !== true) ||
                ($method === 'PUT' && (string)$entry['transaction_journal_id'] !== '99') ||
                ($entry['type'] === 'deposit' && $entry['destination_id'] !== '77') ||
                ($entry['type'] === 'withdrawal' && $entry['source_id'] !== '77')) {
                throw new \LogicException('Invalid correction payload');
            }
            ++$this->writes;
            if (!$this->ignoreWrite) {
                $this->adjustment = $entry + ['transaction_journal_id' => '99'];
            }
            return ['data' => ['id' => '88']];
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
    $result['adjustment_id'] === '88' && $ledger->writes === 1, 'create deposit despite duplicate');
$result = PyinfraAdjustBalance($snapshot, '77', $duplicate, $ledger);
check($result['adjustment_status'] === 'unchanged; verified' && $ledger->writes === 1, 'repeat no-op');
$result = PyinfraAdjustBalance(array_replace($snapshot, ['pending' => 300]), '77', [], $ledger);
check($result['adjustment_status'] === 'unchanged; verified' && $ledger->balance() === 100000 &&
    $ledger->writes === 1, 'changed pending balance is informational');
putenv('PYINFRA_FINTS_IMPORT_PENDING=0');
$result = PyinfraAdjustBalance(array_replace($snapshot, ['pending' => null]), '77', [], $ledger);
check($result['adjustment_status'] === 'unchanged; verified' && $ledger->balance() === 100000 &&
    $ledger->writes === 1, 'pending import flag does not change the target');
putenv('PYINFRA_FINTS_IMPORT_PENDING=1');
$ledger->base = 95000;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($ledger->balance() === 100000 && $ledger->adjustment['amount'] === '50.00' &&
    $ledger->writes === 2, 'update existing correction');
$ledger->base = 115000;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'updated; verified' && $ledger->balance() === 100000 &&
    $ledger->adjustment['type'] === 'withdrawal' && $ledger->writes === 4, 'reverse correction');
$ledger->base = 100000;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($ledger->balance() === 100000 && $ledger->adjustment === null && $ledger->writes === 5, 'remove zero correction');
$ledger->base = 90000;
$result = PyinfraAdjustBalance($snapshot, '77', [['messages' => ['Firefly request failed. Check whether stored.']]], $ledger);
check($result['adjustment_status'] === 'skipped: import write status uncertain' && $ledger->writes === 5, 'uncertain write');
$result = PyinfraAdjustBalance(array_replace($snapshot, ['retrieved_at' => time() - 901]), '77', [], $ledger);
check($result['adjustment_status'] === 'skipped: bank snapshot expired' && $ledger->writes === 5, 'expired snapshot');
$ledger->failWrite = true;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'failed: create adjustment (HTTP 422); review before retrying' &&
    $ledger->balance() === 90000, 'failed write');
$ledger->failWrite = false;
$ledger->ignoreWrite = true;
$result = PyinfraAdjustBalance($snapshot, '77', [], $ledger);
check($result['adjustment_status'] === 'verification mismatch; review required', 'false API success detected');
