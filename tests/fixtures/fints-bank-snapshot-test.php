<?php
namespace App\StepFunction;
require $argv[1];

// The importer image supplies mbstring; the isolated CLI fixture uses ASCII descriptions.
if (!function_exists('mb_substr')) {
    function mb_substr($value, $start, $length) { return substr($value, $start, $length); }
}

final class FakeBankLedger
{
    public int $base = 90000;
    public array $entries = [];
    public ?array $clearing = null;
    public int $writes = 0;
    public bool $ignoreTransfer = false;
    public bool $rejectTransfer = false;
    public bool $ignoreDelete = false;
    public bool $changeBeforeTransfer = false;
    public string $iban = 'DE001234';
    private int $next = 100;

    public function balance(): int
    {
        $result = $this->base;
        foreach ($this->entries as $entry) {
            $result += ($entry['destination_id'] === '77' ? 1 : -1) * PyinfraCents($entry['amount']);
        }
        return $result;
    }

    public function __invoke($method, $path, $payload = null): array
    {
        if ($method === 'GET' && $path === 'accounts/77') {
            return ['data' => ['id' => '77', 'attributes' => ['type' => 'asset', 'currency_code' => 'EUR',
                'currency_decimal_places' => 2, 'iban' => $this->iban, 'current_balance' => PyinfraMoney($this->balance()),
                'current_balance_date' => '2026-12-06T12:00:00+01:00']]];
        }
        if ($method === 'GET' && $path === 'accounts?type=asset&limit=100&page=1') {
            return ['data' => $this->clearing === null ? [] : [$this->clearing], 'meta' => ['pagination' => ['total_pages' => 1]]];
        }
        if ($method === 'POST' && $path === 'accounts' && $this->clearing === null) {
            check($payload['type'] === 'asset' && $payload['include_net_worth'] === false &&
                $payload['account_role'] === 'defaultAsset' && $payload['notes'] === 'pyinfra-fints-clearing:v1:77', 'clearing account');
            ++$this->writes;
            $this->clearing = ['id' => '9', 'attributes' => $payload];
            return ['data' => $this->clearing];
        }
        if ($method === 'GET' && $path === 'accounts/77/transactions?limit=100&page=1') {
            return ['data' => array_map(fn($id, $entry) => $this->row((string)$id, $entry), array_keys($this->entries), array_values($this->entries)),
                'meta' => ['pagination' => ['total_pages' => 1]]];
        }
        if ($method === 'POST' && $path === 'transactions') {
            if ($this->rejectTransfer) {
                throw new PyinfraBankException('Firefly API request failed', 500);
            }
            $entry = $payload['transactions'][0];
            check($payload['apply_rules'] === false && $payload['fire_webhooks'] === false && $payload['error_if_duplicate_hash'] === true &&
                $entry['type'] === 'transfer' && $entry['date'] === '2026-12-06' && $entry['currency_code'] === 'EUR' &&
                in_array($entry['source_id'], ['77', '9'], true) && in_array($entry['destination_id'], ['77', '9'], true) &&
                $entry['source_id'] !== $entry['destination_id'], 'explicit transfer accounts');
            $entry['has_attachments'] = false;
            $id = (string)$this->next++;
            ++$this->writes;
            if (!$this->ignoreTransfer) {
                $this->entries[$id] = $entry;
            }
            return ['data' => $this->row($id, $entry)];
        }
        if (preg_match('#^transactions/(\d+)$#D', $path, $match)) {
            $id = $match[1];
            if (!isset($this->entries[$id])) {
                throw new PyinfraBankException('Firefly API request failed', 404);
            }
            if ($method === 'GET') {
                return ['data' => $this->row($id, $this->entries[$id])];
            }
            if ($method === 'DELETE') {
                check($this->entries[$id]['tags'] === ['fints-provisional'], 'only provisional entries may be deleted');
                ++$this->writes;
                if (!$this->ignoreDelete) {
                    unset($this->entries[$id]);
                }
                return [];
            }
        }
        throw new \LogicException('Unexpected fixture request: ' . $method . ' ' . $path);
    }

    private function row(string $id, array $entry): array
    {
        return ['id' => $id, 'attributes' => ['transactions' => [$entry]]];
    }
}

function check(bool $value, string $reason): void
{
    if (!$value) {
        throw new \RuntimeException($reason);
    }
}

$bank = ['iban' => 'DE001234', 'currency' => 'EUR', 'booked' => 100000, 'pending' => -1000, 'captured_at' => time()];
$item = ['date' => '2026-12-06', 'amount' => -1000, 'name' => 'Example', 'description' => 'Provisional purchase', 'reference' => '', 'counterparty' => ''];
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($result['status'] === 'verified; balance corrected' && $ledger->balance() === 100000 && $ledger->writes === 2, 'positive correction');
check(count($ledger->entries) === 1 && $ledger->entries[100]['tags'] === ['fints-bank-balance'], 'booked mode excludes provisional');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($result['status'] === 'verified; no balance correction needed' && $ledger->writes === 2, 'repeated import no-op');
$ledger->base = 95000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($ledger->balance() === 100000 && $ledger->entries[101]['source_id'] === '77' && $ledger->entries[101]['amount'] === '50.00', 'negative correction');
$ledger->base = 85000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($ledger->balance() === 100000 && $ledger->entries[102]['description'] !== $ledger->entries[100]['description'], 'repeated amount uses distinct hash input');
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->balance() === 99000 && $ledger->writes === 2 && $result['transfer_id'] === null && $result['provisional']['created'] === 1, 'provisional transfer only');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->writes === 2 && $result['provisional'] === ['created' => 0, 'unchanged' => 1, 'removed' => 0, 'items' => ['already imported']], 'unchanged provisional snapshot');
$ledger->base = 99000;
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['booked' => 99000, 'pending' => 0]), [], 'effective', true);
check($ledger->balance() === 99000 && $ledger->entries === [] && $ledger->writes === 3 && $result['transfer_id'] === null, 'booked transition removes provisional without extra correction');
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => -2000]), [$item, $item], 'effective', true);
check($ledger->balance() === 98000 && count($ledger->entries) === 2, 'identical legitimate pending transactions remain distinct');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->balance() === 99000 && count($ledger->entries) === 1 && $result['provisional']['removed'] === 1, 'one occurrence canceled');
$ledger->entries[100]['notes'] = 'edited by user';
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => 0]), [], 'effective', true);
check(str_starts_with($result['status'], 'failed: synchronize provisional transfers') && $ledger->writes === $writes, 'edited provisional protected');
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', $bank, [], 'effective', true);
check($ledger->writes === 0 && str_starts_with($result['status'], 'failed: validate snapshot'), 'mismatched pending total');
$result = PyinfraSyncBalance($ledger, '77', $bank, null, 'effective', true);
check($ledger->writes === 0, 'unavailable pending is not empty');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', false);
check($ledger->writes === 0, 'failed booked import blocks synchronization');
check(str_contains($result['status'], 'Booked transaction import reported failures'), 'specific booked import failure');
// A bank-supplied balance never expires, regardless of timestamp or review duration.
foreach ([['captured_at' => 1, 'timestamp' => '2000-01-01 00:00:00'], ['captured_at' => PHP_INT_MAX], []] as $metadata) {
    $oldLedger = new FakeBankLedger();
    $oldBank = $metadata + array_diff_key($bank, ['captured_at' => true]);
    $result = PyinfraSyncBalance($oldLedger, '77', $oldBank, [$item], 'effective', true);
    check($result['status'] === 'verified; balance corrected' && $oldLedger->balance() === 99000, 'bank balance accepted without time cutoff');
    check(array_column($oldLedger->entries, 'tags') === [['fints-provisional'], ['fints-bank-balance']], 'provisional imported before correction');
    check($result['provisional'] === ['created' => 1, 'unchanged' => 0, 'removed' => 0, 'items' => ['imported']], 'confirmed provisional count');
}
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['currency' => 'USD']), [$item], 'booked', true);
check($ledger->writes === 0 && str_contains($result['status'], 'Unsupported bank balance currency'), 'specific currency failure');
$result = PyinfraSyncBalance($ledger, '77', array_diff_key($bank, ['booked' => true]), [$item], 'booked', true);
check($ledger->writes === 0 && str_contains($result['status'], 'Bank booked balance'), 'missing balance blocked');
$failedPending = new FakeBankLedger();
$failedPending->rejectTransfer = true;
$result = PyinfraSyncBalance($failedPending, '77', $bank, [$item], 'effective', true);
check(str_starts_with($result['status'], 'failed: synchronize provisional transfers') && $failedPending->entries === [] && $result['transfer_id'] === null && $result['provisional']['items'] === ['not confirmed'], 'failed provisional import blocks balance correction');
$ledger->iban = 'DEOTHER';
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($ledger->writes === 0 && str_starts_with($result['status'], 'failed: read selected account'), 'wrong bank account');
$ledger->iban = 'DE001234';
$ledger->rejectTransfer = true;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check(str_contains($result['status'], 'HTTP 500') && $ledger->balance() === 90000, 'reported API error');
$ledger->rejectTransfer = false;
$ledger->ignoreTransfer = true;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check(str_starts_with($result['status'], 'failed: verify resulting balance') && $ledger->balance() === 90000, 'false success detected');
check(PyinfraCents('-250.980000000000') === -25098 && PyinfraMoney(-25098) === '-250.98', 'exact cents');
