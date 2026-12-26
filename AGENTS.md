# Repository instructions

These requirements apply throughout the repository. pyinfra-toolkit uses Python 3.12+ and pyinfra to manage Debian and Ubuntu systems. Prioritize reliability, security, idempotency, maintainability and deployment performance.

## Autonomous execution and completion

- Once a task is authorized, complete all agreed steps within scope without repeated approval. Continue across implementation, tests, fixes, PR creation and any authorized merges.
- Intermediate milestones, successful PR creation, pending CI and unavailable local tools are not reasons to terminate execution. Distinguish verification limitations from genuine blockers; attempt feasible alternative checks without weakening quality gates.
- Continue independent workstreams when another workstream is blocked. Make reasonable reversible decisions independently and disclose them in the final report.
- Progress updates must not end execution or require another user message. Never finish with only an acknowledgment, plan, intermediate status or promise to continue later.
- Before finishing, compare actual results against every authorized requirement and complete remaining feasible work. Do not silently substitute reduced functionality or treat an initial implementation as completion.
- Stop affected work only when indispensable information, missing authorization, consequential unresolved risk or another genuine blocker prevents safe progress. Explain the specific blocker and alternatives attempted; never invent completion or test results.
- Provide a consolidated completion report with verified PR links, checks, outstanding requirements and independent decisions. Do not promise background work.

## Persistent task lists and batched implementation

- For long or multi-part authorized work (especially across multiple PRs or sessions), create a temporary Markdown task ledger before implementation. Use a descriptive name such as `TODO-<workstream>.md` in the repository workspace. Persist it on the active work branch, or on a dedicated tracking branch linked from the relevant PRs when work spans branches. Do not rely on chat history, process memory or an ephemeral local directory as the only copy. Keep the ledger free of secrets and private inventory.
- Reconcile an existing ledger against the current default branch, open PRs and the latest user requirements before resuming; reuse it rather than starting an incomplete replacement. Record every original requirement, newly discovered prerequisite, regression and unfinished follow-up with a stable task ID. Split broad tasks into independently verifiable subtasks without losing the parent acceptance criteria.
- For each task record the desired behavior and scope, current implementation and gaps, affected files, helpers and callers, configuration schema and defaults, compatibility and migration requirements, dependencies, implementation steps, idempotency, dry-run and security/data-preservation constraints, required tests and documentation, explicit acceptance criteria, status, and relevant commit/PR and verification evidence. Mark unknown details for investigation and fill them in before implementing; do not treat assumptions as verified facts.
- Use the ledger as the authoritative execution checklist. Update it after each substantive change and before switching branches, pausing or ending a session. Track pending, in-progress, blocked and implemented-awaiting-verification work explicitly; record blockers and continue independent tasks. Persist all unfinished requirements even when an initial implementation or PR exists.
- Remove an item from the outstanding list only when its full acceptance criteria are met (implementation, integration, tests, documentation and applicable verification), or when it is demonstrably obsolete or superseded. Record the disposition, reason and evidence in a completed/obsolete section so the original scope remains auditable. Never drop a task merely because it is difficult, partially implemented, awaiting a merge or check, or no longer mentioned in chat. Reopen items if subsequent review reveals a gap.
- Once a TODO is fully completed, remove it from the active/outstanding TODO list rather than leaving it marked done there. If an audit trail is useful, move its summary and completion evidence to a separate completed/archive section; keep the active list focused only on unfinished work.
- During an authorized multi-task batch, defer CI monitoring, reruns, CI-only fixes and the full `make check` gate until all feasible functional implementation is ready. Do not stop implementation to chase intermediate CI failures. Keep writing regression tests, reviewing diffs and running feasible focused checks, especially for correctness, security and data safety. Use draft or unmerged PRs as appropriate and record deferred checks explicitly. If a supported CI-skip mechanism is used on intermediate commits, ensure a normal CI-eligible final revision; automatic CI runs may still occur. Do not disable workflows, weaken tests, bypass required checks or merge unverified changes merely to defer CI.
- Once implementation is ready, run the deferred full quality gate and CI on the latest relevant revisions, resolve failures and recheck affected changes. Track any remaining integration, verification or authorized merge work in the ledger until complete. A genuine blocker affecting one task must not prevent final verification of independent ready work; retain the blocked item and its reason.
- Before declaring the batch complete, reconcile the ledger against the original scope, actual code, tests, documentation and PR/CI state. Report any remaining blockers or deferred verification accurately. Delete the temporary ledger only when all tasks are fully completed or demonstrably obsolete and final verification and any authorized merges are accounted for. Preserve it across sessions if anything remains outstanding; do not introduce permanent scratch documents into the default branch.

## Repository workflow

- Inspect the current default branch, relevant implementation, existing helpers, tests and open pull requests before making changes.
- Make focused changes through pull requests; never commit directly to the default branch. Avoid duplicate PRs and unrelated changes.
- Treat working branches as temporary: after a PR is merged or closed without further work, delete its head branch and verify deletion. Do not delete the default branch, a branch used by an open PR, or a branch with unmerged work still needed; retain only branches with a clear ongoing purpose and record why they remain.
- Verify required checks before merging. The batched implementation procedure permits deferring CI until implementation is ready, not bypassing required checks or weakening branch protection.
- Distinguish proposed, committed, tested and merged changes; report only verified results.

## Idempotency and dry runs

- Every deployment task must be idempotent. Repeated deployments with unchanged configuration and external state must report zero changes.
- Compare actual and desired state before scheduling or executing mutations. Prefer native idempotent pyinfra operations and use `_if` where appropriate.
- Avoid unconditional `server.shell` operations. Custom commands must determine whether a mutation is needed and report actual changes accurately.
- Account for stale facts and state changes caused by earlier operations in the same deployment.
- Dry runs must not mutate the target, including during fact gathering or operation preparation. Do not pull images, write files, restart services or alter configuration during a dry run.
- Avoid unnecessary file rewrites, service reloads and restarts, package operations and container recreation.

## Performance

- Minimize redundant facts, subprocesses, SSH calls and network requests. Batch related read-only checks and reuse facts when safe.
- Prefer inexpensive reliable checks, native pyinfra operations and existing repository helpers.
- Never sacrifice correctness, security or idempotency for speed.

## Docker and Sablier

- Store persistent application data in host-directory bind mounts under `{{ homedir }}/.docker/<service>/`. Never use Docker-managed named or anonymous volumes for persistent data.
- Never automatically delete persistent application data, including existing legacy volumes. Do not use volume-removal or pruning commands as part of service cleanup.
- When a service is removed from configuration, stop and remove only its obsolete pyinfra-managed containers. Establish ownership reliably; never remove unrelated or manually managed containers. Report the names of containers actually removed.
- Respect Sablier-managed lifecycle states, including paused and intentionally stopped containers. Do not treat these states as deployment failures or wake containers unnecessarily. Preserve the intended lifecycle during updates.
- Prefer official upstream images and the latest stable versions wherever practical. Allow version overrides for compatibility and reproducibility.
- Prefer upstream images and maintainable runtime configuration over custom images.
- Recreate or restart containers only when necessary.
- Register new Docker applications in task dispatch and partial deployment selection. Document their host-data options, network exposure and persistent paths. Keep services that run background automations available without an HTTP request.

## Configuration and synchronization

- Keep repository maintenance and inventory synchronization tools under `scripts/`; reserve `files/scripts/` for deployed system utilities.
- Sync commands default to grouped reviewable `--diff` and `--verbose` discovery diagnostics in preview and write modes. Support `--no-diff` for concise change counts and `--no-verbose` to hide routine per-item diagnostics; keep routine discovery summaries out of diff-only output while retaining actionable warnings. Display complete ordinary configuration values without category-specific output allowlists. Escape terminal controls, summarize bulky public key material, and protect detected credentials; never print unrelated raw inventory. Avoid duplicate collector output.
- Sync commands default to read-only preview; require `--write`, support `--dry-run`, `--target` and `--inventory`, and use shared safe inventory helpers.

- Keep each top-level configuration key unique across the loaded group and host data applicable to a target; disjoint targets may reuse keys. Keep the mandatory duplicate-key preflight before initialization and independent of task selection.
- When retiring or renaming configuration keys, update the explicit obsolete-key registry in `tasks/config_preflight.py`, migration guidance and regression tests. Do not reject supported aliases or arbitrary custom variables.
- Follow existing configuration structures, naming conventions and helpers. Use host data and encrypted secrets rather than hardcoded usernames, home directories, hostnames, credentials or machine-specific values.
- Provide sensible defaults and preserve backward compatibility where practical. Document breaking changes and migrations explicitly.
- Every configuration option in example `group_data` files must have an inline explanatory comment.
- Synchronization scripts must preserve unrelated configuration, exclude volatile, transient and machine-generated values that do not represent meaningful user configuration, and avoid unnecessary rewrites.
- Use authoritative supported interfaces when practical to read current settings; warn when live application state makes synchronization unreliable.

## Security and data protection

- Never expose decrypted secrets in logs, diffs, documentation, tests or commits.
- Preserve appropriate permissions, ownership, existing user data and unrelated configuration.
- Use least privilege. Never disable security mechanisms merely to work around an implementation problem.
- Do not perform destructive actions beyond explicitly authorized scope. Report security implications and unavoidable risks.

## Error handling and reporting

- Distinguish recoverable errors from critical failures. Continue after recoverable failures only when safe.
- Report warnings and failures clearly; never silently suppress unexpected errors or report misleading success.
- Fail explicitly when continuing could corrupt data, compromise security or leave the system inconsistent.

## Testing and quality assurance

### Mandatory pre-PR quality gate

- Aim for first-pass CI success; CI is a verification gate, not a substitute for pre-PR testing and review.
- Before committing, search the entire repository for dependent tests, callers, fixtures, mocks, documentation and examples affected by changed functions, signatures, commands, defaults, configuration schemas or output formats. Review indirect dependencies, including cross-task tests and source-text assertions; do not limit the search to files named after the changed feature.
- Inspect the actual CI workflows, Makefile, pytest configuration and pre-commit/linter configuration. Validate proposed changes against their requirements, including imports, naming, formatting and supported Python versions.
- Run focused regression tests first, then `make check` against the complete proposed change before opening a PR where the environment permits, except for the explicit batched implementation deferral above. If a full checkout or dependencies are unavailable, attempt feasible isolated execution of the actual changed code and relevant tests, syntax checks and careful static review. Do not equate these partial checks with a successful full suite. Record the concrete blocker and exact checks executed or omitted in the PR description.
- Prefer behavioral assertions over incidental source strings, whitespace, exact counts or internal variable names. Update dependent tests when behavior legitimately changes; retain their original safety and correctness guarantees. Explicitly test unchanged state, idempotency, backward compatibility and relevant failure paths.
- Review the complete proposed diff, including all test and documentation changes, before opening the PR. Check that the branch includes every intended commit and no unrelated edits. Re-run affected checks after review fixes.
- After pushing, verify CI against the latest PR head SHA, not an earlier successful run; during a documented batch, perform this verification at the final quality gate. Investigate actual failure logs, fix root causes, and repeat verification after each correction. Never report CI success, merge readiness or completion without evidence; if checks cannot be completed, report the specific pending or blocked checks. Never bypass required checks.
- Treat every avoidable CI failure as a review gap: identify the missed dependency, assumption or lint rule and incorporate the lesson into subsequent pre-PR reviews. Do not weaken tests or quality gates to improve apparent first-pass success.

### Test requirements

- Add or update tests for implementation changes where applicable, including regression tests for fixed bugs.
- Test both changed and unchanged states; verify no-op behavior explicitly. Cover relevant edge cases, optional configuration and failure conditions.
- For Docker lifecycle changes, cover paused, stopped, running and absent containers as relevant, and verify persistent data is preserved.
- Keep tests isolated from execution order, real credentials and machine-specific state.
- Run CI-required lint and tests, plus local syntax and documentation checks, through `make check` (at the final quality gate for a documented batch); follow repository formatting, linting and coding conventions. Review advisory complexity findings separately. Never reclassify a functional, security or correctness check as advisory merely to pass CI.
- Assert behavior, resulting state and necessary/prohibited side effects. Exact operation counts, ordering or output text require a documented contract; do not make incidental implementation details merge blockers.
- Use unique synthetic secret values in privacy tests; verify they are absent from output and persisted configuration. Avoid broad substring assertions that match harmless wording.
- Test fixtures must be deterministic and explicitly represent relevant external state; distinguish unexpected fact requests from intentionally empty results.
- CI summaries and artifacts must exclude secret values, raw captured test output and sensitive parameter IDs. Report the failing test or rule and a reproduction command. Distinguish application bugs, test defects, tooling failures and advisory findings.
- Never weaken, skip or remove tests merely to make CI pass. Report checks that could not be run or verified.
- Do not run real deployments against production or personal systems merely to test a change. Integration tests must use an explicitly isolated temporary target or disposable container, without personal inventory, secrets or unnecessary privileges.

- Use measured line and branch coverage to identify missing behavioral tests. Keep task-level smoke coverage; do not require manual mappings for every helper function.
- New fact-driven behavioral tests should use explicit strict fixture responses, including deliberately empty states. Set independent operation results to verify execution-time conditions.

- Keep Python dependency declarations in `pyproject.toml` only. Prefer minimum supported versions and latest compatible stable releases, especially pyinfra. Leave transitive dependencies to uv unless a verified compatibility constraint is required. Verify upgrades with the existing checks; do not commit generated Python lockfiles or requirements exports.

## Documentation

- Use native Markdown in Markdown files, not raw HTML layout elements. Keep developer acceptance procedures in development documentation rather than end-user guides.
- Keep README.md, relevant files under docs/, configuration examples, task/function docstrings, changelog and local documentation sources synchronized with implementation changes where applicable.
- Document supported options, defaults, prerequisites, limitations and migrations.
- Verify examples, commands and internal links against the actual implementation.
- Keep documentation concise, technically accurate and free of marketing language.
- Documentation-only changes do not require artificial implementation or test changes.

## Change summaries

Explain the cause of the issue, what changed, how idempotency and data protection are ensured, which tests were updated, which checks passed, and any unresolved blockers. Include links to relevant PRs, commits and CI results when available.

Sync tools must never modify encrypted vault files or import detected credentials into plaintext inventory. Reveal withheld values only after explicit interactive consent or `--show-secrets`; provide manual vault instructions and distinguish archive data from supported deployment secrets.
