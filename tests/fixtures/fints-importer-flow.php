<?php
namespace App\StepFunction;

require '/vendor/autoload.php';
require '/app/RunImportBatched.php';

function checkFlow(bool $condition, string $reason): void
{
    if (!$condition) {
        throw new \RuntimeException($reason);
    }
}

function importFlow(string $url, string $token, string $id, array $bank, array $pending,
    array $transactions, bool $batched): string
{
    global $session, $twig, $automate_without_js;
    $session = new \Symfony\Component\HttpFoundation\Session\Session(
        new \Symfony\Component\HttpFoundation\Session\Storage\MockArraySessionStorage());
    $session->start();
    $twig = new \Twig\Environment(new \Twig\Loader\FilesystemLoader('/app/public/html'));
    $session->set('firefly_url', $url);
    $session->set('firefly_access_token', $token);
    $session->set('firefly_account', $id);
    $session->set('transactions_to_import', serialize($transactions));
    $session->set('num_transactions_processed', 0);
    $session->set('import_messages', serialize([]));
    $session->set('persistedFints', 'synthetic-persistence');
    $session->set('pyinfra_bank_snapshot', $bank);
    $session->set('pyinfra_provisional_snapshot', $pending);
    $automate_without_js = !$batched;
    if ($batched && count($transactions) > 0) {
        ob_start();
        try {
            RunImportBatched();
        } finally {
            ob_end_clean();
        }
        checkFlow($session->get('num_transactions_processed') === count($transactions),
            'Booked batch did not finish before completion');
        checkFlow($session->get('import_messages') === serialize([]),
            'Booked batch reported an unexpected failure');
    }
    ob_start();
    try {
        RunImportBatched();
        return ob_get_contents();
    } finally {
        ob_end_clean();
    }
}

function flowEntries(callable $api, string $id): array
{
    $entries = [];
    foreach (PyinfraRows($api, 'accounts/' . $id . '/transactions') as $row) {
        foreach ($row['attributes']['transactions'] as $entry) {
            $entries[] = $entry;
        }
    }
    return $entries;
}

$token = getenv('FINTS_TEST_TOKEN');
$host = getenv('FINTS_TEST_APP');
checkFlow(is_string($token) && $token !== '' && is_string($host) && $host !== '', 'Missing synthetic test configuration');
putenv('PYINFRA_FINTS_BANK_SYNC=effective');
$url = 'http://' . $host . ':8080';
$api = PyinfraApi($url, $token);
$day = date('Y-m-d');
$account = $api('POST', 'accounts', ['name' => 'Synthetic importer flow account', 'type' => 'asset',
    'account_role' => 'defaultAsset', 'currency_code' => 'EUR', 'active' => true, 'include_net_worth' => true,
    'opening_balance' => '900.00', 'opening_balance_date' => $day])['data'];
$id = (string)$account['id'];
$bank = ['iban' => '', 'currency' => 'EUR', 'booked' => 120000, 'pending' => 100000,
    'available' => 180000, 'captured_at' => 1, 'timestamp' => '2000-01-01 00:00:00'];
$pending = [['date' => (new \DateTimeImmutable($day))->modify('+2 days')->format('Y-m-d'),
    'amount' => -1000, 'name' => 'Synthetic provisional merchant',
    'description' => 'Pending purchase', 'reference' => 'SYNTHETIC-E2E-1', 'counterparty' => '']];
$transaction = (new \Fhp\Model\StatementOfAccount\Transaction())
    ->setBooked(true)->setCreditDebit('debit')->setAmount(20.0)
    ->setValutaDate(new \DateTime($day))->setBookingDate(new \DateTime($day))
    ->setName('Synthetic booked merchant')->setAccountNumber('')->setBookingText('Booked purchase')
    ->setDescription1('Booked purchase')->setStructuredDescription(['SVWZ' => 'Booked purchase', 'CURR' => 'EUR'])
    ->setIsStorno(false);

$html = importFlow($url, $token, $id, $bank, $pending, [$transaction], false);
checkFlow(str_contains($html, 'verified; balance corrected') && str_contains($html, '2 transactions in this import:'),
    'First importer completion did not confirm both transaction types');
checkFlow(str_contains($html, 'Booked transactions imported: 1;'), 'First booked transaction count');
checkFlow(str_contains($html, 'Provisional transactions imported: 1;') && str_contains($html, 'already imported or converted: 0;'),
    'First importer completion misreported provisional counts');
checkFlow(PyinfraAccount($api, $id, $bank)['amount'] === 100000, 'First importer flow balance');
$entries = flowEntries($api, $id);
$booked = array_values(array_filter($entries, fn($entry) => $entry['type'] === 'withdrawal' && $entry['tags'] !== ['fints-provisional']));
$provisional = array_values(array_filter($entries, fn($entry) => $entry['tags'] === ['fints-provisional']));
$corrections = array_values(array_filter($entries, fn($entry) => $entry['tags'] === ['fints-bank-balance']));
checkFlow(count($booked) === 1 && PyinfraCents($booked[0]['amount']) === 2000, 'Booked entry was not imported');
checkFlow(count($provisional) === 1 && $provisional[0]['type'] === 'withdrawal' && PyinfraCents($provisional[0]['amount']) === 1000, 'Provisional entry was not imported');
checkFlow(count($corrections) === 0 && PyinfraCents(PyinfraAccount($api, $id, $bank)['opening_balance']) === 103000 &&
    substr($provisional[0]['date'], 0, 10) === $day &&
    json_decode($provisional[0]['notes'], true)['item']['date'] === $pending[0]['date'] &&
    str_contains($html, 'Opening balance: 900.00') && str_contains($html, '1030.00'),
    'Opening balance was not computed after booked and future-dated provisional imports');

// Repeat through the browser's batched import path. Firefly reports a duplicate for the booked transaction.
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction], true);
checkFlow(str_contains($html, 'verified; no balance correction needed'), 'Repeat importer balance was not verified');
checkFlow(str_contains($html, 'Booked transactions imported: 0;') && str_contains($html, 'already imported (duplicates): 1;'), 'Booked duplicate count');
checkFlow(str_contains($html, 'Provisional transactions imported: 0;') && str_contains($html, 'already imported or converted: 1;'),
    'Repeat importer completion did not report the provisional duplicate');
checkFlow(PyinfraAccount($api, $id, $bank)['amount'] === 100000, 'Repeat importer flow changed the balance');
checkFlow(count(flowEntries($api, $id)) === count($entries), 'Repeat importer created extra entries');

// The reported provisional net amount is already the full account balance.
$bank['booked'] = 150000;
$bank['available'] = 200000;
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction], true);
checkFlow(str_contains($html, 'verified; no balance correction needed') &&
    str_contains($html, 'Bank target: 1000.00 (bank provisional net amount)') &&
    str_contains($html, 'Provisional net amount (balance target): 1000.00') &&
    str_contains($html, 'Balance policy: provisional-net-only; transaction mode: effective; Firefly account ID: ' . $id) &&
    !str_contains($html, 'Retrieved provisional sum differs'),
    'Booked and available amounts must not affect effective target');
checkFlow(PyinfraAccount($api, $id, $bank)['amount'] === 100000, 'Actual importer mismatched snapshot balance');
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction], true);
checkFlow(str_contains($html, 'verified; no balance correction needed') && PyinfraAccount($api, $id, $bank)['amount'] === 100000,
    'Mismatched snapshot repeat must be idempotent');

// The same purchase now appears in the booked statement, while the bank still
// returns it in the provisional response. It must not be booked twice.
$posted = (new \Fhp\Model\StatementOfAccount\Transaction())
    ->setBooked(true)->setCreditDebit('debit')->setAmount(10.0)
    ->setValutaDate(new \DateTime($day))->setBookingDate(new \DateTime($day))
    ->setName('Synthetic provisional merchant')->setAccountNumber('')->setBookingText('Booked pending purchase')
    ->setDescription1('Booked pending purchase')->setStructuredDescription(['SVWZ' => 'Booked pending purchase',
        'CURR' => 'EUR', 'EREF' => 'SYNTHETIC-E2E-1'])->setIsStorno(false);
$bank['booked'] = 130000;
$bank['pending'] = 99000;
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction, $posted], true);
checkFlow(str_contains($html, 'already booked') && str_contains($html, 'obsolete provisional transactions removed: 1.'), 'Booked replacement was not reported');
$entries = flowEntries($api, $id);
$withdrawals = array_values(array_filter($entries, fn($entry) => $entry['type'] === 'withdrawal'));
checkFlow(count($withdrawals) === 2 && count(array_filter($withdrawals, fn($entry) =>
    in_array('fints-provisional', $entry['tags'], true))) === 0, 'Booking left duplicate provisional purchase');
checkFlow(PyinfraAccount($api, $id, $bank)['amount'] === 99000, 'Direct balance after booking');
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction, $posted], true);
checkFlow(str_contains($html, 'verified; no balance correction needed') && count(flowEntries($api, $id)) === count($entries),
    'Booked repeat with stale provisional response is idempotent');

$bank['pending'] = null;
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction, $posted], true);
checkFlow(str_contains($html, 'Bank provisional net amount unavailable') &&
    PyinfraAccount($api, $id, $bank)['amount'] === 99000 && count(flowEntries($api, $id)) === count($entries),
    'Missing final balance never falls back to booked balance');

// The other enabled import mode must use exactly the same bank field.
putenv('PYINFRA_FINTS_BANK_SYNC=booked');
$bank['pending'] = 98000;
$bank['booked'] = 150000;
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction, $posted], true);
checkFlow(str_contains($html, 'Balance policy: provisional-net-only; transaction mode: booked; Firefly account ID: ' . $id) &&
    str_contains($html, 'Bank target: 980.00 (bank provisional net amount)') &&
    str_contains($html, 'Provisional net amount (balance target): 980.00') &&
    PyinfraAccount($api, $id, $bank)['amount'] === 98000 && count(flowEntries($api, $id)) === count($entries),
    'Booked mode imports no provisional entries and uses the same direct balance target');
$html = importFlow($url, $token, $id, $bank, $pending, [$transaction, $posted], true);
checkFlow(str_contains($html, 'verified; no balance correction needed'), 'Booked mode repeats without adjustment');

echo "Actual FinTS importer booked/provisional ordering and duplicate completion verified.\n";
