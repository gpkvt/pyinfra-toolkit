# Pyinfra Manager (COSMIC desktop app)

Pyinfra Manager is a native COSMIC desktop front end for pyinfra projects. It delegates deployment to the selected deployment entrypoint and does not duplicate pyinfra task logic.

- **COSMIC:** Native desktop interface
- **Preview:** Review planned changes
- **Execution:** Explicit deployment confirmation

Remote-only Proton Drive inventory is currently a CLI workflow; the Manager refuses local configuration/vault creation for such checkouts. See [remote-only inventory](deployment.md#remote-only-inventory).

## Using the application

1. Start Pyinfra Manager. It first checks `PYINFRA_REPOSITORY`, the last
   valid project directory saved under `$XDG_CONFIG_HOME/pyinfra-manager/repository`
   (or `~/.config/pyinfra-manager/repository`), the launch directory, and
   the executable's parent directories. You can also enter a project directory
   directly in the path field. A project must have supported inventory and deployment entrypoints (see below). The backend is embedded in the executable. Enter optional inventory and deployment Python paths relative to the project root (or absolute paths within it). Leave them empty for conventional discovery. The last project and each project's entrypoint preferences are remembered; the old plain-text preference is migrated when saved.
2. Open **Deploy**; the catalog loads automatically. It includes literal includes from
   the selected deployment file. Projects opt in to task selection by declaring a literal PYINFRA_MANAGER_TASKS list or tuple of relative Python paths in the deployment entrypoint. The project must honor a comma-separated selection environment variable and validate selections at runtime. New projects should declare `PYINFRA_MANAGER_TASK_ENV = "PYINFRA_MANAGER_SELECTED_TASKS"`; omitting the declaration retains the existing `PYINFRA_TOOLKIT_TASKS` interface. Internal helpers and manual utilities are excluded.
3. Open **Settings** to edit discovered host and group data files. The app can
   open a selected file with the desktop's configured editor.
4. Use **Validate configuration** after editing. Validation parses Python
   syntax only; it never imports or executes configuration.
5. Select one or more enabled hosts under **Deploy** and review **Preview (dry-run)** output.
   Applying changes is a separate two-step action.

The Deploy page supports selecting one or more independently supported tasks from a grouped inline task selector with integrated search. Preview passes pyinfra's `--dry` flag and apply requires confirmation on Deploy. Arbitrary project Python can run during pyinfra preparation, so only preview trusted projects; Manager cannot guarantee that third-party Python has no side effects. All configured tasks is the default for a newly opened project; choosing individual tasks switches to partial deployment. The project owns configuration gates, initialization and prerequisite handling. In pyinfra-toolkit, Docker services use the existing dispatcher and configured Docker/Sablier prerequisites. Partial runs exclude cleanup unless explicitly selected and exclude manual bookmark synchronization; unconfigured services remain gated. The catalog marks supported paths with `selectable`.

Inventory groups are discovered from literal host lists (including host/options
tuples) and simple dictionary-items comprehensions with an optional literal disabled-host exclusion without executing
inventory Python. Unsupported dynamic declarations are reported. Group selection
updates the same deduplicated enabled-host selection as individual checkboxes.
The responsive host grid renders at most 24 hosts per page, supports hostname
and group filtering, a separate selected-host review and selecting all matching hosts across
pages. Confirmation shows every selected host and task in the scrollable review, with explicit confirmation controls above it.
The backend validates these explicit names again before deployment and passes one exact literal glob limit per selected host. This avoids pyinfra interpreting a comma-separated selection as one pattern or expanding a same-named ordinary inventory group. File-based group-name collisions are avoided; arbitrary runtime groups and connector-generated names still require a trusted project.

## Automatically discovered settings

The Manager derives setting types and descriptions from project source. Legacy
`pyinfra-manager.json` presentation overrides are no longer read. Existing
configuration files are not changed. AI suggestions are advisory only; choices
are derived from deterministic supported catalogs, not model output.

## Local backend

The Python backend is also usable independently:

```bash
uv run python apps/pyinfra-manager/backend/manager.py catalog
uv run python apps/pyinfra-manager/backend/manager.py hosts
uv run python apps/pyinfra-manager/backend/manager.py init-config
uv run python apps/pyinfra-manager/backend/manager.py read-config group_data/@local.py
uv run python apps/pyinfra-manager/backend/manager.py validate-config group_data/@local.py group_data/@local.py
uv run python apps/pyinfra-manager/backend/manager.py run @local
uv run python apps/pyinfra-manager/backend/manager.py run @local --apply
```

Use repeated `--task tasks/system.py` arguments to select supported entrypoints.
The deployment command is a dry-run by default. The `--apply` flag is required
to make changes.

For an independent project that wants partial deployment, its entrypoint can
expose the following explicit contract. The listed files must exist inside the
project. The project remains responsible for prerequisites and configuration gates.

```python
import os
from pyinfra import local

PYINFRA_MANAGER_TASKS = ("tasks/setup.py", "tasks/services.py")
PYINFRA_MANAGER_TASK_ENV = "PYINFRA_MANAGER_SELECTED_TASKS"
raw = os.environ.get(PYINFRA_MANAGER_TASK_ENV)
selected = set(raw.split(",")) if raw is not None else set(PYINFRA_MANAGER_TASKS)
if not selected or not selected <= set(PYINFRA_MANAGER_TASKS):
    raise ValueError("Unsupported task selection")

# Perform shared initialization here, before dispatching selected tasks.
for task in PYINFRA_MANAGER_TASKS:
    if task in selected:
        local.include(task)
```

Without a task declaration, the manager supports full deployments and shows
statically discovered includes as informational entries. Full deployments clear
inherited manager task-selection variables.

## Settings and backups

Settings discovers literal values in Python files under `group_data/` and `host_data/` in the project root and selected inventory's directory. Separate files are shown independently. Examples are optional: existing configuration files are discovered and editable without them. Matching examples provide defaults and fallback inline descriptions; missing or computed settings are not automatically inserted into existing files. Unreadable or invalid Python files are reported individually as read-only diagnostics; other files remain available. A broken example does not prevent editing a valid configuration. Repair an invalid configuration through the external editor before editing its individual settings. Computed, conditional, ambiguous and unsupported settings are shown as read-only names with no values, and ordinary annotated literal assignments can be edited. The backend rejects write requests for read-only entries. Obvious credential names and values are excluded, but heuristic detection cannot identify every possible secret.

Settings groups all settings by host or group configuration file. Sections start collapsed; expand a file and then a dotted-path subgroup (such as `docker.miniflux`) to edit its settings, or use Collapse all to return to the compact overview. Search matches scope names, setting paths and descriptions and temporarily expands matching sections and subgroups without changing their saved open state. Pending edits remain staged when sections collapse; each header shows the number of matching settings and staged changes. Lists with more than six entries start collapsed with an entry count; expand individual lists to edit, add or remove items. Collapse all also closes large lists and advanced configuration. Advanced configuration and its task-reference visibility toggle remain usable during background operations; external editing and validation are disabled while busy. Task-reference details are hidden by default and can be enabled in Advanced configuration; the full analysis remains on Diagnostics. Save, reset, search and description-generation controls stay above the scrolling settings content. Individual controls omit the redundant scope prefix. For conventional top-level string settings named `timezone` and `locale` with a recognized current or example value in any discovered host or group data file, timezone choices
come from the local IANA timezone database; locale choices come from the
distribution's supported UTF-8 locale list (not just already-generated locales).
If the locale list is unavailable, only C.UTF-8 is offered. Existing values
outside the local catalog are preserved unless explicitly changed. Application-specific values that do not resemble system timezones or locales remain ordinary editable text. Simple lists of distinct, nonempty single-line strings (including packages, VSCodium extensions, Zplug plugins and COSMIC applet IDs) use wrapping editable tags. Dynamic mappings such as hostnames (IPv4/IPv6 addresses and hostname lists), sysctl parameters and browser preferences use key/value tags, preserving dotted keys and JSON value types. Other safe literal collections that cannot be represented as tags use a multiline JSON editor. Text and numeric input fields use the available width.
Click an entry to edit it or remove it with ×. Add entries with the multiline
input, one entry per line; commas and quotes are literal characters. Changes
are staged until Save changes. Mapping tags accept one `key = JSON value` per line; for example, `vm.swappiness = 10` or `192.0.2.1 = ["host.example"]`. Use Edit as JSON to edit an entire mapping, then Stage JSON before saving. JSON rejects duplicate keys, and the backend validates types, credentials and stale edits before writing. Unchanged mapping entries and their comments are preserved. Computed expressions, unsafe values, raw RON, multiline strings and lists with actual Python comments still require the external editor. Changes that would overwrite comments inside a mapping value are refused.

A selected missing file is initialized from its `.example` template without
overwriting existing files or initializing unrelated templates. Before opening
a file in an external editor, the backend creates a timestamped mode-`0600` backup under
`$XDG_STATE_HOME/pyinfra-manager/backups` (or
`~/.local/state/pyinfra-manager/backups`). Backups are created with private permissions before any bytes are copied; the dedicated Manager state and backup directories are tightened to mode `0700` when owned by the current user, including directories created with older umasks. Symlinked or foreign-owned directories are refused with the affected path; existing backups are not modified, and a failed copy does not leave a partial backup. Python syntax validation is
available from the settings page. Configuration is never evaluated by the
editor backend.

Credentials and private keys belong in the encrypted secrets workflow, not
these settings files. The app does not add local configuration or backups to
Git. Deployment output may contain sensitive host details and is kept local.

## Safety model

- Dry-run is the default; applying changes requires an explicit second action. Static discovery does not execute project Python, but pyinfra preview does; only run trusted projects.
- Only hosts discovered from supported literal inventory groups or supported dictionary comprehensions are accepted.
  Select individual hosts, inventory groups or All enabled hosts; an empty selection cannot run.
  All requested hosts are validated again before execution.
- Configuration file paths are allowlisted; symlinked config files and a
  symlinked `group_data` directory are rejected.
- Settings syntax is parsed without evaluating arbitrary Python.
- Backups are private and stored outside the repository.
- Deployment output is not sent to telemetry or an external service.

## Building locally

Install GNU Make, Rust/Cargo (including rustfmt and Clippy) and the native
libraries listed by the [libcosmic project](https://github.com/pop-os/libcosmic).
From the repository root:

```bash
make manager-check
make manager
make -C apps/pyinfra-manager install
```

Alternatively, change into `apps/pyinfra-manager` and use its Makefile directly.
The release binary is `target/release/pyinfra-manager` relative to the app
directory by default. Installation uses `PREFIX=$HOME/.local` by default,
placing the executable in `bin/`, desktop entry in `share/applications/`,
AppStream metadata in `share/metainfo/`, and the scalable application icon in
`share/icons/hicolor/scalable/apps/`. Ensure `~/.local/bin` is on
your PATH. No sudo is required.

The executable needs installed COSMIC libraries, Python and a usable pyinfra project. Projects with a pyproject.toml use uv when available; otherwise pyinfra must be installed on PATH. The toolkit checkout is not required for generic projects. Installed files do not
include the checkout or backend.

| Target | Purpose |
| --- | --- |
| `help` | List targets (default). |
| `build` | Build release executable. |
| `debug` | Build debug executable. |
| `run` | Build and launch debug executable. |
| `fmt` | Format Rust sources. |
| `type-check` | Check Rust types for all targets without linking an executable. |
| `lint` | Run Clippy with warnings treated as errors. |
| `test` | Run Rust tests. |
| `check` | Check formatting, lint and tests without formatting sources. |
| `install` | Build and install release binary and metadata. |
| `restart` | Restart the installed Manager if it is running; leave it alone while an operation is active. |
| `uninstall` | Remove only the four installed files; preserve settings and backups. |
| `clean` | Remove Cargo build artifacts. |
| `upgrade` | Explicitly update Cargo dependencies. |

The committed `Cargo.lock` fixes the resolved dependency graph, including Git
revisions. Build, run, test and Clippy use `--locked`; `make upgrade` explicitly
refreshes the lockfile. Review and commit lockfile updates after `make check`.

Override `CARGO`, `CARGO_TARGET_DIR`, `PREFIX` or `DESTDIR` as needed.
Use the same prefix and staging directory for uninstall. For example,
`make install PREFIX=/usr DESTDIR=/tmp/staging` stages files without installing
them in the running system. Only run uninstall or clean when you intend to
remove the corresponding files.

## Local build checks

The Manager check workflow runs on changes under `apps/pyinfra-manager/` or
to the workflow itself, and can be dispatched manually. It runs
`make fmt-check`, `make lint` (Clippy, including the type check) and
`make test` with cached Cargo registry, Git dependencies and dependency build artifacts.
A cold cache still requires dependency downloads and full compilation. The routine check produces no release executable or downloadable desktop
artifact. A separate [Manager full validation workflow](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/manager-full-validation.yml)
repeats these checks and adds a locked release build, on demand or
when its own workflow file changes. It verifies the executable without
publishing an artifact or running a deployment. Run `make -C apps/pyinfra-manager type-check` locally
for the type check alone, or `make manager-check` for the same checks as CI.
Both Manager workflows install native dependencies using only the hosted Ubuntu runner's signed distribution APT sources. Unrelated third-party repositories are not queried; a missing distribution source file or failed package update/install remains a blocking error. No runner source files or signature checks are modified.
The root `make check` continues to run the Python repository checks only.

## Page feedback

Navigation uses the native COSMIC navigation model. Pages automatically load read-only information on entry; the overview loads on startup. Backend feedback appears above the scrolling page content, with a bounded independently scrollable message area and a dismiss action. Active operation status and cancellation stay outside the content scroll area. AI setup replaces the overview while open, with navigation and test feedback above its content. Unlocked vault save and lock actions remain visible while editing. Deployment output has a dedicated Results view and is shown automatically when preview/apply starts or completes; Configure returns to the preserved target and task selection. While an operation runs, navigation remains available but additional operations and checkout changes are blocked. Changing the checkout clears previous results.

## Basic settings editor

Settings exposes a grouped searchable schema for discovered host and group settings, including nested booleans, choices, text, numbers, editable string and mapping tags, and JSON collections. Defaults are shown separately from explicitly configured values; computed settings and commented lists require the external editor. Save changes validates the complete batch before writing changed files with private timestamped backups. Each file is replaced atomically; a batch spanning several files does not form a single filesystem transaction. External changes to edited values are rejected. Credentials are excluded from the schema.

## Secrets

The Secrets page supports integrated editing of an existing symmetric GPG vault and retains the external editor for creating or editing it. Opening the page never decrypts the vault.

- Choose **Never cache**, **Lock after inactivity** (15 minutes by default; selectable 5, 15, 30 or 60 minutes), or **Until exit**. Never cache requires the passphrase again for each save and locks when leaving the Secrets page.
- Enter the passphrase and select **Unlock** to edit the complete native JSON document in a multiline editor. All values are visible while unlocked. Edit nested objects, lists and values directly.
- **Save encrypted vault** validates JSON and the original encrypted revision before replacing the ciphertext. Integrated saves and the bundled external helper coordinate with a nonblocking directory lock; independent tools that ignore it are only checked by ciphertext revision. No plaintext file is written by the integrated editor. External editing temporarily writes a private file in the user's runtime directory and removes it when the editor returns. Unchanged saves do not rewrite the vault and are reported as unchanged.
- **Lock** asks before discarding unsaved edits and releases decrypted state and the passphrase. Automatic locking discards unsaved edits too. Switching projects and opening an external editor ask before discarding edits and lock the vault.
- At the bottom of the page, **Edit externally** or **Create vault externally** uses the embedded vault helper in COSMIC Terminal, independently of Manager's cache. External editing clears integrated state first. Reopen the Secrets page after the terminal closes; opening a terminal is not proof of a save.

The integrated editor requires GnuPG with loopback pinentry support. Its passphrase is sent through a private pipe, never command-line arguments, logs, preferences or AI prompts. GPG symmetric-key caching is disabled for this workflow. Manager overwrites owned passphrase and value buffers before release on a best-effort basis. Copies in the operating system, Python, GPG and GUI toolkit are not guaranteed to be securely erased; use the external workflow if process-memory exposure is unacceptable. Existing plaintext and symlinked vault files are refused.

Deploy separates configuration, explicit apply review and results within one page. Preview and apply controls stay above the scrolling content; switching views resets the content scroll position. All configured tasks is selected by default for full deployment; add or remove individual tasks in the inline selector and select Done to close it. Only deployment entrypoints are shown; internal helpers and manual utilities are excluded. Task availability depends on the target configuration; the backend preserves configuration gates. A checkout change clears cached data and invalidates earlier asynchronous results.


## Optional local AI analysis

AI is disabled by default and runs locally on the controller, not on deployment
targets. No account, externally configured API key, remote server or automatic model download is required. Manager starts and authenticates its own private local llama.cpp server only for explicitly requested inference.

### Setup wizard

Open **Overview → AI setup wizard**. Check for llama-server or the unified llama server, enter the path of a local GGUF model, run a synthetic inference test, then enable AI. The wizard provides installation guidance and an optional explicit download of Qwen2.5 1.5B Instruct Q4_K_M from the official Qwen Hugging Face repository. It checks available RAM (3 GiB minimum) and disk (2 GiB minimum), validates the published SHA-256 and size, stores the file in the user's XDG data directory, and requires a separate inference test before enabling AI. A cancelled download can be retried; verified existing files are reused. The wizard lists readable single-file GGUF candidates in the XDG data model directory and the configured model path, including file sizes. It preselects the recommended installed model when no model is configured. Discovery reads only the GGUF header; it does not verify tensor integrity or compatibility, which requires the inference test. Existing local GGUF paths remain supported. It does not install the inference engine. It stores only the model path in the private XDG configuration file `pyinfra-manager/ai.json`. Disable AI from the wizard at any time. An explicit `PYINFRA_MANAGER_MODEL` environment variable overrides preferences, including an empty value to disable AI for a launch.

### Install llama.cpp and choose a model

Install a trusted Linux build of [llama.cpp](https://github.com/ggml-org/llama.cpp)
that includes `llama-server` or the unified `llama server` subcommand, with Unix-domain socket support. Use a distribution package,
an [official release](https://github.com/ggml-org/llama.cpp/releases), or follow
the [upstream build guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md).
Choose the appropriate CPU or GPU backend and retain its required libraries.
Add its binary directory to PATH if necessary. Do not run Manager as root.

```bash
command -v llama-server || command -v llama
# Preferred standalone server:
llama-server --help
# Or the unified executable:
llama server --help
```

Manager prefers `llama-server` and also supports `llama server`. The build must support `--host` with a Unix socket path ending in `.sock`, `--api-key-file`, `--no-webui`, `--no-slots` and the OpenAI-compatible `/v1/chat/completions` API. Older CLI-only installations must be upgraded; Manager no longer parses interactive terminal output. The existing GGUF model and opt-in preference are retained. The setup test checks an actual structured answer to a synthetic prompt and does not cache it. Normal descriptions retain their answer length limits. Startup and inference failures report safe status, exit code or HTTP status without returning raw server logs. Each request has a 90-second startup/inference deadline.

Download a compatible single-file GGUF instruction-tuned model from a trusted
publisher, for example through the
[GGUF model catalog](https://huggingface.co/models?library=gguf).
Check its license, provenance, architecture and published checksums.
Store models outside Git, for example under
`$HOME/.local/share/pyinfra-manager/models/`.

Start with a small 1–3B instruction-tuned model, preferably Q4_K_M quantized.
A 7–8B quantized model may improve descriptions but requires more memory and
can exceed the CPU inference timeout. These are starting points, not benchmarked
recommendations. Memory requirements exceed the model file size because of
context and runtime buffers. Prefer models supporting at least 8192 context
tokens and concise answers rather than long reasoning traces.

### Configure and launch

Replace `model.gguf` with the downloaded filename. From the toolkit checkout:

```bash
export PYINFRA_MANAGER_MODEL="$HOME/.local/share/pyinfra-manager/models/model.gguf"
test -r "$PYINFRA_MANAGER_MODEL"
python3 apps/pyinfra-manager/backend/manager.py model-status
python3 apps/pyinfra-manager/backend/manager.py describe-task tasks/system.py
```

The model path must be absolute after tilde expansion, exist and end in
`.gguf`. A status of `ready` confirms path availability, not successful
model loading. The description command should return a nonempty suggestion
with status `generated` or `cached`; it does not deploy anything.

Launch Manager from the same terminal:

```bash
pyinfra-manager
```

The app inherits its launch environment. An export in a terminal does not
change an existing process or necessarily reach the COSMIC launcher.
For persistent terminal use, add the export and any PATH entry to your shell
startup configuration. For desktop launches, configure the desktop session
environment or a personal launcher wrapper that exports the variable before
executing Manager. Restart Manager after changing the environment.

To disable AI for a launch, use:

```bash
PYINFRA_MANAGER_MODEL= pyinfra-manager
```

### Use AI in Manager

| Page | Action | Purpose |
| --- | --- | --- |
| Overview | Refresh model status | Check engine and model availability. |
| Diagnostics | Analyze project with local AI | Summarize anonymous static project evidence. |
| Diagnostics | Refresh AI analysis | Regenerate the project summary. |
| Deploy / Settings | Generate missing AI descriptions | Generate all eligible missing descriptions in the selected catalog; keep existing documentation and cached answers. |
| Settings | Description details / Regenerate description | Inspect source references and status; regenerate one eligible undocumented setting. |
| Diagnostics | Description quality | Review cached coverage, missing reasons, conflicts and failures without running inference. |
| Deploy, after failure | Explain last failure with local AI | Suggest possible causes from recognized failure categories. |
| Deploy, after failure | Refresh failure explanation | Regenerate the explanation. |
| During inference | Cancel local operation | Stop the local inference process group and wait for exit. |

Existing documentation takes precedence over generated descriptions. Optional commented-out dictionary entries in matching examples can supply descriptions for existing, type-compatible settings. AI uses actual task usage and type rather than guessing from the name. The analyzer follows explicit mapping-entry loops (`items()` and `values()`), literal field reads and bounded same-file and explicit project-local imported helper calls (absolute from-imports only, without executing modules). Dynamic entry names match one dictionary component only; unrelated fields are not inferred from a parent mapping. Read-only mappings and complex values can also receive a grounded purpose description; the read-only warning remains visible and the value remains protected from editing. Settings with no statically observed usage are skipped. Relevant passages from docs/ are optional and matched to exact setting identifiers, their parent configuration, or the observed task path. At most three bounded passages supplement the code evidence. Changed evidence or documentation changes the cache key; missing docs do not prevent analysis. Set `PYINFRA_MANAGER_AI_DOCS=0` to disable Markdown retrieval for a launch. Provenance includes the source file and line when known. The model may return UNKNOWN when the evidence is insufficient; no description is displayed for that answer. Its abstention is cached until the evidence or model changes. The changed prompts invalidate previous name-only suggestions without deleting cache files. Cached
suggestions are searchable. One generation action attempts all missing eligible descriptions, including dictionary keys containing Python keywords or hyphens. Up to three uncached sibling settings with the same task set share a schema-constrained JSON request. Each answer must identify its own valid task-evidence indices; malformed or unsupported grouped responses fall back to individual inference. Individual responses are checked for obvious type contradictions and non-description output. Valid answers are cached independently, not as one group. These structural checks cannot prove semantic accuracy. Exact documentation passages with a contradictory explicit boolean default are excluded and reported; other semantic conflicts still require review. Failed individual generation records a fixed diagnostic status, never raw model output; a failed refresh preserves the last valid answer. The backend supports explicit regeneration of one undocumented setting by ID (`generate-description settings --setting ID`) without overwriting authored descriptions, and cache-only `description-quality` reports coverage and missing reasons without returning values. Invalid individual answers do not block later items; an engine failure stops new inference. Completed results remain cached on cancellation, so repeat the action to resume. The completion report distinguishes generated, cached, missing and skipped entries. Refreshed descriptions are displayed even if settings edits are staged; the edited values and original validation snapshot remain unchanged. Files that disappear or become unparseable during a batch are skipped. AI is advisory: verify suggestions against static
analysis, actual configuration, source and deployment output. It does not
select targets, authorize tasks, edit settings, access a vault or execute
recommendations. It cannot inspect live target state.

### Backend commands

Run from the toolkit checkout with the model environment configured.
For independent projects, use the variables described in
[Project discovery and static analysis](#project-discovery-and-static-analysis).

```bash
backend=apps/pyinfra-manager/backend/manager.py
python3 "$backend" model-status
python3 "$backend" project-analysis
python3 "$backend" project-advice
python3 "$backend" project-advice --refresh
python3 "$backend" description-catalog tasks
python3 "$backend" generate-description tasks
python3 "$backend" generate-description settings
```

Static analysis and cache-only catalog lookups do not invoke inference.
Try a failure explanation without running a deployment using synthetic evidence:

```bash
python3 "$backend" explain-deployment \
  '{"successful":false,"mode":"preview","failure_signals":["connection"]}'
```

Supported failure signals: `connection`, `authentication`, `network`,
`package_lock`, `timeout`. An empty list means no recognized signal.
Explanations are hypotheses, not confirmed diagnoses.

### Privacy and performance

| Inference | Input supplied to the executable |
| --- | --- |
| Task description | Bounded Python syntax tree with literals and comments removed; identifiers can reveal project information. |
| Setting description | Setting identifier, editor type, and bounded sanitized usage from statically reachable deployment tasks. No configured values, inventory defaults or vault contents. Recognized boolean/None fallbacks, conventional control choices, bounded numeric operational defaults, operation labels, APT package IDs and application IDs are extracted from specific code contexts; ordinary task literals remain redacted. Matching local Markdown prose and task docstrings provide supplementary context. Credential-like passages, links, code blocks and common private literal formats are excluded, but arbitrary private prose cannot be reliably recognized: keep secrets out of project documentation and trust the local engine. Identifiers and task module names can reveal project information. Without observed usage, no AI suggestion is generated. |
| Project summary | Anonymous include graph, reference counts, known operation categories and fixed documentation-topic labels. No raw documentation, paths, hostnames or configuration values. |
| Failure explanation | Preview/apply mode and allowlisted failure classifications, never raw logs. |

The engine runs with a limited environment and a private mode-0700 runtime directory,
not an operating-system sandbox. Trust the engine and dependencies; arbitrary
executables are not guaranteed to be network-isolated. Requests use HTTP JSON
over a Unix-domain socket with a randomly generated API key in a mode-0600 file.
No TCP port, proxy, remote URL or prompt-bearing process argument is used.

The cache is under `${XDG_CACHE_HOME:-$HOME/.cache}/pyinfra-manager/descriptions`.
It must be owned by the current user, not be a symlink and have no group or
other permissions. Cache-only lookups do not create files. Changes to the
prompt, model or executable identity, size or modification time invalidate
the corresponding cache key. Disabling AI does not delete cached entries.

The desktop app owns a persistent AI worker that reuses the loaded server
between inference requests, including across pages and batches. The model
unloads after 120 seconds of inactivity (override with
`PYINFRA_MANAGER_AI_IDLE_SECONDS`, 1–3600 seconds), when disabled or changed,
on cancellation, or when Manager exits. Direct backend invocations reuse a
server within the command and stop it at exit. Each request has a 90-second
deadline and an 8192-token context. Manager does not expose controls for
changing context, GPU offload, threads or timeout. Normal page loading never
starts a server or generates new descriptions. The new structured-response
cache protocol does not reuse older CLI-generated entries; existing files are
not deleted.

### Troubleshooting

| Status | Action |
| --- | --- |
| `disabled` | Export the model variable before launch. |
| `unavailable` | Check model path, PATH, permissions and required libraries. |
| `ready` but inference fails | Test the model and engine directly. Readiness is not a model-load test. |
| `timeout` | Try a smaller model or faster compatible build. |
| `engine-error` | Check the reported exit or HTTP status, model compatibility, memory, server libraries and Unix socket support. |
| `invalid-output` | The generated answer is empty, contains nonprintable text, or exceeds its length limit. Description generation reports the specific reason and character count when applicable. Check model and server compatibility. |
| `unsafe-cache` | Inspect ownership and permissions; do not follow unexpected symlinks or weaken permissions. |
| `not-cached` | Request generation explicitly. |
| `cached` / `generated` | A cached or newly generated suggestion is available. |
| `complete` | No eligible missing descriptions remain. |
| `insufficient-evidence` | Some settings have no usable task evidence or the model could not establish their purpose; no guessed description is displayed. |
| `partial` | Some descriptions were generated, but others remain missing; review the reported reason and retry. |

For a direct Manager server smoke test with a synthetic prompt:

```bash
python3 apps/pyinfra-manager/backend/manager.py ai-setup-test "$PYINFRA_MANAGER_MODEL"
```

Real-model quality and hardware performance have not yet been benchmarked.

## Project discovery and static analysis

Alternative conventional entrypoints are supported: `hosts.py` for inventory,
`deployment.py` or `site.py` for deployment. Standard filenames take precedence;
ambiguous alternatives are rejected unless explicitly selected. For standalone backend use, set `PYINFRA_MANAGER_PROJECT` to the project root and `PYINFRA_MANAGER_INVENTORY` / `PYINFRA_MANAGER_DEPLOYMENT` to the chosen Python paths. Paths escaping the project (including symlinks) are rejected. Discovery never imports project Python. Projects without `group_data/`, `host_data/` or `tasks/` can use full deployment; the corresponding settings and task lists remain empty. Dynamic inventories that cannot be discovered statically require the pyinfra CLI. Literal disabled-host declarations are respected; an unresolved disabled-host declaration blocks deployment selection. Independent task selection requires the explicit project task selection contract. The bundled vault editor does not require toolkit scripts.

The read-only `project-analysis` command starts at the selected deployment
entrypoint and any explicitly declared selectable tasks. It follows literal Python
includes recursively (including file-relative `./` paths), and avoids cycles and
external files. Explicit task declarations are shown separately from observed include edges.
The toolkit test suite checks that its task declaration exactly matches its orchestration. It reports direct literal
`host.data` references separately from conservative module-level alias
inferences. Unresolved computed keys, dynamic or missing includes, and source
parse failures are reported without executing code. Diagnostics displays the
analysis, Settings shows matching configuration references, and the task picker
shows literal includes. Missing references do not prove that a setting is unused;
runtime dependencies and arbitrary aliases are not resolved. Results never
authorize independent deployment.

Deployment results also contain a structured advisory `analysis` object with
return-code status, recognized failure categories and explicitly reported
numeric change counters. Unknown output is not interpreted as zero changes.
Raw deployment output is not sent to the model by this analyzer.

The **Diagnostics** sidebar page displays static project analysis, configuration validation and optional AI project analysis. Overview retains project selection, basic project information and AI setup.

The AI setup wizard measures Linux `MemAvailable` (including reclaimable cache), not just completely unused RAM. If `/proc/meminfo` is unavailable, it conservatively falls back to free physical pages.
