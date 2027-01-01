# Coverage improvement batch

## Scope and acceptance criteria

- [ ] D1: Add isolated behavioral tests for Docker discovery ownership signatures, filesystem safety, metadata, container response parsing, image reference normalization, and literal template handling. Discovery and wizard tests are merged, the latter in [PR #883](https://github.com/gpkvt/pyinfra-toolkit/pull/883). Implemented, awaiting merge: `scripts/docker/_common.py` prompt, vault and refusal paths in `tests/test_docker_wizard_prompt_coverage.py` (89% to 98%; the rest is an import fallback, unreachable defensive checks and source-edit branches tested in `fix/source-edit-offsets`). `scripts/docker/_validation.py` is covered by `tests/test_docker_validation_coverage.py`.
- [ ] Z1: Expand ZFS manager tests for validation boundaries, CLI result/error handling, state detection, property drift, idempotent apply, scheduled snapshot retention, scrub lifecycle, and CLI entry points. Merged in [PR #882](https://github.com/gpkvt/pyinfra-toolkit/pull/882) and [PR #886](https://github.com/gpkvt/pyinfra-toolkit/pull/886). Remaining: review uncovered branches in `helpers/zfs_manager.py` (95%) and `tasks/zfs.py` (83%).
- [ ] Final: Run focused tests and `make check`; inspect complete diff; open focused PRs; verify latest-head CI before merging; remove temporary branches and this ledger only after all acceptance criteria are met.

## Completed

- C1: crypttab parser and reconciliation tests merged in [PR #885](https://github.com/gpkvt/pyinfra-toolkit/pull/885); `helpers/crypttab_config.py` is at 100% line and branch coverage.
- B1: backup verification tests merged in [PR #884](https://github.com/gpkvt/pyinfra-toolkit/pull/884); `helpers/backup_verify.py` is at 100% line and branch coverage.

## Constraints

- Tests use temporary paths and synthetic fixtures only; no real Docker daemon, ZFS devices, backup repositories, credentials, or deployments.
- Preserve read-only discovery, no-op behavior, secrets protection, and ZFS non-destructive guarantees.
- Do not add coverage-only assertions or weaken existing tests.
- Historical baseline from main CI commit `97a4ca8a01448fe267296e653c098de0b6bc7dc2`: 84% line coverage, 2,705 passing tests. Latest measured main coverage artifact for `e24106c63765fb6f331a03181258eebfd7211e1a`: 91.91% line coverage and 86.41% branch coverage. The increase includes work already merged before this batch; this is the current baseline for subsequent comparisons.
- Full local checkout/test execution is unavailable through the GitHub connector; CI must validate each PR.
