<?php
// Exercise the exact patched upstream blocks without a database or credentials.
set_error_handler(static function ($severity, $message, $file, $line): never {
    throw new ErrorException($message, 0, $severity, $file, $line);
});

final class Account
{
    public ?object $accountType;

    public function __construct(public ?int $id = null, public ?string $name = null, ?string $type = null)
    {
        $this->accountType = $type === null ? null : (object)['type' => $type];
    }
}

final class Log
{
    public static function debug(string $message): void {}
    public static function warning(string $message): void {}
}

enum TransactionTypeEnum: string
{
    case RECONCILIATION = 'Reconciliation';
    case WITHDRAWAL = 'Withdrawal';
}

final class Validator
{
    public ?Account $source = null;

    // SOURCE_METHOD
}

final class FakeRepository
{
    public int $cashCalls = 0;
    public int $reconciliationCalls = 0;

    public function getCashAccount(): Account
    {
        ++$this->cashCalls;
        return new Account(2, 'Cash', 'Cash account');
    }

    public function getReconciliation(Account $asset): Account
    {
        if ($asset->accountType->type !== 'Asset account') {
            throw new LogicException('Expected an asset account');
        }
        ++$this->reconciliationCalls;
        return new Account(3, 'Reconciliation', 'Reconciliation account');
    }
}

final class Factory
{
    public function __construct(private FakeRepository $accountRepository) {}

    public function resolve(?Account $sourceAccount, ?Account $destinationAccount, TransactionTypeEnum $type): array
    {
        $type = (object)['type' => $type->value];
        // FACTORY_BLOCK
        return [$sourceAccount, $destinationAccount];
    }

    private function reconciliationSanityCheck(?Account $source, ?Account $destination): array
    {
        if ($source instanceof Account && $destination instanceof Account) {
            return [$source, $destination];
        }
        return $destination === null
            ? [$source, $this->accountRepository->getReconciliation($source)]
            : [$this->accountRepository->getReconciliation($destination), $destination];
    }
}

function check(bool $condition, string $reason): void
{
    if (!$condition) {
        throw new LogicException($reason);
    }
}

$asset = new Account(1, 'Asset', 'Asset account');
$repository = new FakeRepository();
$factory = new Factory($repository);
$validator = new Validator();
switch ($argv[1]) {
    case 'positive':
        $placeholder = new Account();
        $validator->setSource($placeholder);
        check($validator->source === $placeholder, 'placeholder remains available for validation');
        [$source, $destination] = $factory->resolve(null, $asset, TransactionTypeEnum::RECONCILIATION);
        check($source->accountType->type === 'Reconciliation account' && $destination === $asset &&
            $repository->cashCalls === 0 && $repository->reconciliationCalls === 1, 'positive reconciliation');
        break;
    case 'negative':
        [$source, $destination] = $factory->resolve($asset, null, TransactionTypeEnum::RECONCILIATION);
        check($source === $asset && $destination->accountType->type === 'Reconciliation account' &&
            $repository->cashCalls === 0 && $repository->reconciliationCalls === 1, 'negative reconciliation');
        break;
    case 'ordinary':
        [$source, $destination] = $factory->resolve($asset, null, TransactionTypeEnum::WITHDRAWAL);
        check($source === $asset && $destination->accountType->type === 'Cash account' &&
            $repository->cashCalls === 1 && $repository->reconciliationCalls === 0, 'ordinary cash fallback');
        break;
    case 'existing':
        $reconciliation = new Account(3, 'Reconciliation', 'Reconciliation account');
        $validator->setSource($asset);
        check($validator->source === $asset, 'real source retained');
        [$source, $destination] = $factory->resolve($asset, $reconciliation, TransactionTypeEnum::RECONCILIATION);
        check($source === $asset && $destination === $reconciliation &&
            $repository->cashCalls === 0 && $repository->reconciliationCalls === 0, 'existing accounts retained');
        break;
    case 'null-source':
        $validator->setSource(null);
        check($validator->source === null, 'null source remains null');
        break;
    default:
        throw new LogicException('Unknown test scenario');
}
