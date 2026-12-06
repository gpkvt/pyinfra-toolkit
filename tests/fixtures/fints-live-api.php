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
$bank = ['iban' => '', 'currency' => 'EUR', 'booked' => 100000, 'pending' => -1000, 'captured_at' => 1];
$pending = [['date' => $day, 'amount' => -1000, 'name' => 'Synthetic shop',
    'description' => 'Synthetic provisional purchase', 'reference' => '', 'counterparty' => '']];
checkLive(PyinfraAccount($api, $id, $bank)['amount'] === 90000, 'Initial live account balance');

$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'booked', true);
verified($result, '1000.00');
checkLive($result['transfer_id'] !== null, 'Positive live correction was not stored');
$first = $result['transfer_id'];
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'booked', true);
verified($result, '1000.00');
checkLive($result['transfer_id'] === null, 'Unchanged live import created a correction');

$bank['booked'] = 95000;
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'booked', true);
verified($result, '950.00');
checkLive($result['transfer_id'] !== null && $result['transfer_id'] !== $first, 'Negative live correction was not stored');

$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', true);
verified($result, '950.00');
checkLive($result['adjustment'] === '10.00' && $result['provisional']['created'] === 1, 'Live provisional transfer');
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', true);
verified($result, '950.00');
checkLive($result['transfer_id'] === null && $result['provisional'] === ['created' => 0, 'unchanged' => 1, 'removed' => 0, 'items' => ['already imported']], 'Live provisional no-op');

// Simulate the bank posting the original provisional purchase.
$api('POST', 'transactions', ['apply_rules' => false, 'fire_webhooks' => false, 'error_if_duplicate_hash' => true,
    'transactions' => [['type' => 'withdrawal', 'date' => $day, 'amount' => '10.00', 'currency_code' => 'EUR',
        'source_id' => $id, 'destination_name' => 'Synthetic shop', 'description' => 'Synthetic booked purchase']]]);
$bank['booked'] = 94000;
$bank['pending'] = 0;
$result = PyinfraSyncBalance($api, $id, $bank, [], 'effective', true);
verified($result, '940.00');
checkLive($result['adjustment'] === '-10.00' && $result['provisional']['removed'] === 1, 'Live booking transition');

// An incomplete provisional response and failed booked import do not veto the bank balance.
$bank['pending'] = -2500;
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', false);
verified($result, '940.00');
checkLive($result['provisional']['created'] === 1 && $result['before'] === '930.00' &&
    $result['transfer_id'] !== null && count($result['warnings']) === 2, 'Independent correction after partial import');
$result = PyinfraSyncBalance($api, $id, $bank, $pending, 'effective', false);
verified($result, '940.00');
checkLive($result['transfer_id'] === null && $result['provisional']['unchanged'] === 1, 'Partial import repeat is idempotent');
$result = PyinfraSyncBalance($api, $id, $bank, null, 'effective', true);
verified($result, '940.00');
checkLive($result['provisional'] === null && $result['transfer_id'] === null, 'Unavailable pending does not block balance');

echo "Live Firefly API balance and provisional lifecycle verified.\n";
