# Development

Set up the development environment, run the project checks and follow the conventions used when extending pyinfra tasks.

- **uv:** Reproducible environment
- **pytest:** Task regression coverage
- **pre-commit:** Lint and quality checks


This guide covers local development, validation and the conventions used when extending the automation.

## Development environment

The project requires Python 3.12 or newer. Runtime dependencies and development tools are declared only in `pyproject.toml`, using minimum supported versions and verified compatibility constraints. uv resolves transitive dependencies and generates a local `uv.lock`, which is ignored by Git. Fresh installations may resolve different dependency versions; the project does not guarantee a fully reproducible dependency graph.

Use your distribution's [uv](https://docs.astral.sh/uv/) package (0.4.21 or newer). Development tools are declared as standard optional dependencies in `pyproject.toml`, so older uv versions that lack dependency-group support can install them. Synchronize the environment:

```bash
uv sync --extra dev
uv run --extra dev pre-commit install
```

Activate the created virtual environment when running commands interactively:

```bash
source .venv/bin/activate
```

Plain `uv sync` installs runtime dependencies only and can remove development tools. The development Makefile targets select `--extra dev` explicitly; deployment targets do not require the extra. No uv self-update is required.

After changing dependencies in `pyproject.toml`, run `make upgrade` and `make check`. Use `uv add PACKAGE` for runtime dependencies and `uv add --optional dev PACKAGE` for development dependencies, retaining minimum supported versions and necessary compatibility constraints. Use `make upgrade` to refresh an existing local lockfile to the latest compatible stable versions, or `uv sync --upgrade` for runtime only. Normal sync and deployment commands do not force upgrades. Existing pip-based setups can install runtime dependencies using `pip install .` instead of the removed requirements files; development setups should use uv.

## Makefile shortcuts

The repository root includes a `Makefile` for common development and deployment commands. Run `make help` to list the targets.

| Target | Purpose |
| --- | --- |
| `make install` | Clear the terminal, pull with fast-forward only, run `make sync`, then install Pyinfra Manager and restart it if it is running and idle. Never deploys. `UPDATE=0` skips the pull. |
| `make sync` | Run `uv sync --extra dev`. |
| `make upgrade` | Run `uv sync --extra dev --upgrade`. |
| `make hooks` | Install the pre-commit Git hooks. |
| `make lint` | Run required pre-commit hooks against tracked files. |
| `make lint-advisory` | Report complexity findings without making them required merge checks. |
| `make docs` | Build offline documentation in strict mode. |
| `make docs-web` | Build documentation for HTTP hosting in strict mode. |
| `make test` | Run the pytest suite. |
| `make compile` | Check Python and shell syntax, to check syntax. |
| `make check` | Run required lint, tests, syntax and documentation checks, then report advisory complexity findings. |
| `make dry-run` | Preview deployment with `--dry --diff`. |
| `make deploy` | Apply the deployment with `--diff`. |
| `make manager` | Build the desktop application locally. |
| `make manager-check` | Run desktop Rust formatting, Clippy and tests locally. |

Deployment targets are deliberately limited to `@local` by default. Select another target explicitly, for example:

```bash
make dry-run TARGET_ARGS="--limit hostname"
make deploy TARGET_ARGS="--limit hostname"
```

You can also override `INVENTORY`, `DEPLOY`, `UV`, `PYTHON`, `PYTEST`, `PRE_COMMIT`, `MKDOCS` or `PYINFRA` when using a different executable or deployment entry point. Review the preview before running `make deploy`; the Makefile does not replace the deployment safety checks described below.

## Run checks

Run all configured hooks:

```bash
uv run --extra dev pre-commit run --all-files
```

Run one hook:

```bash
uv run --extra dev pre-commit run pylint --all-files
uv run --extra dev pre-commit run check-yaml --all-files
uv run --extra dev pre-commit run check-json --all-files
```

Run Pylint directly with `uv run --extra dev python -m pylint *.py` for the root Python files, or use the Pylint hook for all tracked Python files. The hook uses the project environment and repository root so runtime imports are checked. The standalone subtitle translator uses a separately documented environment; only its optional dependency imports are exempt from import-error checking. Narrow exceptions for pyinfra's decorated operation return values and custom fact signatures preserve static checks elsewhere. Pylint's version and required-rule configuration are declared in `pyproject.toml`; hook definitions and other hook versions are in `.pre-commit-config.yaml`. The complexity thresholds for branches, returns, local variables, arguments and statements remain visible through `make lint-advisory`, but do not block merges. Import errors, undefined variables and other previously required checks remain required.

## Run the test suite

Run the mocked task regression tests in the synchronized development environment:

```bash
make test
```

The tests stub pyinfra host, fact and operation APIs. They check task-module evaluation and selected helper behavior without connecting to or changing a real host. Run these checks locally before submitting a pull request. GitHub Actions invokes the same `make test` and `make lint` commands on pull requests and changes to `main`; the real deployment test is restricted to temporary fixture files, not personal or production systems. Required failures remain blocking. CI cancels superseded validation runs and caches uv dependencies. Dependabot uses the pip ecosystem to update the Python manifest; CI resolves dependencies from that manifest and checks installed versions against declared constraints and upstream pyinfra requirements.

If a test run ends with `Too many open files`, collect the per-test descriptor counts and process limits using `PYTEST_ADDOPTS=--trace-fds make test`. The trace reports net descriptor changes by test function and counts before and after pytest session cleanup, without file targets or parameter values. It is opt-in locally; CI runs the same suite with tracing and process-local soft and hard limits of 1024 to expose descriptor exhaustion. A net change is diagnostic, not proof of a leak. The trace never closes application descriptors or raises the limit.

The website's `changelog.md` page is a short pointer to the canonical root `CHANGELOG.md`, generated by a MkDocs hook. Edit only the root changelog; its full contents are not duplicated in the documentation site.

Check the documentation site with `make docs` (MkDocs Material is included in the `dev` optional dependency extra). Both documentation targets invoke `python -m mkdocs` through the project environment to avoid stale console scripts or system MkDocs installations. Open `site/index.html` directly in your browser without a web server; navigation and internal links use explicit HTML filenames. Material's offline and privacy plugins bundle the search index, worker shim and external assets for filesystem use. The initial build may require internet access; downloaded assets are cached locally. Use `make docs-web` for a standard HTTP-hosted build with the same search settings, without offline asset bundling. Both builds replace the generated `site/` output. Generated files in `site/` are ignored by Git; commit only documentation sources, not the generated site. CI runs `make docs` and `make compile` on every pull request and on changes to `main`, but never uploads or publishes the generated site; GitHub Pages publishing is disabled. For local desktop application builds, see [Pyinfra Manager](pyinfra-manager.md).

The coverage inventory in `.github/ci/task_coverage.json` enumerates every Python task module and every file under `files/scripts/` and `scripts/`. The `tests/test_task_coverage.py` checks that the inventory cannot silently omit new or removed files, that every task module is explicitly classified, and that Python and shell utility sources pass syntax validation. It also evaluates every deployment module in a mocked pyinfra context with safe fixtures and requires each module to schedule at least one operation; dispatchers must include at least one child task. The `helper` classification is reserved for shared code that does not itself schedule pyinfra operations. The mandatory `preflight` classification is reserved for checks invoked before initialization; it is covered by focused behavioral tests rather than a requirement to schedule an operation. These module smoke tests validate deployment preparation and operation scheduling, not changes on a live host. Use a disposable target for any real deployment validation. Measured line and branch coverage replaces the manual function-to-test map. `make test` reports uncovered lines and writes `reports/coverage.xml`; CI retains the report for seven days. The initial coverage baseline is informational until reviewed, rather than an arbitrary minimum. All existing behavioral tests and task-level coverage checks remain required.

## Shared fixture contracts

The pyinfra harness returns independent mutable operation results, and `any_changed` evaluates their current state at callback execution time. Tests should set only the relevant result's `changed` flag. For new focused fact-driven tests, call `harness.enable_strict_facts()` and populate `harness.explicit_facts[(fact_name, command)]` with expected responses (use `None` for the command of non-command facts). Missing responses raise an assertion instead of impersonating empty state. Legacy smoke fixtures retain their defaults and expose unconfigured fallback requests through `unexpected_facts`; migrate them incrementally. This harness records scheduling, not real system mutations.

## Diagnosing CI failures

The Actions run summary identifies the result of each required check and the advisory complexity step. Pytest uses concise tracebacks and produces a JUnit report under the ignored `reports/` directory. CI uploads only a sanitized report with test identities and statuses; assertion values, captured output and parameter IDs are omitted. Use the full job log or reproduce a failing test locally with `uv run --extra dev pytest -k TEST_NAME`. Test fixtures must use synthetic values only. If dependency setup or collection fails before pytest can write a report, the summary directs you to the setup and collection steps.

Run `make check` before pushing. Distinguish application regressions from assertion defects, environment failures and advisory maintainability findings. Fix behavior rather than removing checks to obtain a passing result.

## Deployment validation

The pytest suite includes a real pyinfra integration test for COSMIC appearance, using only an isolated temporary home and a generated inventory without sudo. It checks dry-run safety, first deployment, permissions, zero-change repeat deployment and repair of drift. The same test module exercises duplicate-key rejection and unaffected host selection with real pyinfra inventory loading and a disposable local marker, in both preview and apply modes. Run these tests separately with `uv run --extra dev pytest tests/test_real_deployment.py -q`. Docker image inspection regression tests execute the generated shell against controlled Docker responses, including missing containers, stale images and inspection failures. They do not start containers. Other tasks continue to use mocked regression tests; full service and Docker lifecycle integration coverage remains a separate goal.

The `Full deployment` workflow runs the complete `deploy.py` with the synthetic `.github/ci/inventory.py` on a disposable GitHub-hosted Ubuntu VM. It requires that the dry run leaves the managed paths unchanged and that a second deployment reports no changes. `tests/integration_deployment.py` changes the whole system and refuses to run anywhere else. Debian, remote SSH targets and features disabled in that inventory are not covered.

The `Docker services` workflow runs every Monday and tests each module in `tasks/docker/` on its own disposable GitHub-hosted VM with the images that are current that day. `tests/integration_docker_services.py` deploys one service through `deploy.py` with generated credentials in a throwaway encrypted vault, waits until every container runs and the application answers, restarts the containers on their existing data, and requires that a second deployment changes nothing. Paperless-ngx must also import an Office document through Tika and Gotenberg. Every module needs an entry in the `CHECKS` table of that file; a regression test enforces this.

Start the workflow manually under **Actions → Docker services → Run workflow**, optionally for a single service. On pull requests it runs only when the workflow or its test files change, so a broken upstream release does not block unrelated work. The job log shows container states, images and logs with the generated credentials removed. GitHub sends its failure notification for scheduled runs to the person who last changed the schedule, and disables schedules in public repositories after 60 days without repository activity. Upgrades of existing data, Caddy, Sablier and external integrations such as banks or mail relays are not covered.

For infrastructure changes, review a pyinfra dry run against a disposable or otherwise recoverable target before applying changes. A second deployment against an already-converged target should report no changes. Do not use production hosts as test targets.

## Configured checks

| Check | Purpose |
| --- | --- |
| `check-added-large-files` | Rejects newly added files over the configured size limit (2000 KB). |
| `check-yaml` | Validates YAML syntax. |
| `check-json` | Validates JSON syntax. |
| `pretty-format-json` | Formats JSON using the configured hook arguments. |
| `trailing-whitespace` | Removes trailing whitespace. |
| `end-of-file-fixer` | Ensures a final newline. |
| `check-merge-conflict` | Detects unresolved merge markers. |
| `pylint` | Required Python lint checks with the configuration in `pyproject.toml`. |
| `make lint-advisory` | Reports complexity thresholds separately; review findings for actual maintainability risks. |
| `yamllint` | Lints YAML in strict mode. |

Some hooks modify files automatically. Review the resulting diff after running them.

## Adding a feature

1. Identify whether the feature belongs to one host or a reusable inventory group/role. Put host-specific settings in `group_data/<host>.py`; put shared role settings in `group_data/<group>.py` and assign hosts to that group in `inventory.py`.
2. Add or update a focused task module under `tasks/` (use a subdirectory such as `tasks/workstation/` for a cohesive role).
3. Add static payloads to `files/` or parameterized Jinja2 templates to `templates/`.
4. Add the task inclusion condition to `deploy.py` if it is optional. For workstation features, gate each task on its own top-level feature dictionary (for example, `host.data.get("backup", {}).get("enabled", False)`).
5. Keep credentials in the encrypted secrets document and update `secrets.json.gpg.example` with placeholders when the schema changes. `files/scripts/gpg-vault` is the interactive workflow for maintaining that encrypted file; keep its command help and [Secrets management](secrets.md) documentation in sync when changing it.
6. Document configuration keys, prerequisites, side effects and recovery considerations.
7. Run pre-commit and test a dry run against a disposable or non-production target.

## Task design conventions

- Keep each task focused on one system concern or service.
- Prefer `host.data.get("key", default)` for optional configuration.
- Validate externally supplied values before constructing operations.
- Use pyinfra facts and conditional operations to avoid unnecessary changes.
- `host.get_fact(Command, ...)` returns a list of output lines, not a string. Use `common.command_output_text()` before applying string methods or comparing complete command output.
- Do not branch on an operation's `.changed` state during task preparation. Use `OperationMeta.did_change` callbacks or `any_changed()` in `_if` conditions so dependent operations are evaluated during execution.
- Make ownership, group and permissions explicit for sensitive files.
- Avoid overwriting existing private keys or user data unless explicitly intended.
- Handle service reloads/restarts only when the relevant configuration changes.
- Never log private keys, passwords, tokens or full credential URLs.

## Documentation conventions

- Use relative links between documents in this repository.
- Include runnable examples, but use reserved/example values rather than real host details.
- Distinguish task inclusion conditions from settings consumed inside a task.
- Document whether a task installs software, writes configuration, starts services or changes firewall/network state.
- Keep detailed behavior and usage in `docs/`. Update the README only when the project overview, getting-started workflow or essential safety guidance changes. Avoid duplicate task inventories, directory trees, documentation indexes and individual utility instructions.

## Pull request checklist

- [ ] Configuration defaults and feature gates match the implementation.
- [ ] No real credentials, private keys, host-specific identifiers or personal data were added.
- [ ] Operations have been reviewed for privilege, destructive effects and remote lockout risk.
- [ ] Dry-run output has been reviewed on a suitable target.
- [ ] `uv run --extra dev pre-commit run --all-files` passes.
- [ ] `uv run --extra dev pytest tests/ -v` passes.
- [ ] Relevant documentation has been updated; the README is updated if its overview, getting-started workflow or essential safety guidance changes.

See [CONTRIBUTING.md](https://github.com/gpkvt/pyinfra-toolkit/blob/main/CONTRIBUTING.md) for repository contribution guidance.

The tmux task schedules plugin installation and updates as pyinfra operations after the `tmux-plugin-manager` package operation. It verifies both plugin-manager scripts at execution time and only runs plugin management when the package or tmux configuration changes. This avoids invoking commands during deployment preparation, before queued package installation has executed, and avoids reporting changes on an unchanged second deployment.


## Releases

This repository publishes GitHub Releases from semantic-version tags; it is
not packaged for PyPI. Follow the [release guide](releasing.md) to prepare the
changelog, tag a release commit and publish the generated release notes.

## Manager graphical acceptance checks

Build and install using the [Manager build instructions](pyinfra-manager.md#building-locally).
Use a disposable project with an explicitly isolated target; do not test
deployment against a personal or production system.

- Open an independent project with custom inventory and deployment filenames.
  Switch to another project, reopen the first, and restart Manager to verify
  the correct entrypoints are restored.
- Confirm a project without data directories or task includes can still preview
  a full deployment. Dynamic inventory warnings must appear when selection is
  unavailable.
- Check Overview, Settings and Deploy for recursive literal includes, observed
  and inferred references, and read-only unsupported settings. Save an ordinary
  literal, repeat without changes, and verify unrelated files remain untouched.
- With no local model configured, verify ordinary discovery, settings and preview
  remain usable. With a trusted local model configured, generate and refresh
  a project summary and cancel an inference. Confirm previously displayed
  deployment output remains available.
- On the isolated target, preview an intentionally failing operation and inspect
  its exit status and advisory signals. Explicitly request a local AI explanation
  and verify it is separate from the deployment log. Check that applying still
  requires confirmation and that cancellation never implies rollback.

## Manager layout acceptance checks

Use the native [COSMIC interface concepts](https://pop-os.github.io/libcosmic-book/cosmic-concepts.html), theme spacing and responsive layout widgets. Check the UI at normal size and narrow/short window sizes (for example 800×600), and with increased system font scaling. Use a disposable project only.

- Scroll Settings to the end of a large data file, edit a setting, save or validate, and verify feedback and cancellation remain above the content. Dismiss feedback and verify staged edits survive group collapse and searching.
- Open a list with more than six tags; verify the count is visible before expansion. Add, edit and remove entries; collapse/reopen without losing pending changes. Check small lists remain editable directly.
- Select hosts via search and groups, review selected hosts, switch between Configure and Results, and verify selections survive. Empty host selection or empty partial task selection must disable preview/apply.
- Preview a disposable deployment; verify Results appears without scrolling to the end of the task list. Check success, failure and cancellation, and switch back to Configure. Apply must present the exact host/task review and require confirmation. Do not deploy to personal or production systems.
- Test AI setup, generation, validation and vault actions while scrolled: inspect visible status, cancellation, feedback and explicit discard confirmation. Verify controls wrap rather than clip. Check keyboard navigation and both light/dark COSMIC themes. Verify switching views and searching reset the content scroll position. Verify that task-reference details are hidden until enabled in Advanced configuration, and validation displays its actual result. Open and close Advanced configuration and toggle task references both while idle and during description generation; external editing and validation must remain disabled while busy.

Description-quality acceptance (with the grounded-description backend): generate a suggestion, expand Description details, check consulted sources, and regenerate only that setting while another edit is staged. Verify the staged value survives and authored descriptions do not offer regeneration. On Diagnostics, expand the missing/conflict/failure report and confirm no configuration values are displayed. Check a project without documentation and a conflicting explicit boolean default.

### Structured settings acceptance

Open hostnames and sysctl settings with IPv4/IPv6 keys, dotted keys and numeric arrays. Add, rename, edit and remove tags; confirm existing comments survive. Use Edit as JSON, stage an unchanged value (no pending change), then edit a value and save. Invalid JSON, duplicate keys and unsupported value types must not be written. Cancel an un-staged edit and verify no change. Verify text fields fill the available width at narrow and wide window sizes. Test only a disposable project.
