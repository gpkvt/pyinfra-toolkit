# TODO: Pylint complexity cleanup

Temporary work ledger for eliminating every advisory Pylint complexity finding in the CI log supplied on 2026-12-27. Keep active across focused PRs; delete only after all findings are resolved and final quality checks pass.

## Acceptance criteria

- [ ] Every reported R0911 (returns), R0912 (branches), R0913 (arguments), R0914 (locals), R0915 (statements), and R0917 (positional arguments) finding is fixed through meaningful function decomposition, cohesive parameter/config objects, or clearer test structure.
- [ ] Do not add Pylint suppressions, lower thresholds, reclassify findings, weaken tests, or change behavior merely to appease lint.
- [ ] Keep public interfaces and deployment behavior compatible unless a focused change is justified and documented.
- [ ] Add/adjust behavior-focused regression tests where refactoring risks semantics; cover validation, errors, dry-run, idempotency, security and data preservation for relevant paths.
- [ ] Run focused tests, pre-commit, and final `make check`; verify required PR CI on the latest head SHA.
- [ ] Review all diffs and remove this temporary ledger only when all findings and final verification are complete.

## Workstreams / warning inventory

### Pyinfra Manager application
- [ ] `apps/pyinfra-manager/backend/manager.py`: replace_setting (R0911), save_settings (R0914), discover_tasks (R0914), comprehension_hosts (R0911/R0912), inventory_targets (R0912), main (R0914/R0912/R0915).
- [ ] `manager_ai.py`: two six-argument APIs (R0913/R0917).
- [ ] `manager_description.py`: populate_descriptions (R0913/R0917/R0914/R0912/R0915).
- [ ] `manager_edit.py`: main edit flow (R0914).
- [ ] `manager_grounding.py`: functions at reported lines 27, 267, 342, 379, 431 (R0912/R0914).
- [ ] `manager_literals.py`: literal discovery (R0911).
- [ ] `manager_support.py`: local_advice (R0913/R0917/R0914/R0911/R0912/R0915), observed_configuration (R0912), project_dependencies (R0914), settings_source (R0911).

### Backup, config and system helpers
- [ ] `helpers/backup_config.py`: two multi-argument helpers (R0913/R0917), second also R0914.
- [ ] `helpers/backup_verify.py`: three multi-argument helpers (R0913/R0917); verify helper also R0914; final helper R0913/R0917/R0914/R0911.
- [ ] `helpers/browser_resources.py`: resource handler (R0914).
- [ ] `helpers/cosmic_outputs.py`: output selection (R0911).
- [ ] `helpers/cron_config.py`: config parser (R0914/R0912).
- [ ] `helpers/crypttab_config.py`: two multi-argument config helpers (R0913/R0917), first also R0914.
- [ ] `helpers/docker_service_config.py`: config validation (R0911/R0912).
- [ ] `helpers/editor_environment.py`: environment discovery (R0914).
- [ ] `helpers/editor_profiles.py`: profile parsing and merge functions (R0912/R0914).
- [ ] `helpers/fontconfig_preferences.py`: three functions (R0911/R0914/R0912).
- [ ] `helpers/github_repositories.py`: repository lookup (R0911).
- [ ] `helpers/inspection_inventory.py`: inventory inspection (R0914).
- [ ] `helpers/local_files.py`: local file handling (R0911).
- [ ] `helpers/mpd_acl.py`: ACL helper (R0913/R0917).
- [ ] `helpers/network_profiles.py`: profile functions (R0912).
- [ ] `helpers/portable_preferences.py`: multiple return-heavy helpers and large preference handlers (R0911/R0912/R0914/R0915).
- [ ] `helpers/rclone_crypt.py`: crypto helper (R0913/R0917).
- [ ] `helpers/recorded_health.py`: result handling and parser (R0911/R0914/R0912/R0915).
- [ ] `helpers/samba_session.py`: session parser (R0915).
- [ ] `helpers/syncthing_config.py`: parser and config validation (R0912/R0914).
- [ ] `helpers/systemd_units.py`: unit validation (R0912).
- [ ] `helpers/upstream_freshness.py`: dataclass/helper APIs and large freshness handlers (R0913/R0917/R0914).
- [ ] `helpers/zfs_manager.py`: validation and state collection (R0914/R0912/R0915/R0912); validation refactor is PR #779.

### Scripts, tasks and shared Docker code
- [ ] `scripts/apt_sources_sync.py`: helper APIs and command flow (R0913/R0917/R0911/R0914/R0912).
- [ ] `scripts/audit-config.py`: audit flow (R0912).
- [ ] `scripts/config-backup.py`: timer/dispatch flows (R0912).
- [ ] `scripts/docker/_common.py`: secret API, source update, secret generation/config validation, secret prompting, and main flow (R0913/R0917/R0914/R0912/R0915).
- [ ] `scripts/docker/_service_config.py`: service configuration API (R0913/R0917).
- [ ] `scripts/sync-all.py`: orchestration and CLI selection (R0912/R0915).
- [ ] `scripts/sync-apt.py`: sync flow (R0914).
- [ ] `scripts/sync-cups.py`: sync flow (R0912).
- [ ] `scripts/sync-desktop.py`: sync flow (R0914/R0912).
- [ ] `scripts/sync-flatpak.py`: sync flow (R0914).
- [ ] `scripts/sync-preferences.py`: sync flow (R0914/R0912/R0915).
- [ ] `scripts/sync-syncthing.py`, `sync-systemd.py`, `sync-ufw.py`: sync flows (R0914).
- [ ] `scripts/sync_common.py`: shared helper (R0911).
- [ ] `tasks/apt.py`: task config handling (R0912).
- [ ] `tasks/system.py`: system task flow (R0914).
- [ ] `tasks/workstation/backup.py`: backup API and orchestration (R0913/R0917/R0914).

### Tests
- [ ] `tests/test_backup_helper_coverage.py`: fixture/helper API (R0913/R0917).
- [ ] `tests/test_installer.py`: test case argument structure (R0917).
- [ ] `tests/test_manager_ai.py`: large test case (R0914).
- [ ] `tests/test_mpd.py`: test helper and case (R0913/R0917/R0914).
- [ ] `tests/test_mpd_acl.py`: test case (R0914).
- [ ] `tests/test_samba_session.py`: three return-heavy fixture/helper functions (R0911).
- [ ] `tests/test_standalone_task_edges.py`, `test_sync_cli_edges.py`, `test_sync_common.py`, `test_sync_system_cosmic_edges.py`: parameterized test structures (R0913/R0917).
- [ ] `tests/test_sync_vscodium.py`: large test case (R0914/R0915).

## Progress

- [x] Inventory reviewed from full Pylint output (219 findings, six complexity rule families).
- [x] ZFS validator split into focused validation helpers in PR #779.
- [ ] Remaining production modules refactored in focused PRs.
- [ ] Test-only complexity refactors completed.
- [ ] Full advisory Pylint output has zero complexity findings.
- [ ] Final quality gate, latest PR CI and cleanup verified.
