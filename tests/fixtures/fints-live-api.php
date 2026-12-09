<?php
namespace App\StepFunction;
require $argv[1];

function checkLive(bool $condition, string $reason): void
{
    if (!$condition) {
        throw new \RuntimeException($reason);
    }
}

function verified(array $result, string $expected): void
{
    checkLive(str_starts_with($result['status'], 'verified;') && $result['after'] === $expected,
        'Live balance did not match: ' . $result['status']);
}

$token = getenv('FINTS_TEST_TOKEN');
checkLive(is_string($token) && $token !== '', 'Missing synthetic test token');
$api = PyinfraApi('http://127.0.0.1:8080', $token);
$day = date('Y-m-d');
$account = $api('POST', 'accounts', ['name' => 'Synthetic FinTS bank account', 'type' => 'asset',
    'account_role' => 'defaultAsset', 'currency_code' => 'EUR', 'active' => true, 'include_net_worth' => true,
    'opening_balance' => '900.00', 'opening_balance_date' => $day])['data'];
$id = (string)$account['id'];
$originalAttributes = $api('GET', 'accounts/' . $id)['data']['attributes'];
$originalDate = $originalAttributes['opening_balance_date'];
$bank = ['iban' => '', 'currency' => 'EUR', 'booked' => 120000, 'pending' => 100000, 'captured_at' => 1];
$pending = [['date' => $day, 'amount' => -1000, 'name' => 'Synthetic shop',
    'description' => 'Synthetic provisional purchase', 'reference' => '', 'counterparty' => '']];
checkLive(PyinfraAccount($api, $id, $bank)['amount'] === 90000, 'Initial live account balance');

$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'booked', true);
verified($result, '1000.00');
checkLive($result['opening_balance_changed'] && $result['opening_balance_after'] === '1000.00' &&
    $result['target_source'] === 'bank provisional net amount', 'Positive opening balance correction uses provisional net amount in booked mode');
$updated = $api('GET', 'accounts/' . $id)['data']['attributes'];
foreach (['name', 'iban', 'type', 'account_role', 'notes', 'currency_code', 'active', 'include_net_worth', 'virtual_balance'] as $field) {
    checkLive($updated[$field] === $originalAttributes[$field], 'Unrelated account field changed: ' . $field);
}
checkLive($updated['opening_balance_date'] === $originalDate, 'Existing opening date preserved');
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'booked', true);
verified($result, '1000.00');
checkLive(!$result['opening_balance_changed'], 'Unchanged live import created a correction');

$bank['booked'] = 125000;
$bank['pending'] = 95000;
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'booked', true);
verified($result, '950.00');
checkLive($result['opening_balance_changed'] && $result['opening_balance_after'] === '950.00', 'Negative opening balance correction');

$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', true);
verified($result, '950.00');
checkLive($result['adjustment'] === '10.00' && $result['provisional']['created'] === 1, 'Live provisional withdrawal');
$normal = [];
foreach (PyinfraRows($api, 'accounts/' . $id . '/transactions') as $row) {
    foreach ($row['attributes']['transactions'] as $entry) {
        if ($entry['tags'] === ['fints-provisional']) {
            $normal[] = $entry;
        }
    }
}
checkLive(count($normal) === 1 && $normal[0]['type'] === 'withdrawal' &&
    $normal[0]['destination_name'] === 'Synthetic shop', 'Normal withdrawal uses real counterparty');
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', true);
verified($result, '950.00');
checkLive(!$result['opening_balance_changed'] && $result['provisional'] === ['created' => 0, 'unchanged' => 1, 'removed' => 0, 'items' => ['already imported']], 'Live provisional no-op');

// Simulate the bank posting the original provisional purchase.
$api('POST', 'transactions', ['apply_rules' => false, 'fire_webhooks' => false, 'error_if_duplicate_hash' => true,
    'transactions' => [['type' => 'withdrawal', 'date' => $day, 'amount' => '10.00', 'currency_code' => 'EUR',
        'source_id' => $id, 'destination_name' => 'Synthetic shop', 'description' => 'Synthetic booked purchase']]]);
$bank['booked'] = 93500;
$bank['pending'] = 94000;
$result = PyinfraSyncBalance($api, $id, $bank, [], 'effective', true, $pending);
verified($result, '940.00');
checkLive($result['adjustment'] === '-10.00' && $result['provisional']['removed'] === 1, 'Live booking transition');

// An incomplete provisional response and failed booked import do not veto the bank balance.
$bank['booked'] = 92500;
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', false);
verified($result, '940.00');
checkLive($result['provisional']['created'] === 1 && $result['before'] === '930.00' &&
    $result['opening_balance_changed'] && str_contains(implode(' ', $result['warnings']), 'Booked transaction import reported failures'), 'Independent correction after partial import');
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', false);
verified($result, '940.00');
checkLive(!$result['opening_balance_changed'] && $result['provisional']['unchanged'] === 1, 'Partial import repeat is idempotent');
$result = PyinfraSyncBalance($api, $id, $bank, null, 'effective', true);
verified($result, '940.00');
checkLive($result['provisional'] === null && !$result['opening_balance_changed'], 'Unavailable pending does not block balance');

// Exercise migration of the previously deployed transfer in the actual Firefly API.
$migrationAccount = $api('POST', 'accounts', ['name' => 'Synthetic migration account', 'type' => 'asset',
    'account_role' => 'defaultAsset', 'currency_code' => 'EUR', 'active' => true, 'include_net_worth' => true,
    'opening_balance' => '900.00', 'opening_balance_date' => $day])['data'];
$migrationId = (string)$migrationAccount['id'];
$income = ['date' => $day, 'amount' => 1250, 'name' => 'Synthetic refund source',
    'description' => 'Synthetic refund', 'reference' => 'REFUND-1', 'counterparty' => ''];
$record = ['item' => $income, 'occurrence' => 1, 'date' => $day, 'nonce' => '0123456789abcdef'];
$clearing = PyinfraClearing($api, $migrationId, 'EUR', true);
$legacyId = PyinfraPostTransfer($api, PyinfraLegacyPendingEntry($migrationId, $clearing, 'EUR', $record));
$migrationBank = array_replace($bank, ['booked' => 89500, 'pending' => 90000]);
$result = PyinfraSyncBalance($api, $migrationId, $migrationBank, [$income], 'effective', true);
verified($result, '900.00');
$entry = $api('GET', 'transactions/' . $legacyId)['data']['attributes']['transactions'][0];
checkLive($entry['type'] === 'deposit' && $entry['source_name'] === 'Synthetic refund source' &&
    $result['provisional']['items'] === ['converted to normal transaction'], 'Live legacy transfer converted in place');
$result = PyinfraSyncBalance($api, $migrationId, $migrationBank, [$income], 'effective', true);
verified($result, '900.00');
checkLive(!$result['opening_balance_changed'] && $result['provisional']['unchanged'] === 1, 'Converted deposit is idempotent');

// Verify current-balance semantics against a real future-dated transaction.
$futureAccount = $api('POST', 'accounts', ['name' => 'Synthetic future provisional account', 'type' => 'asset',
    'account_role' => 'defaultAsset', 'currency_code' => 'EUR', 'active' => true, 'include_net_worth' => true,
    'opening_balance' => '900.00', 'opening_balance_date' => $day])['data'];
$futureId = (string)$futureAccount['id'];
$today = PyinfraAccount($api, $futureId, $bank)['date'];
$future = array_replace($pending[0], ['date' => (new \DateTimeImmutable($today))->modify('+2 days')->format('Y-m-d')]);
$record = ['item' => $future, 'occurrence' => 1, 'date' => $future['date'], 'nonce' => '0123456789abcdef'];
$oldId = (string)$api('POST', 'transactions', ['apply_rules' => false, 'fire_webhooks' => false,
    'error_if_duplicate_hash' => true, 'transactions' => [PyinfraPendingEntry($futureId, 'EUR', $record)]])['data']['id'];
checkLive(PyinfraAccount($api, $futureId, $bank)['amount'] === 90000, 'Future entry excluded from live current balance');
$futureBank = array_replace($bank, ['booked' => 120000, 'pending' => 100000, 'available' => 180000]);
$events = [];
$observedApi = static function ($method, $path, $payload = null) use ($api, &$events, $futureId) {
    $response = $api($method, $path, $payload);
    if ($method === 'GET' && $path === 'accounts/' . $futureId) {
        $events[] = ['balance read', PyinfraCents($response['data']['attributes']['current_balance'])];
    }
    if ($method === 'PUT' && str_starts_with($path, 'transactions/')) {
        $events[] = ['provisional updated'];
    }
    if ($method === 'PUT' && $path === 'accounts/' . $futureId) {
        $events[] = ['correction'];
    }
    return $response;
};
$result = PyinfraSyncBalance($observedApi, $futureId, $futureBank, [$future], 'effective', true);
verified($result, '1000.00');
$entry = $api('GET', 'transactions/' . $oldId)['data']['attributes']['transactions'][0];
$actualOpening = PyinfraAccount($api, $futureId, $futureBank);
$correctionIndex = array_search('correction', array_column($events, 0), true);
checkLive($result['before'] === '890.00' && $result['adjustment'] === '110.00' &&
    $result['provisional']['items'] === ['future date corrected'] &&
    substr($entry['date'], 0, 10) === $today &&
    json_decode($entry['notes'], true)['item']['date'] === $future['date'] &&
    PyinfraCents($actualOpening['opening_balance']) === 101000 &&
    $result['opening_balance_changed'] &&
    is_int($correctionIndex) && array_search('provisional updated', array_column($events, 0), true) < $correctionIndex &&
    $events[$correctionIndex - 1] === ['balance read', 89000],
    'Live future provisional migration, post-write balance read and opening balance correction');
$result = PyinfraSyncBalance($api, $futureId, $futureBank, [$future], 'effective', true);
verified($result, '1000.00');
checkLive(!$result['opening_balance_changed'] && $result['provisional']['unchanged'] === 1,
    'Live future provisional repeat no-op');

// Confirm the actual account API preserves the date, handles zero/negative
// balances, and never creates fictional transfers.
$result = PyinfraSyncBalance($api, $futureId, array_replace($futureBank, ['pending' => -1000]), [$future], 'effective', true);
verified($result, '-10.00');
$zero = PyinfraAccount($api, $futureId, $futureBank);
checkLive(PyinfraCents($zero['opening_balance'] ?? '0') === 0 && $zero['opening_date'] === null,
    'Live zero opening balance removed using account API');
$result = PyinfraSyncBalance($api, $futureId, array_replace($futureBank, ['pending' => -2000]), [$future], 'effective', true);
verified($result, '-20.00');
checkLive(PyinfraCents(PyinfraAccount($api, $futureId, $futureBank)['opening_balance']) === -1000,
    'Live negative opening balance');
$result = PyinfraSyncBalance($api, $futureId, $futureBank, [$future], 'effective', true);
verified($result, '1000.00');
$newDate = PyinfraAccount($api, $futureId, $futureBank)['opening_date'];
checkLive($result['opening_balance_after'] === '1010.00' && $newDate !== null, 'Live opening balance sign reversal');
$result = PyinfraSyncBalance($api, $futureId, $futureBank, [$future], 'effective', true);
verified($result, '1000.00');
checkLive(!$result['opening_balance_changed'] && PyinfraAccount($api, $futureId, $futureBank)['opening_date'] === $newDate,
    'Live opening balance repeat is a no-op');
$result = PyinfraSyncBalance($api, $futureId, array_replace($futureBank, ['pending' => 0]), [$future], 'effective', true);
verified($result, '0.00');
$opening = PyinfraAccount($api, $futureId, $futureBank)['opening_balance'];
$result = PyinfraSyncBalance($api, $futureId, array_replace($futureBank, ['pending' => null]), [$future], 'effective', true);
checkLive(str_contains($result['status'], 'Bank provisional net amount unavailable') &&
    !$result['opening_balance_changed'] && PyinfraAccount($api, $futureId, $futureBank)['amount'] === 0 &&
    PyinfraAccount($api, $futureId, $futureBank)['opening_balance'] === $opening,
    'Missing provisional net amount does not reset balance');
foreach ([$id, $migrationId, $futureId] as $accountId) {
    foreach (PyinfraRows($api, 'accounts/' . $accountId . '/transactions') as $row) {
        foreach ($row['attributes']['transactions'] as $entry) {
            checkLive(!in_array('fints-bank-balance', $entry['tags'], true), 'No synthetic correction transactions');
        }
    }
}

echo "Live Firefly API balance and provisional lifecycle verified.\n";
