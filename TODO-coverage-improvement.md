# Coverage improvement batch

## Scope and acceptance criteria

- [ ] D1: Add isolated behavioral tests for Docker discovery ownership signatures, filesystem safety, metadata, container response parsing, image reference normalization, and literal template handling. In progress: wizard preview/write/no-op/cancel/stale-input and CLI guard tests added in PR branch `test/docker-wizard-coverage`; discovery tests already cover ownership, metadata, container rows, image references and literal templates.
- [ ] Z1: Expand ZFS manager tests for validation boundaries, CLI result/error handling, state detection, property drift, idempotent apply, scheduled snapshot retention, scrub lifecycle, and CLI entry points.
- [ ] C1: Review crypttab uncovered branches and add meaningful parser/reconciliation failure and no-op tests.
- [ ] B1: Review backup verification uncovered branches and add meaningful adapter/configuration/failure tests.
- [ ] Final: Run focused tests and `make check`; inspect complete diff; open focused PRs; verify latest-head CI before merging; remove temporary branches and this ledger only after all acceptance criteria are met.

## Constraints

- Tests use temporary paths and synthetic fixtures only; no real Docker daemon, ZFS devices, backup repositories, credentials, or deployments.
- Preserve read-only discovery, no-op behavior, secrets protection, and ZFS non-destructive guarantees.
- Do not add coverage-only assertions or weaken existing tests.
- Historical baseline from main CI commit `97a4ca8a01448fe267296e653c098de0b6bc7dc2`: 84% line coverage, 2,705 passing tests. Latest measured main coverage artifact for `e24106c63765fb6f331a03181258eebfd7211e1a`: 91.91% line coverage and 86.41% branch coverage. The increase includes work already merged before this batch; this is the current baseline for subsequent comparisons.
- Full local checkout/test execution is unavailable through the GitHub connector; CI must validate each PR.
