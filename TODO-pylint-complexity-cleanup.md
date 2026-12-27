# TODO: Pylint complexity cleanup

## Goal and acceptance criteria

Remove every repository-wide diagnostic emitted by `make lint-advisory` for R0911, R0912, R0913, R0914, R0915 and R0917. Do not suppress these diagnostics, change thresholds, or weaken pre-commit/CI. Preserve behavior and public interfaces unless a compatibility-preserving adapter is appropriate.

For every refactor:
- inspect all callers, tests, fixtures, mocks and documentation before changing signatures or dispatch;
- add/retain behavioral regression coverage for success, failure, no-op and side-effect boundaries;
- preserve deployment idempotency, dry-run safety, data protection and secret handling;
- run focused tests and Pylint on touched files before CI;
- resolve every required PR check before merge.

Final acceptance:
- `make lint-advisory` exits 0 with no diagnostics;
- required pre-commit, full pytest, compile and strict documentation checks pass;
- full `make check` passes;
- all PRs are merged, temporary branches and this tracking ledger are removed.

## Work items

| ID | Scope / affected files | Related PR | Status |
|---|---|---:|---|
| PYL-01 | Manager orchestration, CLI, inventory and configuration complexity: `apps/pyinfra-manager/backend/manager.py`, `manager_edit.py`, `manager_support.py` | #780 | In progress; tests and pre-commit need repair |
| PYL-02 | Manager AI request/cancellation APIs and tests: `manager_ai.py`, `tests/test_manager_ai.py` | #786, #828 | #828 merged; #786 outstanding |
| PYL-03 | Manager static analysis, description enrichment and mapping edits: `manager_support.py`, `manager_description.py`, `tests` | #791, #785, #790 | #785 and #790 merged; #791 outstanding |
| PYL-04 | Backup configuration, verification and recorded health: `helpers/backup_config.py`, `helpers/backup_verify.py`, `helpers/recorded_health.py`, `tasks/workstation/backup.py` | #783, #784, #798, #818 | #784 and #818 merged; #798 and #783 still outstanding; #783 regression tests pass but pre-commit needs repair |
| PYL-05 | Crypttab and rclone crypt APIs/planning: `helpers/crypttab_config.py`, `helpers/rclone_crypt.py`, `tasks` | #787, #788 | #787 and #788 merged |
| PYL-06 | Portable preferences, editor profiles and Fontconfig: `helpers/portable_preferences.py`, `helpers/editor_profiles.py`, `helpers/fontconfig_preferences.py` | #781, #800 | #800 merged; #781 outstanding |
| PYL-07 | Systemd and NetworkManager planning/lifecycle: `helpers/systemd_units.py`, `helpers/network_profiles.py`, `tasks/systemd_units.py` | #819, #820, #823 | #819 merged; #820/#823 outstanding |
| PYL-08 | Configuration validation helpers: cron, Docker, local files and systemd: `helpers/cron_config.py`, `helpers/docker_service_config.py`, `helpers/local_files.py`, `helpers/systemd_units.py` | #799 | Outstanding; tests/pre-commit failures |
| PYL-09 | APT source/package deployment and synchronization: `scripts/apt_sources_sync.py`, `scripts/sync-apt.py`, `tasks` | #794, #803, #822 | #803 and #822 merged; #794 outstanding |
| PYL-10 | Sync collector and CLI complexity: `scripts/sync-all.py`, `scripts/sync-flatpak.py`, `scripts/sync-systemd.py`, `scripts/sync-ufw.py`, `scripts/sync-preferences.py`, `scripts/sync-vscodium.py` | #795, #802, #804, #805, #806, #813, #814, #817, #827 | #802, #804, #805, #806, #813, #817, #827 merged; #795/#814 outstanding |
| PYL-11 | Docker helper/configuration orchestration: `scripts/docker/_common.py`, `scripts/docker/_service_config.py` | #782, #793, #799 | #793 merged; #782 needs further module extraction and required lint repair; #799 outstanding |
| PYL-12 | Syncthing, upstream freshness and ZFS helpers: `helpers/syncthing_config.py`, `helpers/upstream_freshness.py`, `helpers/zfs_manager.py` | #789, #813, #778 | #778, #789 and #813 merged |
| PYL-13 | Samba session and MPD tests: `tests/test_samba_session.py`, `tests/test_mpd.py`, `tests/test_mpd_acl.py` | #815, #829, #830, #832 | #815, #829, #830 and #832 merged |
| PYL-14 | Remaining test fixture/parameter complexity: `tests/test_deploy.py`, `tests/test_backup_helper_coverage.py`, `tests/test_docker_service_validation_edges.py`, `tests/test_fints_bank_snapshot.py`, `tests/test_installer.py`, `tests/test_standalone_task_edges.py`, `tests/test_sync_cli_edges.py`, `tests/test_sync_common.py`, `tests/test_sync_system_cosmic_edges.py`, `tests/test_sync_vscodium.py` | #831, #833 | #827, #831 and #833 merged; recheck remaining diagnostics after integration |

## Verification baseline and known regressions

- A CI advisory run on the MPD ACL refactor reported 140 complexity diagnostics across the listed modules/tests. Re-run on the latest main after each batch; this count is historical, not a current-main count.
- CI failures observed during this work include malformed/duplicated MPD ACL test content, unused test helper arguments, undefined VSCodium/deploy test references, and Samba fake-host command dispatch. Fix root causes and retain all assertions.
- Existing PRs are independent branches based on different main revisions. Reconcile each against current main and inspect changed-file overlap before merging.
- Do not merge any PR with failing required checks or use force-merge/bypass.

## Completion evidence

Merged this response: #790, #800, #803, #806, #807, #813, #815, #817, #818, #819, #827, #828, #829, #830, #831, #832. Earlier completed: #785, #788, #793, #802, #804, #805, #822, #826, #833. #782 and #786 remain blocked on refactor/test repairs; #783, #780, #781, #784 etc. must be reconciled against latest main. Record final advisory output and full check results here as work is completed. Remove this ledger from main only after every item and final verification is complete.
