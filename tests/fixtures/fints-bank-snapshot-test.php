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
    public int $opening = 90000;
    public ?string $openingDate = '2026-01-01T00:00:00+01:00';
    public bool $rejectOpeningUpdate = false;
    public bool $ignoreOpeningUpdate = false;
    public array $entries = [];
    public ?array $clearing = null;
    public int $writes = 0;
    public array $events = [];
    public string $now = '2026-12-06T12:00:00+01:00';
    public bool $ignoreTransfer = false;
    public bool $rejectTransfer = false;
    public bool $rejectProvisional = false;
    public bool $ignoreDelete = false;
    public bool $changeBeforeTransfer = false;
    public string $iban = 'DE001234';
    private int $next = 100;

    public function balance(): int
    {
        $result = $this->base;
        foreach ($this->entries as $entry) {
            // Model Firefly's current-balance cutoff, not the sum of all journal entries.
            $date = new \DateTimeImmutable($entry['date'], new \DateTimeZone('+01:00'));
            if ($date->getTimestamp() <= strtotime($this->now)) {
                $result += ($entry['destination_id'] === '77' ? 1 : -1) * PyinfraCents($entry['amount']);
            }
        }
        return $result;
    }

    public function __invoke($method, $path, $payload = null): array
    {
        if ($method === 'GET' && $path === 'accounts/77') {
            $this->events[] = ['balance read', $this->balance()];
            return ['data' => ['id' => '77', 'attributes' => ['type' => 'asset', 'currency_code' => 'EUR',
                'currency_decimal_places' => 2, 'iban' => $this->iban, 'current_balance' => PyinfraMoney($this->balance()),
                'current_balance_date' => $this->now, 'opening_balance' => $this->openingDate === null ? null : PyinfraMoney($this->opening),
                'opening_balance_date' => $this->openingDate, 'created_at' => '2025-12-01T00:00:00+01:00']]];
        }
        if ($method === 'PUT' && $path === 'accounts/77') {
            check(array_keys($payload) === ['opening_balance', 'opening_balance_date'], 'only opening balance fields updated');
            if ($this->rejectOpeningUpdate) {
                throw new PyinfraBankException('Firefly API request failed', 500);
            }
            $new = PyinfraCents($payload['opening_balance'] ?? '0');
            check(($new === 0 && $payload === ['opening_balance' => null, 'opening_balance_date' => null]) ||
                ($new !== 0 && is_string($payload['opening_balance_date'])), 'zero uses native empty opening balance');
            $this->events[] = ['correction', $new];
            ++$this->writes;
            if (!$this->ignoreOpeningUpdate) {
                $this->base += $new - $this->opening;
                $this->opening = $new;
                $this->openingDate = $payload['opening_balance_date'];
            }
            return ['data' => ['id' => '77']];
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
            if ($this->rejectTransfer || ($this->rejectProvisional &&
                $payload['transactions'][0]['tags'] === ['fints-provisional'])) {
                throw new PyinfraBankException('Firefly API request failed', 500);
            }
            $entry = $payload['transactions'][0];
            check($payload['apply_rules'] === false && $payload['fire_webhooks'] === false && $payload['error_if_duplicate_hash'] === true &&
                $entry['currency_code'] === 'EUR', 'controlled import');
            check($entry['tags'] !== ['fints-bank-balance'], 'no new fictional correction transaction');
            if ($entry['type'] !== 'transfer') {
                $entry = $this->normalPending($entry);
            }
            if ($entry['tags'] === ['fints-provisional']) {
                $this->events[] = ['provisional posted', $entry['date']];
            }
            $entry['has_attachments'] = false;
            $id = (string)$this->next++;
            $entry['transaction_journal_id'] = $id;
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
            if ($method === 'PUT') {
                check($this->entries[$id]['tags'] === ['fints-provisional'] &&
                    $payload['apply_rules'] === false && $payload['fire_webhooks'] === false &&
                    $payload['transactions'][0]['transaction_journal_id'] === $id, 'verified legacy conversion');
                $update = $payload['transactions'][0];
                if ($this->entries[$id]['type'] === 'transfer') {
                    $entry = $this->normalPending($update);
                } else {
                    check(array_keys($update) === ['date', 'notes', 'transaction_journal_id'], 'date migration preserves other fields');
                    $entry = array_replace($this->entries[$id], $update);
                }
                $this->events[] = ['provisional updated', $entry['date']];
                $entry['has_attachments'] = false;
                ++$this->writes;
                $this->entries[$id] = $entry;
                return ['data' => $this->row($id, $entry)];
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

    private function normalPending(array $entry): array
    {
        check($entry['tags'] === ['fints-provisional'], 'only provisional entries use normal posting');
        if ($entry['type'] === 'withdrawal') {
            check($entry['source_id'] === '77' && !isset($entry['destination_id']) &&
                $entry['destination_name'] !== '', 'normal withdrawal counterparty');
            $entry['destination_id'] = '8';
        } else {
            check($entry['type'] === 'deposit' && $entry['destination_id'] === '77' &&
                !isset($entry['source_id']) && $entry['source_name'] !== '', 'normal deposit counterparty');
            $entry['source_id'] = '8';
        }
        return $entry;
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

$bank = ['iban' => 'DE001234', 'currency' => 'EUR', 'booked' => 120000, 'pending' => 100000, 'captured_at' => time()];
$item = ['date' => '2026-12-06', 'amount' => -1000, 'name' => 'Example', 'description' => 'Provisional purchase', 'reference' => '', 'counterparty' => ''];
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($result['status'] === 'verified; balance corrected' && $ledger->balance() === 100000 &&
    $ledger->opening === 100000 && $ledger->writes === 1 && $ledger->openingDate === '2026-01-01T00:00:00+01:00',
    'positive correction preserves opening date');
check($ledger->entries === [] && $ledger->clearing === null, 'booked mode creates no fictional entries or clearing accounts');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($result['status'] === 'verified; no balance correction needed' && $ledger->writes === 1, 'repeated import no-op');
$ledger->base = 105000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($ledger->balance() === 100000 && $ledger->opening === 95000 && $ledger->entries === [], 'negative correction');
$ledger->base = 105000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($ledger->balance() === 100000 && $ledger->opening === 90000 && $ledger->entries === [], 'repeated correction amount');

// No opening entry, exact zero, and crossing from positive to negative.
$ledger = new FakeBankLedger();
$ledger->opening = 0;
$ledger->openingDate = null;
$result = PyinfraSyncBalance($ledger, '77', $bank, [], 'booked', true);
check($ledger->opening === 10000 && $ledger->openingDate === '2025-12-01T00:00:00+01:00' &&
    $ledger->balance() === 100000, 'create missing opening balance at account creation');
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => 90000]), [], 'booked', true);
check($ledger->opening === 0 && $ledger->openingDate === null && $ledger->balance() === 90000 &&
    $result['opening_balance_changed'], 'native zero opening balance');
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => 90000]), [], 'booked', true);
check($ledger->writes === $writes, 'zero opening balance no-op');
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => 80000]), [], 'booked', true);
check($ledger->opening === -10000 && $ledger->balance() === 80000, 'negative opening balance');
$result = PyinfraSyncBalance($ledger, '77', $bank, [], 'booked', true);
check($ledger->opening === 10000 && $ledger->balance() === 100000 && $ledger->entries === [], 'opening balance sign reversal');
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->balance() === 100000 && $ledger->writes === 2 && $result['adjustment'] === '10.00' && $result['provisional']['created'] === 1, 'provisional import then direct bank balance correction');
check($ledger->entries[100]['type'] === 'withdrawal' && $ledger->entries[100]['destination_name'] === 'Example', 'normal provisional withdrawal');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->writes === 2 && $result['provisional'] === ['created' => 0, 'unchanged' => 1, 'removed' => 0, 'items' => ['already imported']], 'unchanged provisional snapshot');
$ledger->base -= 1000;
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['booked' => 98500, 'pending' => 99000]), [], 'effective', true, [$item]);
check($ledger->balance() === 99000 && count($ledger->entries) === 0 && $ledger->writes === 4 && $result['provisional']['removed'] === 1, 'booked transition removes provisional and corrects direct balance');
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item, $item], 'effective', true);
check($ledger->balance() === 100000 && $result['provisional']['created'] === 2, 'identical legitimate pending transactions remain distinct');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->balance() === 100000 && $result['provisional']['removed'] === 0 && count($ledger->entries) === 2 &&
    str_contains(implode(' ', $result['warnings']), 'unmatched provisional transactions retained'),
    'ambiguous canceled occurrence retained without a verified replacement');
$ledger->entries[100]['notes'] = 'edited by user';
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', $bank, [], 'effective', true);
check($result['status'] === 'verified; no balance correction needed' && $ledger->balance() === 100000 &&
    $ledger->writes === $writes && $ledger->entries[100]['notes'] === 'edited by user' &&
    $result['provisional']['removed'] === 0 && str_contains(implode(' ', $result['warnings']), 'Modified or ambiguous provisional'),
    'edited provisional protected, bank balance independently corrected');

// The reported final balance is not the sum of provisional transactions.
$ledger = new FakeBankLedger();
$mismatch = array_replace($bank, ['booked' => 120000, 'pending' => 100000, 'available' => 180000]);
$result = PyinfraSyncBalance($ledger, '77', $mismatch, [$item], 'effective', true);
check($result['status'] === 'verified; balance corrected' && $result['target'] === '1000.00' && $result['adjustment'] === '110.00' &&
    $result['before'] === '890.00' && $ledger->balance() === 100000 &&
    $result['provisional']['created'] === 1 && $result['target_source'] === 'bank provisional net amount',
    'the reported provisional net amount is used directly, not the transaction sum');
check(array_column($ledger->entries, 'tags') === [['fints-provisional']], 'mismatched provisional imported before correction');
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', $mismatch, [$item], 'effective', true);
check($result['status'] === 'verified; no balance correction needed' && $ledger->writes === $writes &&
    $result['provisional']['unchanged'] === 1, 'repeated mismatched snapshot no-op');
$result = PyinfraSyncBalance($ledger, '77', $mismatch, [], 'effective', true);
check($ledger->writes === $writes && $result['provisional']['removed'] === 0 && $ledger->balance() === 100000,
    'mismatched empty snapshot does not delete provisional entries');
$result = PyinfraSyncBalance($ledger, '77', $mismatch, null, 'effective', true);
check($result['status'] === 'verified; no balance correction needed' && $ledger->writes === $writes &&
    $result['provisional'] === null && str_contains(implode(' ', $result['warnings']), 'Provisional data unavailable'),
    'unavailable pending retains existing entries and verifies balance');
$result = PyinfraSyncBalance($ledger, '77', array_diff_key($bank, ['pending' => true]), [$item], 'effective', true);
check(str_contains($result['status'], 'Bank provisional net amount unavailable') && $ledger->balance() === 100000 &&
    $result['target'] === null && $result['provisional']['unchanged'] === 1 && $ledger->writes === $writes,
    'missing final balance never falls back to booked balance');
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', array_diff_key($bank, ['pending' => true]), [$item], 'effective', true);
check($result['provisional']['created'] === 1 && $ledger->opening === 90000 && $ledger->balance() === 89000 &&
    $ledger->writes === 1 && !$result['opening_balance_changed'],
    'missing target still imports new provisional transaction');
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', false);
check($result['status'] === 'verified; balance corrected' && $ledger->balance() === 100000 &&
    $result['provisional']['created'] === 1 && str_contains(implode(' ', $result['warnings']), 'Booked transaction import reported failures'),
    'booked import failures do not block provisional import or authoritative balance');
// A bank-supplied balance never expires, regardless of timestamp or review duration.
foreach ([['captured_at' => 1, 'timestamp' => '2000-01-01 00:00:00'], ['captured_at' => PHP_INT_MAX], []] as $metadata) {
    $oldLedger = new FakeBankLedger();
    $oldBank = $metadata + array_diff_key($bank, ['captured_at' => true]);
    $result = PyinfraSyncBalance($oldLedger, '77', $oldBank, [$item], 'effective', true);
    check($result['status'] === 'verified; balance corrected' && $oldLedger->balance() === 100000, 'bank balance accepted without time cutoff');
    check(array_column($oldLedger->entries, 'tags') === [['fints-provisional']], 'provisional imported before correction');
    check($result['provisional'] === ['created' => 1, 'unchanged' => 0, 'removed' => 0, 'items' => ['imported']], 'confirmed provisional count');
}
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['currency' => 'USD']), [$item], 'booked', true);
check($ledger->writes === 0 && str_contains($result['status'], 'Unsupported bank balance currency'), 'specific currency failure');
$result = PyinfraSyncBalance($ledger, '77', array_diff_key($bank, ['pending' => true]), [$item], 'booked', true);
check($ledger->writes === 0 && str_contains($result['status'], 'Bank provisional net amount unavailable'), 'missing target leaves opening balance unchanged in booked mode');
$failedPending = new FakeBankLedger();
$failedPending->rejectProvisional = true;
$result = PyinfraSyncBalance($failedPending, '77', $bank, [$item], 'effective', true);
check($result['status'] === 'verified; balance corrected' && $failedPending->balance() === 100000 &&
    $result['opening_balance_changed'] && $result['provisional']['items'] === ['not confirmed'] &&
    str_contains(implode(' ', $result['warnings']), 'Provisional import incomplete: Firefly API request failed (HTTP 500)'),
    'failed provisional import is reported independently of successful balance correction');
$ledger->iban = 'DEOTHER';
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check($ledger->writes === 0 && str_starts_with($result['status'], 'failed: read selected account'), 'wrong bank account');
$ledger->iban = 'DE001234';
$ledger->rejectOpeningUpdate = true;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check(str_contains($result['status'], 'HTTP 500') && $ledger->balance() === 90000, 'reported API error');
$ledger->rejectOpeningUpdate = false;
$ledger->ignoreOpeningUpdate = true;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'booked', true);
check(str_starts_with($result['status'], 'failed: verify resulting balance') && $ledger->balance() === 90000, 'false success detected');
check(PyinfraCents('-250.980000000000') === -25098 && PyinfraMoney(-25098) === '-250.98', 'exact cents');
// Effective mode uses the exact provisional net amount, including zero and
// negative balances, regardless of booked balance, funds or transaction totals.
foreach ([-99999, 0, 55555] as $pendingAmount) {
    $ledger = new FakeBankLedger();
    $snapshot = array_replace($bank, ['pending' => $pendingAmount, 'available' => 999999]);
    $result = PyinfraSyncBalance($ledger, '77', $snapshot, null, 'effective', true);
    check($result['target'] === PyinfraMoney($pendingAmount) && $ledger->balance() === $pendingAmount &&
        $result['adjustment'] === PyinfraMoney($pendingAmount - 90000) && $ledger->writes === 1 &&
        $ledger->entries === [] && $ledger->clearing === null, 'direct signed provisional balance');
    $result = PyinfraSyncBalance($ledger, '77', array_replace($snapshot, ['booked' => 123456, 'available' => 888888]), null, 'effective', true);
    check($result['target'] === PyinfraMoney($pendingAmount) && $result['adjustment'] === '0.00' &&
        $ledger->writes === 1, 'unrelated bank fields cannot change target');
}
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', array_diff_key($bank, ['booked' => true]), null, 'effective', true);
check($result['status'] === 'verified; balance corrected' && $ledger->balance() === 100000,
    'effective target independent of presence of booked balance');
$ledger = new FakeBankLedger();
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => -99999, 'available' => 999999]), null, 'booked', true);
check($result['target'] === '-999.99' && $ledger->balance() === -99999 && $result['target_source'] === 'bank provisional net amount' &&
    $ledger->entries === [] && $ledger->clearing === null, 'booked-only mode uses the identical balance target without importing provisional entries');
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['booked' => 999999, 'pending' => -99999]), null, 'booked', true);
check($result['adjustment'] === '0.00' && $ledger->writes === 1, 'booked-mode repeat ignores unrelated booked amount');


// A confirmed booked transaction replaces one provisional occurrence even with an
// inconsistent or unavailable provisional snapshot. A still-reported real reference
// cannot create a duplicate; separate identical occurrences must remain distinct.
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$referenced = array_replace($item, ['reference' => 'SYNTHETIC-E2E-1']);
$result = PyinfraSyncBalance($ledger, '77', $bank, [$referenced], 'effective', true);
check($result['provisional']['created'] === 1, 'referenced provisional posted');
$ledger->base -= 1000; // The actual booked transaction has now been stored.
$booked = array_replace($referenced, ['date' => '2026-12-07', 'description' => 'Booked purchase']);
$mismatchedBank = array_replace($bank, ['booked' => 97500, 'pending' => 99000]);
$result = PyinfraSyncBalance($ledger, '77', $mismatchedBank, [$referenced], 'effective', true, [$booked]);
check($result['status'] === 'verified; balance corrected' && $ledger->balance() === 99000 &&
    $result['provisional']['removed'] === 1 && $result['provisional']['items'] === ['already booked'] &&
    count(array_filter($ledger->entries, fn($entry) => $entry['tags'] === ['fints-provisional'])) === 0,
    'confirmed booking removes stale provisional entry despite mismatched pending data');
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', $mismatchedBank, [$referenced], 'effective', true, [$booked]);
check($ledger->writes === $writes && !$result['opening_balance_changed'] && $result['provisional']['created'] === 0,
    'stale bank pending repeat does not recreate booked transaction');
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
$result = PyinfraSyncBalance($ledger, '77', $bank, null, 'effective', true, [$item]);
check($result['provisional']['removed'] === 1 && $ledger->balance() === 100000,
    'exact confirmed booked replacement with unavailable pending data');
check(!PyinfraSameBankTransaction($item, array_replace($item, ['name' => 'Different merchant']), false),
    'amount and date alone are insufficient');
check(!PyinfraSameBankTransaction($item, $item, true), 'placeholder or missing reference cannot suppress current pending');
$ledger = new FakeBankLedger();
$ledger->base = 100000;
$income = array_replace($item, ['amount' => 1000, 'name' => 'Refund source', 'description' => 'Refund']);
$result = PyinfraSyncBalance($ledger, '77', $bank, [$income], 'effective', true);
check($ledger->entries[100]['type'] === 'deposit' && $ledger->entries[100]['source_name'] === 'Refund source' &&
    $ledger->balance() === 100000, 'normal provisional deposit and direct correction');

// The previous extension's unmodified transfer can be converted in place.
$ledger = new FakeBankLedger();
$clearing = PyinfraClearing($ledger, '77', 'EUR', true);
$record = ['item' => $item, 'occurrence' => 1, 'date' => $item['date'], 'nonce' => '0123456789abcdef'];
$legacyId = PyinfraPostTransfer($ledger, PyinfraLegacyPendingEntry('77', $clearing, 'EUR', $record));
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->entries[$legacyId]['type'] === 'withdrawal' && $result['provisional']['created'] === 0 &&
    $result['provisional']['items'] === ['converted to normal transaction'] &&
    $ledger->balance() === 100000, 'legacy conversion retains original group ID');
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item], 'effective', true);
check($ledger->writes === $writes, 'converted transaction remains idempotent');

// A future value date must not exclude a provisional movement from today's
// balance. The fresh balance is read after the last write, not before.
$ledger = new FakeBankLedger();
$future = array_replace($item, ['date' => '2026-12-08']);
$result = PyinfraSyncBalance($ledger, '77', $bank, [$future], 'effective', true);
check($result['status'] === 'verified; balance corrected' && $result['before'] === '890.00' &&
    $result['adjustment'] === '110.00' && $ledger->balance() === 100000, 'future provisional included before correction');
check($ledger->entries[100]['date'] === '2026-12-06' &&
    json_decode($ledger->entries[100]['notes'], true)['item']['date'] === '2026-12-08',
    'original bank value date preserved');
$events = array_column($ledger->events, 0);
$provisionalIndex = array_search('provisional posted', $events, true);
$correctionIndex = array_search('correction', $events, true);
check(is_int($provisionalIndex) && is_int($correctionIndex) && $correctionIndex > $provisionalIndex &&
    $ledger->events[$correctionIndex - 1] === ['balance read', 89000],
    'last balance read after provisional submission is the correction input');
check(count($ledger->entries) === 1 && $ledger->opening === 101000,
    'opening balance adjustment creates no additional transaction');
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$future], 'effective', true);
check($ledger->writes === $writes && $result['adjustment'] === '0.00', 'repeat future pending no-op');

// Migrate an existing unmodified future-dated provisional from the old version.
$ledger = new FakeBankLedger();
$record = ['item' => $future, 'occurrence' => 1, 'date' => $future['date'], 'nonce' => '0123456789abcdef'];
$previous = $ledger('POST', 'transactions', ['apply_rules' => false, 'fire_webhooks' => false,
    'error_if_duplicate_hash' => true, 'transactions' => [PyinfraPendingEntry('77', 'EUR', $record)]])['data']['id'];
check($ledger->balance() === 90000, 'future entry excluded by current-balance API');
$result = PyinfraSyncBalance($ledger, '77', $bank, [$future], 'effective', true);
check($result['before'] === '890.00' && $result['adjustment'] === '110.00' &&
    $ledger->entries[$previous]['date'] === '2026-12-06' &&
    $result['provisional']['items'] === ['future date corrected'] && $ledger->balance() === 100000,
    'existing future entry updated in place before reading balance');
$events = array_column($ledger->events, 0);
$correctionIndex = array_search('correction', $events, true);
check(array_search('provisional updated', $events, true) < $correctionIndex &&
    $ledger->events[$correctionIndex - 1] === ['balance read', 89000],
    'balance calculated after existing future date update');
$writes = $ledger->writes;
$result = PyinfraSyncBalance($ledger, '77', $bank, [$future], 'effective', true);
check($ledger->writes === $writes, 'date migration remains idempotent');
check(PyinfraMatchesTransactionDate('2026-12-06T11:00:00Z', '2026-12-06T12:00:00+01:00') &&
    !PyinfraMatchesTransactionDate('2026-12-06T00:00:00+01:00', '2026-12-06T12:00:00+01:00'),
    'timestamp verification uses instant, not only day');

// Firefly returns a new current timestamp on each read. A clock tick is not
// a balance change, and unrelated future scheduled transactions remain untouched.
$ledger = new FakeBankLedger();
$ledger->entries[99] = ['type' => 'withdrawal', 'source_id' => '77', 'destination_id' => '8',
    'amount' => '45.00', 'date' => '2026-12-10', 'tags' => [], 'description' => 'Unrelated scheduled payment'];
$scheduled = $ledger->entries[99];
$clock = static function ($method, $path, $payload = null) use ($ledger) {
    if ($method === 'GET' && $path === 'accounts/77') {
        $ledger->now = (new \DateTimeImmutable($ledger->now))->modify('+1 second')->format(DATE_ATOM);
    }
    return $ledger($method, $path, $payload);
};
$result = PyinfraSyncBalance($clock, '77', $bank, [$future], 'effective', true);
check($result['status'] === 'verified; balance corrected' && $result['adjustment'] === '110.00' &&
    $ledger->entries[99] === $scheduled && $ledger->balance() === 100000 &&
    $result['opening_balance_changed'] && $ledger->opening === 101000 &&
    strtotime($result['balance_date']) < strtotime($ledger->now),
    'clock ticks do not prevent adjustment and unrelated scheduled entries are preserved');

// A balance that happens to equal the sum of a shortened provisional list
// is not evidence that a different pending transaction has been canceled.
$ledger = new FakeBankLedger();
$other = array_replace($item, ['amount' => -2000, 'description' => 'Separate purchase']);
$result = PyinfraSyncBalance($ledger, '77', $bank, [$item, $other], 'effective', true);
$result = PyinfraSyncBalance($ledger, '77', array_replace($bank, ['pending' => -1000]), [$item], 'effective', true);
check($result['provisional']['removed'] === 0 && count($ledger->entries) === 2 && $ledger->balance() === -1000,
    'coincidental equality is not deletion authority');
$result = PyinfraSyncBalance($ledger, '77', $bank, [], 'booked', true);
check($result['provisional']['removed'] === 2 && $ledger->entries === [] && $ledger->balance() === 100000,
    'explicit switch to booked mode removes verified provisional entries');

// Old fictional transfers are never deleted or rewritten during migration.
$ledger = new FakeBankLedger();
$ledger->entries[99] = ['type' => 'transfer', 'source_id' => '77', 'destination_id' => '9',
    'amount' => '10.00', 'date' => '2026-12-05', 'tags' => ['fints-bank-balance'],
    'external_id' => 'pyinfra-fints-balance:v1:77:old'];
$previousCorrection = $ledger->entries[99];
$result = PyinfraSyncBalance($ledger, '77', $bank, [], 'booked', true);
check($ledger->balance() === 100000 && $ledger->entries === [99 => $previousCorrection] &&
    $ledger->opening === 101000, 'existing correction retained without creating another');

// Firefly's duplicate reference identifies the original import hash; names and IBANs
// in the live API reflect mutable account metadata, not necessarily the original request.
$expected = ['type' => 'withdrawal', 'source_id' => 77, 'destination_name' => 'Original merchant',
    'destination_iban' => 'DE001234', 'sepa_ct_id' => 'ORIGINAL-REFERENCE', 'amount' => 20,
    'date' => '2026-12-06', 'currency_code' => 'EUR'];
$stored = ['type' => 'withdrawal', 'source_id' => '77', 'destination_id' => '88',
    'destination_name' => 'Renamed merchant', 'destination_iban' => null, 'sepa_ct_id' => null,
    'amount' => '20.00', 'date' => '2026-12-06T12:00:00+01:00', 'currency_code' => 'EUR'];
$lookup = static function (array $entries): callable {
    return static function ($method, $path) use ($entries): array {
        check($method === 'GET' && $path === 'transactions/101', 'duplicate verification uses only referenced group');
        return ['data' => ['id' => '101', 'attributes' => ['transactions' => $entries]]];
    };
};
$duplicate = ['Duplicate of transaction #101.'];
check(PyinfraVerifiedDuplicate($lookup([$stored]), $duplicate, $expected), 'renamed and normalized counterparty duplicate');
check(PyinfraVerifiedDuplicate($lookup([$stored]), array_merge($duplicate, $duplicate), $expected), 'repeated duplicate errors');
$http = 'Status code is 500: ' . json_encode(['message' => 'The given data was invalid.',
    'errors' => ['transactions.0.description' => ['Internal exception: Duplicate of transaction #101.']]]);
check(PyinfraVerifiedDuplicate($lookup([$stored]), PyinfraDuplicateHttpErrors($http), $expected), 'structured HTTP 500 duplicate');
check(PyinfraVerifiedDuplicate($lookup([$stored]), PyinfraDuplicateHttpErrors('Status code is 500: {"message":"Duplicate of transaction #101."}'), $expected), 'direct HTTP duplicate');
foreach ([
    array_replace($stored, ['source_id' => '90']),
    array_replace($stored, ['amount' => '21.00']),
    array_replace($stored, ['currency_code' => 'USD']),
    array_replace($stored, ['date' => '2026-12-05']),
    array_replace($stored, ['external_id' => 'pyinfra-fints-balance:v1:77:example']),
] as $wrong) {
    check(!PyinfraVerifiedDuplicate($lookup([$wrong]), $duplicate, $expected), 'different financial effect is not a verified duplicate');
}
check(PyinfraVerifiedDuplicate($lookup([array_replace($stored, ['amount' => '12.00']),
    array_replace($stored, ['amount' => '8.00'])]), $duplicate, $expected), 'split group with same financial effect');
check(!PyinfraVerifiedDuplicate($lookup([]), $duplicate, $expected), 'missing transaction is not a verified duplicate');
check(!PyinfraVerifiedDuplicate($lookup([$stored]), array_merge($duplicate, ['Unrelated validation error']), $expected), 'real validation failure not ignored');
check(!PyinfraVerifiedDuplicate($lookup([$stored]), array_merge($duplicate, ['Duplicate of transaction #102.']), $expected), 'conflicting duplicate IDs not accepted');
check(str_contains(PyinfraBookedFailure($duplicate), 'duplicate #101'), 'unverified duplicate ID reported');
check(str_contains(PyinfraBookedFailure([], 500), 'HTTP 500'), 'actual HTTP failure reported');
