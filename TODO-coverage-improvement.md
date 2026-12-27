# Coverage improvement batch

## Scope and acceptance criteria

- [ ] D1: Add isolated behavioral tests for Docker discovery ownership signatures, filesystem safety, metadata, container response parsing, image reference normalization, and literal template handling.
- [ ] Z1: Expand ZFS manager tests for validation boundaries, CLI result/error handling, state detection, property drift, idempotent apply, scheduled snapshot retention, scrub lifecycle, and CLI entry points.
- [ ] C1: Review crypttab uncovered branches and add meaningful parser/reconciliation failure and no-op tests.
- [ ] B1: Review backup verification uncovered branches and add meaningful adapter/configuration/failure tests.
- [ ] Final: Run focused tests and `make check`; inspect complete diff; open focused PRs; verify latest-head CI before merging; remove temporary branches and this ledger only after all acceptance criteria are met.

## Constraints

- Tests use temporary paths and synthetic fixtures only; no real Docker daemon, ZFS devices, backup repositories, credentials, or deployments.
- Preserve read-only discovery, no-op behavior, secrets protection, and ZFS non-destructive guarantees.
- Do not add coverage-only assertions or weaken existing tests.
- Current baseline from main CI commit `97a4ca8a01448fe267296e653c098de0b6bc7dc2`: 84% line coverage, 2,705 passing tests.
- Full local checkout/test execution is currently unavailable through the GitHub connector; CI is required to validate each PR.
