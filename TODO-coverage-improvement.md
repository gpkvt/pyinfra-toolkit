# Coverage improvement batch

## Scope and acceptance criteria

- [ ] D1: Add isolated behavioral tests for Docker discovery ownership signatures, filesystem safety, metadata, container response parsing, image reference normalization, and literal template handling.
- [ ] Z1: Expand ZFS manager tests for validation boundaries, CLI result/error handling, state detection, property drift, idempotent apply, scheduled snapshot retention, scrub lifecycle, and CLI entry points.
- [ ] C1: Add meaningful crypttab parser, block-identity, keyfile safety, and reconciliation failure tests.
- [ ] B1: Add meaningful backup-verification adapter, account-selection, backend validation, timeout/failure and environment-isolation tests.
- [ ] Final: Run focused tests and `make check`; inspect complete diffs; open focused PRs; verify latest-head CI before merging; remove temporary branches and this ledger only after all acceptance criteria are met.

## Constraints

- Use temporary paths and synthetic fixtures only; no real Docker daemon, ZFS devices, crypt devices, backup repositories, credentials, or deployments.
- Preserve read-only discovery, no-op behavior, secrets protection, and ZFS/crypttab non-destructive guarantees.
- Do not add coverage-only assertions or weaken existing tests.
- Baseline from main CI commit `97a4ca8a01448fe267296e653c098de0b6bc7dc2`: 84% line coverage, 2,705 passing tests.
- No local repository checkout/runtime is available through the connector; CI is required to validate each PR.
