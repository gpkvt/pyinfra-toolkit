# Changelog

All notable changes to this project are documented in this file.

Changes are tracked in date-based entries in this changelog and published as GitHub Releases from semantic-version tags. See [Releasing](docs/releasing.md).

- Add independent plain-file Proton Drive configuration backups, installer recovery and remote-only inventory with explicit publishing, without changing ordinary backup procedures.

- Add a separate read-only report of recorded Restic and SMART job outcomes.

## [16.12.2026]

- Remove leftover Sablier label and runtime-state collection from the independent upstream image freshness report; retain managed-project identity checks.

- Remove unused WireGuard comparison helpers and former COSMIC/Docker drift registries and runtime-only comparison APIs; exercise the real deployment templates directly and update obsolete audit references.

- Report only definite pyinfra dry-run changes as Nagios warnings by default, retain conditional counts and offer `--strict`; add safe task labels and classified failure diagnostics without exposing raw output.

- Add opt-in GitHub repository checkouts with home-relative destinations, initial branch/tag and HTTPS/SSH selection, and read-only dry runs without updating or deleting existing work.

- Replace the parallel configuration drift implementation with the native pyinfra JSON dry-run plan in `check-config.py`; remove the redundant Manager action, comparison modules, split privileged audit and audit-credential provisioning. Preserve independent inventory coverage, recorded job health, backup verification and upstream freshness reports.

- Honor existing unattended GPG configuration during drift checks while retaining batch mode, closed stdin, captured plaintext and bounded failure handling.

- Make configuration audit decryption noninteractive and support administrator-managed split user/system monitoring with machine-encrypted systemd credentials, strict child-report validation, and no sudo or GPG vault decryption during the split audit.

- Preserve ordinary drift results when optional vault unlocking fails, remove the pyinfra import dependency from vault selection, and support the nested COSMIC custom-file alias consistently in deployment and audit with conflict validation.

- Verify the stopped on-demand Samba configuration with positive deep upload ownership, saved helper and hook evidence, masked lifecycle and absence of stale session firewall tables; do not activate Samba.

- Aggregate positive Docker project and local Restic evidence; separate local configuration drift from image freshness and backup operation health while retaining unknown for missing credentials or unsupported runtime policy.

- Verify APT URL-backed keyrings against explicit complete public fingerprint sets or configured signing restrictions using read-only GPG metadata; unpinned URL keys remain unknown.

- Add an explicit administrator-only privileged retry for permission-denied local system drift checks without elevating the normal desktop audit; explicit vault access remains in the normal user process.

- Report matching saved Caddy and Dehydrated policy, Sablier provider state, LiMusic and Proton installations, and selected shell configuration as current independently of upstream freshness; retain unknown for unavailable required evidence.

- Allow MPD drift checks to report current when saved configuration, packages, scan state and selected service lifecycle are verified; check the desktop activation digest and retain unknown for unverified managed ACLs.

- Compare selected saved COSMIC component values using shared deployment rendering, inspect additive custom files, and report explicitly disabled features as not managed rather than unknown. Recognize AppArmor and UFW permission failures without exposing command output.

- Verify optional printer/scanner support packages, CUPS service and selected queues, and saved preferences in the local drift audit without probing devices.

- Extend local power and maintenance drift checks to selected installed packages, service state and optional policy files; isolate editor comparisons from unrelated environment entries.

- Reconcile selected default editor assignments in `/etc/environment`, removing stale duplicates while preserving unrelated configuration and avoiding no-op rewrites.

- Add opt-in sanitized reason codes for unknown drift results and verbose Nagios diagnostics without changing default output or alert semantics.

- Fix local drift audits that skipped user configuration when an otherwise literal home directory was referenced by backup settings; safely resolve simple same-file account string expressions.

- Add a read-only Nagios configuration drift plugin with standard exit codes, performance data and an audit timeout.

- Run both documentation build targets through the project Python interpreter to avoid stale or system MkDocs launchers.

- Isolate Manager CI native dependency installation from unrelated third-party APT repositories while retaining strict signed Ubuntu package validation.

- Automatically select a trusted LAN/Wi-Fi connection for Samba Dropbox, or create a temporary WPA2 local-only hotspot with DHCP when offline; keep fixed LAN/VPN mode available and clean up session-owned resources on stop.

- Fix MPD ACL reconciliation when widening a mask would expose previously masked permissions; preserve all other principals' effective access and keep unrelated latent bits masked.

- Automatically discover supported saved desktop, audio and font preferences, with family filters, explicit KDE Connect and paired Bluetooth opt-ins, conflict warnings and sync-all forwarding.

- Add preview-first inventory collectors for selected managed MPD server settings and SMART service/timer policies, including sync-all forwarding.

## [15.12.2026]

- Recognize containerd image manifest/index identities as well as classic configuration IDs during public upstream freshness checks; verify selected child manifests against their descriptors.

- Add explicit live Restic and Borg repository access, metadata integrity and full-data verification with vault opt-in, bounded execution, remote mount consent and private output.

- Add an explicit anonymous public upstream freshness audit for selected applications, Docker images and shell plugins without downloading or installing updates.

- Compare opted-in Docker command, entrypoint and healthcheck configuration against local image defaults; resolve generated AppFlowy environment chains and nested Compose variable operators without executing Compose.

- Check Samba session firewall and AppArmor policy and add explicit local-only recursive Samba upload and MPD ACL inspection.

- Extend read-only workstation drift checks to shipped shell resources, standard plugin and font presence, and reviewed custom Mullvad distribution policies.

- Inspect selected immutable Docker bind mounts, ports, restart and capability policy and opt-in runtime environment entries using batched local metadata queries.

- Share Docker service template and private environment options with the local audit, compare exact generated Compose and opt-in dotenv files, and check expected container service identities without running Compose.

- Remove the public Borgmatic fallback passphrase, require vault-only credentials, safely migrate matching legacy configurations and compare exact generated private configuration without repository access.

- Inspect Borgmatic root-only configuration metadata and opt-in invariant public policy without contacting the backup repository or exposing credentials.

- Check Samba generated auxiliary files and on-demand lifecycle, and MPD saved scan markers and selected systemd lifecycle without launching workloads.

- Compare generated Restic wrapper content, storage checker source, private notification configuration with opt-in vault access, and Flatpak public signing-key fingerprint sets.

- Check Docker local image identity, Sablier provider and battery monitor policy, and pinned Caddy build inputs without changing container state.

- Extend read-only drift checks to saved default VSCodium extensions, shell imports/plugins, selected application installations and firmware packages.

- Compare saved Caddy and Dehydrated configuration using the deployment route and certificate planners, without container or DNS operations.

- Check saved Mullvad extension sources and managed browser preference blocks without launching the browser.

- Check saved Restic and storage-health policies and timers without executing backup commands or accessing disks.

- Check saved Samba share/network/idle settings and MPD library/listener/audio settings without accessing live services.

- Audit WireGuard VPN boot enablement and conditional running state without activating the tunnel.

- Detect confirmed drift in managed Docker project ownership, saved unit policy and Sablier labels without changing container lifecycle or reading private Compose environments.

- Check saved WireGuard interface configuration and file metadata, with opt-in vault verification of private and peer settings, without activating VPN tunnels.

- Compare explicitly selected Flatpak package origins in the read-only local drift report without contacting remotes or changing installed packages.

- Extend read-only local drift checks to selected cron, SSH, UFW, Syncthing and APT source configuration, sharing deployment validation and rendering.

- Compare saved encrypted-storage and systemd-boot configuration, optional explicitly unlocked vault credentials, SSH key metadata and AppArmor enforcement in the local drift report; include its complete trusted helper bundle in Pyinfra Manager.

- Add opt-in VSCodium named profile creation through a private graphical session and application-owned registry.

- Expand local read-only configuration drift checks and explicitly report unsupported declared task inputs as unknown.

- Manage reviewed SANE scanner client settings and preview portable discovery.

- Provision opt-in vault-backed rclone crypt remotes, including guarded whole-file encrypted configuration updates.

- Check CUPS queue and user preference drift at execution time, after printing packages and the service are available, allowing fresh-install provisioning.

- Manage and synchronize selected GTK 3/4 themes, fonts, cursors and UI behavior through preserving user settings.ini merges with semantic no-op detection.

- Check actual Restic snapshot freshness by host and source set, with optional scheduled failure-handler integration.

- Monitor selected stable SMART/NVMe disks using independent health-check timers and optional failure handlers.

- Add opt-in ntfy and HTTPS webhook failure notifications with vault-only destinations and idempotent private provisioning.

- Extend selected PipeWire/WirePlumber, SDDM greeter and Fontconfig policies, including audio default volumes and named font substitutions.

- Manage and synchronize ordered, typed Fontconfig conditional rendering rules with selected text and numeric predicates.

- Manage reviewed per-device KDE Connect clipboard and notification plugin settings.

- Manage and synchronize selected plugin enablement for existing paired KDE Connect devices without altering trust or pairing data.

- Allow explicit creation of public HTTPS rclone HTTP remotes without contacting remote storage or redirecting existing remotes.

- Allow opt-in first-install COSMIC display state seeding only for an explicitly reviewed layout with matching connected DRM monitor fingerprints and resolutions.

- Manage and import additive extension selections for existing named VSCodium profiles without invoking the editor during discovery or dry-run.

- Manage and discover explicitly selected paired BlueZ device aliases and trust flags using the running D-Bus service without accessing pairing keys.

- Stage reviewed existing systemd-boot menu policy and selected stable boot entry titles without changing firmware.

- Stage selected GRUB menu and additive presentation-only kernel argument settings in an owned drop-in without regenerating boot configuration.

- Manage and synchronize selected logind lid, power-button and idle policies without restarting active sessions; include managed systemd policy contents in local drift reports.

- Manage selected Mullvad Browser bookmark/search policies and import explicitly reviewed saved resources without modifying profile databases.

- Manage selected VSCodium keybindings, snippets and resources of existing named profiles with additive synchronization.

- Manage explicitly reviewed COSMIC saved output groups and additional compositor preferences, with hardware matching and no live display changes.

- Align desktop feature and command references with implemented display restoration, profile resources and Bluetooth discovery.

- Manage credential-free rclone aliases/local remotes and verify selected non-secret existing remote definitions without changing credentials or endpoints.

- Manage and synchronize the KDE Connect local device name and explicit discovery addresses without touching pairing or keys.

- Synchronize reviewed persistent TLP policies and charge thresholds without changing power managers.

- Manage reviewed Zsh aliases, functions and literal environment settings, with preview-only imports by default.

- Retire the unused standalone Dehydrated deployment module; retain Caddy certificate renewal and all existing target data.

- Manage selected literal tmux options in a separate fragment with preview-first synchronization and no active session reload.

- Manage and synchronize selected Midnight Commander preferences and reconcile the existing Solarized skin within its correct INI section.

- Manage reviewed custom desktop application launchers with private additive synchronization, conflict protection and local drift detection.

- Manage and synchronize explicitly reviewed XDG user autostart entries and masks without executing applications or changing system-wide files.

- Manage selected Syncthing devices and additive shared folders through private local REST calls, with preview-first synchronization and new folders paused by default.

- Manage explicitly selected driverless IPP Everywhere queues and portable CUPS user defaults with read-only synchronization.

- Compare supported literal local inventory settings against persistent configuration with privacy-safe drift statuses, including an explicit Pyinfra Manager diagnostics action.

- Manage and synchronize selected portable PipeWire/WirePlumber, BlueZ, SSH server, PAM resource limits, GnuPG, GDM/SDDM/greetd and Fontconfig preferences without forcing service restarts.

- Add opt-in Restic backup, maintenance and sample-restore systemd timers and private verified sample restores without touching live data.

- Manage selected persistent NetworkManager profile properties and new Ethernet/WPA Wi-Fi profiles with private vault-backed keyfile seeding and no explicit connection activation.

- Manage signed user Flatpak remotes and selected explicit sandbox overrides with reviewed additive synchronization.

- Add opt-in TLP charge thresholds and power policies, smartd monitoring, and periodic unattended APT upgrades without automatic reboot.

- Manage explicitly reviewed custom systemd system/user units and drop-ins, with optional lifecycle state and change-triggered daemon reloads.

- Stage reviewed existing non-automatic LUKS data mappings in crypttab without unlocking devices.

- Manage selected persistent data mount records with safe additive fstab synchronization and no mount activation.

- Add opt-in non-secret Git preferences and aliases with preview-first synchronization, retaining the existing credential configuration.

- Manage selected desktop MIME defaults and home-relative XDG directory preferences with additive synchronization.

- Manage opt-in journald, timesyncd, sleep and core-dump policy drop-ins with selected-file inventory synchronization.

- Configure APT periodic refresh and unattended-upgrade intervals and import selected effective scheduling values without enabling upgrades or changing automatic reboot policy.

- Manage additive supplementary group memberships for an existing account and add a preview-first synchronization collector.

- Add a read-only local configuration coverage audit with privacy-safe metadata markers and optional JSON output.

- Report explicit preference and daemon families in configuration coverage audits instead of treating every sibling as declared; distinguish computed families from absent ones.

## [14.12.2026]

- Add an opt-in desktop MPD user service with native PipeWire output, private playback state, safe system-service migration and automatic library indexing.

- Manage opt-in MPD music library ACLs with safe traversal and inheritance; rescan on initial setup, music path changes, missing database or repaired access, retaining successful scan state across deployments.

- Exclude generated Python cache directories and bytecode from script deployment and command links, preventing UTF-8 decoding failures with `--diff` while preserving existing destination files.

- Add independent MPD server and terminal-client roles, a loopback-default systemd listener, ALSA playback, and managed configuration that preserves existing MPD configuration and state.

## [12.12.2026]

- Give the shell installer numbered stages, terminal-aware colors, explicit created/preserved statuses and vault-aware next steps while retaining plain non-interactive logs.

- Initialize APT sync exclusions and a private plaintext placeholder secrets template during bootstrap, preserving existing plaintext and encrypted vaults and coordinating with vault writers.

- Add a repeatable shell bootstrap installer with distribution-packaged prerequisites, optional development dependencies and non-overwriting inventory initialization; deployment remains an explicit separate step.

## [10.12.2026]

- Add opt-in Home Assistant Container with LAN discovery and persistent configuration under `~/.docker/homeassistant/config/`.

- Reuse successful inventory preflight checks and Docker account lookups within a deployment. Reduce Docker, Flatpak, Proton and Samba checks on unchanged targets while keeping runtime state checks read-only.
- Schedule Docker installation and directory setup once per target, independent of how many service modules import the Compose helper.
- Resolve Caddy, the Sablier plugin and Dehydrated releases concurrently, with one fallback read of the deployed Dockerfile.
- Add MkDocs [configuration examples](docs/configuration-examples.md) and a [command reference](docs/command-reference.md) for deployment, inventory synchronization and documentation builds.
- Add collapsible configuration samples for the system, workstation and Docker deployment catalog.

## [09.12.2026]

- Use GitHub CLI as the HTTPS credential helper for GitHub and Gist, retaining the existing credential store for other hosts.

## [06.12.2026]

- Rename the encrypted backup credential namespace to `backup_secrets`, retaining the inventory `backup` setting and rejecting the retired vault key before deployment.

- Provision the Restic password file from encrypted secrets, or preserve an existing password; fail when neither is available. Never generate or rotate credentials automatically.

- Display repository usage and synchronization hints during mandatory deployment preflight.

- Stop printing the system task documentation during USBGuard configuration.

- Correct GPG Vault Explorer menu extension matching for encrypted and plaintext files.

- Fix GPG Vault Explorer actions to target the clicked file; add encryption and read-only decrypted viewing, and preserve changed plaintext during encryption cleanup.

- Provision Restic password files from encrypted host secrets without overwriting different existing passwords; refuse backup when the managed exclusion file is missing.

- Add opt-in vault-backed Proton Drive rclone configuration at `~/.config/rclone/rclone.conf`; seed missing remotes without exposing credentials or replacing refreshed tokens.
- Reject explicitly retired configuration keys in the mandatory preflight, with host/source diagnostics and migration guidance; preserve custom variables and supported aliases.

- Extend Restic backup configuration with CACHEDIR.TAG exclusion, zstd compression, daily/weekly/monthly/yearly retention and interval-based manual integrity checks. Keep backup, snapshot removal and pruning explicit; never perform repository maintenance during deployment.

- Validate workstation feature and COSMIC component types during mandatory preflight; report accidental tuple assignments, non-Boolean enable flags and unattached COSMIC configuration-file settings before initialization.

- Add a mandatory configuration preflight before deployment initialization. Abort full and partial deployments, including dry runs, on duplicate top-level keys across active group and host data; report conflicting targets and source names without values.

- Replace the shared `workstation` dictionary with independent top-level feature settings, move backup configuration to host data, and migrate task gates, synchronization, examples and tests. Existing inventories must be migrated before deployment; see [configuration migration](docs/configuration.md#migrating-existing-configuration). Combined sync uses the workstation file for COSMIC by default.

- Add a combined inventory synchronization command with read-only preview, collector selection, shared CLI flags and explicit failure reporting.

- Add an experimental, opt-in TimeTagger Firefox/Mullvad compatibility startup patch for canvas sizing and login initialization; keep the upstream image and persistent data unchanged.
- Add an opt-in Restic workstation backup backend with local and rclone/Proton Drive targets, inventory-managed exclusion file and manual backup command; preserve Borgmatic and existing repositories.

- Skip general APT installation and conflicting power-manager removal when APT's read-only simulation confirms no changes, including multiarch packages and absent packages with virtual providers.

- Use the provisional net amount as the sole FinTS balance target in both enabled import modes; display the active balance policy, transaction mode and selected Firefly account ID to identify deployed behavior.

- Use ING's reported provisional net amount directly as the final account balance in effective FinTS mode, without adding the booked balance or relying on transaction sums; preserve booked-only mode and skip opening-balance updates if the selected amount is unavailable.

- Align Firefly's account balance after all FinTS imports through its native opening-balance account update instead of creating fictional transfers; preserve existing opening dates and legacy ledger history.

- Include future-dated FinTS provisional transactions in the current Firefly balance by capping their ledger date, retaining their original value date, and migrating unmodified still-reported entries in place. Fetch the correction input after all imports and use the exact Firefly balance-read timestamp for the correction.

- Import FinTS provisional transactions as ordinary withdrawals and deposits; convert unmodified legacy provisional transfers in place and retire confirmed booked replacements even when the pending response is incomplete or stale.

- Use the bank-reported account balance directly in both FinTS synchronization modes; never add pending amounts. Display the exact required correction and Firefly balance date.

- Synchronize FinTS balances independently of booked/provisional import outcomes and mismatched pending totals; use only bank-reported balances, retain uncertain provisional entries, and report warnings separately from verified balance corrections.

- Treat verified Firefly booked duplicates as successful imports even when counterparty metadata changed or duplicate errors are repeated or nested; show booked import, duplicate and failure counts and keep genuine failures distinct.

- Remove FinTS bank balance expiration, report the exact validation failure, and count and label new and already-imported provisional transfers before correcting the balance. Upgrade the previous verified source patch without recreating containers.

- Add an opt-in FinTS bank snapshot extension for separate MT940/CAMT provisional data, TAN-aware HKSAL balance retrieval, and verified EUR balance synchronization using explicit transfers against a dedicated excluded-net-worth clearing account. Effective mode maintains only verified importer-owned provisional transfers; booked mode previews them without posting provisional entries.

- Revert the experimental FinTS changes from PR #553 onward, including pending imports, custom duplicate handling, balance reconciliation and Firefly core patches. Retain only the original upstream TAN polling fix and image configuration. Existing financial data is not changed; recreate the two application containers and redeploy to remove previously installed source patches.

- Fix Firefly III 6.7.15 native reconciliation API crashes on an unresolved source account and prevent cash-account substitution on the opposite side. Apply only for enabled automatic reconciliation, using the official image and exact-match source guards.

- Verify removal of the legacy FinTS adjustment directly, then reconcile using the actual stable Firefly balance, even if its change differs from the deleted transaction's amount. Preserve the previous native patch for installed-container upgrades.

## [05.12.2026]

- Edit dynamic configuration mappings as key/value tags, use multiline JSON for safe structured collections, and let text inputs fill the settings width.

- Match Firefly directly to the FinTS booked balance using native reconciliation journals, without separately adding or subtracting pending amounts. Migrate only unmodified importer-owned legacy adjustments, preserve reconciliation history, and verify the resulting balance.

- Synchronize the authoritative account balance independently of rejected imports, preserve import warnings and report the correction transaction ID and verified remaining difference.

- Check both booked and pending Firefly entries before importing, retain booked matches on stale pending responses, and report ambiguous cross-state matches without duplicating entries.

- Reconcile FinTS ledger balances directly from booked and signed pending amounts, independently of available funds and credit limits.

- Allow a bank-reported booked-plus-pending balance target when credit information is unavailable; report specific adjustment validation failures.

- Verify Firefly duplicate responses before treating them as unchanged, distinguish pending reconciliation conflicts, and log skipped balance adjustments.

- Add opt-in account-scoped FinTS available-balance adjustment with ownership validation and post-write verification.

- Add an optional read-only FinTS balance inquiry and compare bank-reported balances with the Firefly account after import.

- Report FinTS per-transaction import failures and confirmed creates, narrow unreferenced pending conflict checks, and clarify completion counts.

- Repair invalid PHP namespace escapes in the FinTS sender in place and check generated PHP syntax in regression tests.

- Wire opt-in MT940 pending entries into FinTS review and Firefly import; retain ownership markers and reconcile exact matches without automatic deletion.

- Add a read-only FinTS pending/booked reconciliation preview with conservative unique reference matching.

- Inspect separate pending MT940 data for reference coverage and closing-balance availability without changing booked imports or logging banking values.

- Prevent duplicate FinTS form and completed statement submissions; report pending transaction payload availability without logging banking data or importing provisional entries.

- Keep Caddy certificate locks in volatile storage, start with existing loadable certificates without online renewal, and retry failed renewal jobs.
- Disable boot activation of the managed home VPN while retaining deployment-time network detection.

- Keep Advanced configuration and its task-reference toggle responsive during background Manager operations.

- Repair owned legacy Manager backup directory permissions before external editing; retain symlink and ownership protection and identify the failing directory.

- Rework Manager layout with persistent operation feedback and action controls, dedicated deployment results/review, inline task selection, and collapsed large settings lists.

- Generate related missing settings in small schema-constrained groups, validate evidence references and type consistency, cache answers independently, and provide individual regeneration and cache-only quality diagnostics.

- Enrich task-grounded Manager suggestions with bounded Markdown retrieval, task purpose, recognized semantic operation facts and source provenance.

- Trace AI setting evidence through mapping-entry loops and local helper calls, including APT repository configuration fields.

- Ground Manager setting suggestions in statically observed deployment task usage and setting types; skip unreferenced keys, preserve privacy and recover documentation from optional commented example entries.

- Replace interactive llama.cpp CLI parsing with a private authenticated Unix-socket JSON server, reuse loaded models in a cancellable desktop worker, unload idle models, and generate all missing eligible descriptions per action (including keyword and hyphenated setting keys).

- Extract generated answers from llama.cpp console transcripts before validating and caching descriptions; explain invalid outputs and verify settings editing without example files.

- Fix Manager settings discovery for Python-keyword dictionary keys with local AI enabled, isolate unreadable or malformed data files, and preserve Unicode inline comments.

- Restore deterministic timezone and locale selectors across standalone Manager data files while retaining application-specific text settings.
- Create configuration backups with private permissions before copying data and refuse unsafe backup directories.

- Restore static discovery of dictionary-based inventory groups in standalone Manager without executing project Python.

- Support alternate llama.cpp noninteractive options and report inference exit codes and actionable setup errors without exposing raw engine logs. Verify a generated smoke-test answer without the ordinary description length limit or response caching; tolerate terminal color formatting and classify engine failures without exposing raw logs.

- Discover installed local GGUF models in the Manager AI wizard without downloading them again.

- Move static and AI project analysis into a dedicated Diagnostics sidebar page.
- Offer a resource-checked, checksum-verified local model download in the AI setup wizard.

- Support the unified llama.cpp CLI (`llama cli`) alongside the standalone `llama-cli` executable in Manager.

- Add a guided local AI setup wizard with prerequisite checks, GGUF selection, synthetic inference testing and persistent opt-in preferences.
- Group Manager settings into independently collapsible dotted-path subsections within each configuration file.

- Simplify the Manager Secrets page to a native multiline JSON editor, remove search and discovery controls, and move external editing to the bottom.

- Keep complex and multiline Manager settings read-only rather than displaying truncated text; retain editable tags for simple string lists.
- Add an integrated Manager vault editor with optional session passphrase caching, static secret reference discovery and independent external editing. Coordinate creation and saves with a shared lock, reject unsafe runtime paths, and preserve ciphertext on unchanged or failed external edits. Report unchanged integrated vault saves and AI preference saves accurately.

- Group Manager settings into collapsible host/group file sections, omit repeated scope labels and preserve staged edits while navigating.

- Expand local AI setup and troubleshooting guidance; move graphical acceptance checks to development documentation.

### Fixed

- Pass individual exact host limits to pyinfra rather than comma-separated selectors or ambiguous group names; exercise the actual CLI against a disposable local target.

### Added

- Add an on-demand Manager full-validation workflow for Rust lint, tests and release linking, without expanding routine Manager checks or publishing artifacts.

- Discover nested inventory data and annotated settings, show unsupported and ambiguous settings as read-only, initialize only the selected config file, and report actual description-generation status.

- Add optional local AI project summaries and classified deployment-failure explanations, model readiness, cache refresh, and cancellable local operations without forwarding raw logs or configuration values.

- Analyze the selected deployment file, explicit project-owned task declarations and recursive literal includes, distinguish direct configuration references from inferred aliases, and show project analysis in Manager. Preserve project initialization during partial deployments and test the toolkit task catalog against its orchestration.

- Select custom inventory and deployment entrypoints in Manager and remember them separately for each project. Support minimal independent projects and report unsupported dynamic inventories.

- Discover alternate project entrypoints, report static task references and deployment failure signals, and derive task groups from source paths without Manager metadata.

- Display cached local AI descriptions in Manager task and settings searches and offer explicit generation of missing descriptions.

- Add an experimental opt-in local task description backend with literal-free syntax context and private caching.

## [04.12.2026]

- Simplify the README to a concise project overview, getting-started workflow, safety warnings and a single documentation directory link. Keep detailed maintenance instructions in the documentation.

### Added

- Discover Manager settings from project data files and support conventional literal inventory groups without requiring a toolkit checkout.

- Add inventory group targeting, searchable paginated responsive host selection, and default to all configured tasks in Pyinfra Manager.

- Expand Pyinfra Manager settings with searchable grouped host and workstation configuration, typed controls and batch saves with timestamped backups.

- Select multiple enabled inventory hosts in Pyinfra Manager and use clearer project-directory terminology.

- Discover selectable deployment entrypoints automatically, including infrastructure and individual COSMIC tasks.

- Add a scalable Pyinfra Manager application icon and install it with the desktop metadata.

- Support selected Docker services and workstation features through the existing deployment gates.

- Add cached, path-filtered Rust formatting and type checks for Pyinfra Manager without release builds or desktop artifacts.

- Track the Pyinfra Manager Cargo lockfile and use locked dependency resolution for normal builds, runs and Rust checks.

- Add a local Pyinfra Manager Makefile for building, checking, running, installing and upgrading the desktop app, with root-level build and check shortcuts.

### Changed

- Move shared configuration helpers to `helpers/`, Linkwarden synchronization to `scripts/sync-linkwarden.py` (preview by default; `--write` applies), and the Docker smoke fixture to `tests/fixtures/`.

- Allow latest compatible stable Python dependencies, require pyinfra 3.11.3 or newer for upstream APT fixes, and add `make upgrade` to refresh the local environment explicitly.

- Rename repository references and project metadata to `pyinfra-toolkit`; retain upstream pyinfra commands, dependencies and existing application identifiers.

### Fixed

- Align Pyinfra Manager settings inputs, offer system-backed locale and timezone choices, and use wrapping editable tags for list-valued settings.

- Correct third-party import ordering in deployment orchestration and Mullvad Browser tasks after the repository rename.

- Enable Material's offline search and local asset bundling by default; provide a standard HTTP build via `make docs-web`.

- Use consistent responsive page introductions across the overview, task references, desktop manager and upstream guide.

- Use the shared responsive page introduction on the Docker services guide.

- Generate explicit HTML links in local documentation so pages can be opened directly from the filesystem without directory URL resolution.

- Stack documentation introductions above width-responsive information cards, avoiding cramped columns and improving text readability.

- Use a standard `dev` optional dependency extra and select it explicitly in development commands, restoring compatibility with distribution-provided uv 0.4.21. Keep runtime dependencies and all existing explicit pins unchanged; check documentation builds with older and newer uv versions.

### Removed

- Remove dedicated MkDocs CI builds and the obsolete GitHub Pages publishing workflow. Retain local documentation builds and regression tests.

- Remove legacy deployed sync utility migration checks and cleanup operations from script deployment. Preserve existing files and links; use the repository-local sync tools.

## [03.12.2026]

### Fixed

- Use UFW inventory keys as firewall rule comments, reconcile existing comments in place, and reuse suitable unique comments during reverse synchronization.

- Warn about obsolete UFW inventory rules when `--remove` is omitted, without changing the additive default.

- Add opt-in UFW inventory reconciliation with `--remove`; preview obsolete rules and require `--write` to remove them from the selected inventory only.

- Prevent UFW reverse synchronization from importing incoming Samba allowances, including unrestricted TCP 445 and legacy NetBIOS ports; preserve explicit denies and existing inventory.

- Make synchronization diffs reviewable: show ordinary configuration values without display allowlists and group complete UFW rules; retain credential detection and write protection.

- Enable detailed synchronization diffs and verbose diagnostics by default; support `--no-diff` and `--no-verbose` to opt out.

- Separate synchronization discovery diagnostics from inventory changes: use `--verbose` for per-item exclusions and `--diff` for proposed changes only; retain actionable warnings.

- Simplify all inventory sync reports: concise default counts, grouped semantic `--diff`, single hidden-value updates and no duplicate package addition lines.

- Use native pyinfra downloads for Mullvad extensions, retaining staged promotion and retries. Ensure VPN activation has WireGuard tools and optional font extraction has unzip.

- Consolidate Zsh, playerctl and zplug dependencies into the core APT operation, avoiding duplicate package installation and excluding zplug from APT reverse sync.

- Show public APT repository metadata and signing-key fingerprints in synchronization reports; summarize key data without exposing credentials.

- Preserve additional safe APT repository options, disabled definitions and fingerprint-only signing restrictions during reverse sync.

- Preserve Deb822 inline public signing keys and multiple explicit APT keyring references, including fingerprint restrictions.

- Recognize distribution APT indexes using release metadata and local OS identity, and import existing public signing keys during source sync without requiring download URLs.

- Install Zsh before configuring it as the login shell so fresh deployments do not depend on a preinstalled shell; exclude its package from APT reverse sync.
- Add `--exclude-unverified` to exclude new APT packages with unverified repository portability while preserving existing inventory entries.

- Separate APT candidate availability from repository portability so standard distribution packages and custom mirrors are not incorrectly excluded; warn about unverified sources instead.

- Exclude custom workstation desktop task package lists from APT reverse sync in addition to literal task dependencies.

- Exclude release-specific kernel packages from APT reverse sync while retaining metapackages and ordinary versioned applications; report previously configured kernel releases without removing them.

- Exclude manual APT packages without a repository install candidate from reverse sync; report unavailable existing entries without removing them.

- Accept colon-separated USBGuard rule IDs during inventory synchronization and report malformed output without exposing rule contents.

- Exclude repository-owned VSCodium extensions from marketplace synchronization and installation, using their package manifests.

- Synchronize saved VSCodium settings while the editor is running, retrying concurrent saves without checking or stopping the editor process.

- Run Pylint in the project environment locally and in CI, with import-error checking enabled.

### Changed

- Check APT candidate repository portability during reverse synchronization and support opt-in import of missing signed repository definitions with explicit key URLs.

- Simplify Python dependency management to exact pins in pyproject.toml, with a Git-ignored local uv lock and no duplicate requirements exports. Fresh environments may resolve different indirect dependencies.

- Track the resolved Python dependency graph and package hashes in uv.lock; enforce locked installation in CI and local Makefile commands.

- Require positive Docker image inspection evidence before treating Sablier-managed containers as current; cover missing containers and inspection failures without starting idle containers.

- Exercise real pyinfra dry runs, first deployment, convergence and drift repair against an isolated COSMIC configuration fixture.

- Replace manual function-to-test mappings with measured line and branch coverage; strengthen the shared harness with independent operation results and explicit strict fact fixtures.

- Make regression assertions focus on batched extension checks, package compatibility ranges, actual APT imports and unique synthetic credential values rather than incidental counts or wording.

- Unify local and CI checks through Makefile targets, pin development tools, cache dependencies, report sanitized pytest failure summaries, and separate advisory complexity findings from required lint checks.

- Explain synchronization CLI destinations, source options and preview defaults; include udev usage examples and report selected/skipped rule filenames.

- List proposed IP addresses and hostname aliases in hosts synchronization summaries.

- List added, removed and updated Mullvad Browser preference keys in synchronization summaries without displaying preference values.

- Report inventory paths, extension additions/removals and settings or policy change counts in sync previews and writes without printing configuration values.

- Move inventory sync tools to repository-local `scripts/`, share safe preview/write options and retire recognized obsolete deployed copies.

- Generate the website changelog directly from the repository changelog instead of maintaining a duplicate.

### Added

- Withhold detected credentials during inventory synchronization, block sensitive proposed writes and offer explicit opt-in display with manual GPG vault guidance; never modify vault files.

- Add shared semantic change reporting and sanitized `--diff` to all inventory sync utilities, including nested settings and ordered rule positions.

- Support custom APT reverse-sync package exclusions from repeatable CLI flags and optional local exclusion files.

- Add additive inventory synchronization for APT, Flatpak, persistent system settings, hosts, selected udev rules, approved cron jobs and SSH client host entries.

- Add a read-only-by-default UFW reverse sync utility that imports additional manual rules while excluding inventory-managed and temporary Samba rules.

- Add `sync-vscodium.py` to preview or import portable user settings and installed extensions; deploy configured settings without removing unmanaged values.
- Add `sync-usbguard.py` to preview and import active USBGuard policy using the USBGuard CLI into local inventory, retaining rule order and the management flag without modifying the running daemon.

## [02.12.2026]

### Fixed

- Exclude volatile Mullvad Browser startup bookkeeping from preference synchronization and remove previously imported startup state without losing intentional settings.

### Changed

- Consolidate Docker endpoint configuration for managed hostnames, Caddy, Sablier and Dehydrated; retain independent manual entries and per-service overrides.

## [01.12.2026]

### Added

- Retire obsolete pyinfra-managed Compose projects, including paused containers, while preserving persistent data and reporting the names of removed containers ([#411](https://github.com/gpkvt/pyinfra-toolkit/pull/411), [#412](https://github.com/gpkvt/pyinfra-toolkit/pull/412)).
- Discover the default Mullvad Browser profile and synchronize portable preferences while preserving unmanaged settings ([#413](https://github.com/gpkvt/pyinfra-toolkit/pull/413)).

- Add an executable `scripts/stop-paused-containers.sh` maintenance command to unpause and gracefully stop paused Docker containers, report results, and preserve persistent service data without explicit container or volume removal.

### Changed

- Resolve latest stable Caddy, Sablier Caddy plugin and Dehydrated releases by default; retain optional version overrides.
- Check Docker registry digests before pulling images; default Sablier and Proton Drive CLI to latest stable. Preserve compatible database tags and reuse known releases during metadata outages.

## [19.11.2026]

### Added

- Added `sync-mullvad-browser.py` to safely preview or import installed Mullvad Browser extensions and managed `user.js` preferences into ignored `group_data/@local.py` or `group_data/workstation.py`. Only resolvable HTTPS extension URLs are exported; writes require `--write` and preserve unrelated inventory settings. Added optional `mullvad_browser_prefs` deployment support and regression tests.

- Added an opt-in Huginn Docker task with separate web/worker containers, PostgreSQL 16 Alpine, host bind-mounted database storage under `~/.docker/huginn/`, encrypted secret configuration, validation, Caddy routing guidance and tests. The HTTP endpoint is loopback-only on port `8028`, and agent egress uses Smokescreen by default.

- Added GitHub Actions checks for pytest, pre-commit and strict MkDocs builds on pull requests and `main`, with live README status badges. Added a separate **manual-only** GitHub Pages publishing workflow that validates documentation before updating `gh-pages`; no automatic publishing was restored.

### Changed

- Make the Firefly III FinTS importer image configurable without changing the default deployment; document recovery from an uninitialized FinTS dialog. Apply the exact-match upstream TAN polling fix #235 locally during deployment, without a custom image.

- Speed up Mullvad Browser extension reconciliation by checking all configured XPI files and URL markers in one privileged, read-only remote query instead of two queries per extension. Download only missing or outdated files; reject duplicate extension IDs and preserve retry/error behavior.

### Fixed

- Preserve Sablier-managed containers that are intentionally paused, stopped or merely created, instead of restarting them because a normal Compose `up -d` dry-run would start them. Still reconcile changed configuration, missing containers and label drift.
- Only create MDMesh runtime directories when absent; do not repeatedly reset ownership and permissions managed by containers.
- Check root-owned Mullvad Browser extension source markers with sufficient privileges and report failed XPI downloads as ignored errors rather than misleading successful changes. Continue deploying unrelated tasks.

- Avoid unnecessary Docker Compose/systemd service restarts when a dry-run reports network or image progress while all existing application containers are already running; only planned container lifecycle changes require reconciliation.

- Restored `cyclopts==4.25.3` and `python-dateutil==2.9.0.post0` across Python dependency manifests after incompatible Dependabot major upgrades broke dependency resolution. Added manifest compatibility tests and excluded unsupported major upgrades while `pyinfra==3.11.1` remains pinned.

- Changed Forgejo's default HTTP host port from `3000` to `8027` to avoid conflict with AdGuard Home's default web UI; validate configured ports without changing the container's internal `3000` listener. Existing explicit host-port overrides remain effective and require a matching Caddy reverse-proxy target.
- Flatpak install and update operations retry transient failures and do not abort unrelated deployment tasks after retries are exhausted. Failed downloads remain visible and are not reported as successful.

### Removed

- Removed all repository GitHub Actions workflows (automatic GitHub Pages publishing and manual COSMIC desktop application builds), along with obsolete workflow tests and GitHub Actions Dependabot updates. Documentation checks and application builds now require local execution.

## [17.11.2026]

### Added

- Added a native COSMIC desktop manager for browsing tasks, editing settings, validating configuration and running deployments with dry-run as the default ([#351](https://github.com/gpkvt/pyinfra-toolkit/pull/351)).
- Added a Linux x86_64 build workflow for the COSMIC desktop manager, packaging the executable, desktop entry and AppStream metadata as a downloadable archive ([#352](https://github.com/gpkvt/pyinfra-toolkit/pull/352)).
- Added an opt-in UFW example for public AdGuard Home DNS access, documenting TCP/UDP, IPv6 and open-resolver risks while keeping public access disabled by default ([#354](https://github.com/gpkvt/pyinfra-toolkit/pull/354)).

### Changed

- Reduced Flatpak application and runtime discovery to one remote-listing query across all configured user remotes, preserving explicit remote selection ([#377](https://github.com/gpkvt/pyinfra-toolkit/pull/377)).
- Added configurable AdGuard Home web UI port handling under `docker.adguard_home.web_port`; reconcile only the listen address, preserve other settings and restart the service only when the address changes ([#355](https://github.com/gpkvt/pyinfra-toolkit/pull/355), [#356](https://github.com/gpkvt/pyinfra-toolkit/pull/356), [#358](https://github.com/gpkvt/pyinfra-toolkit/pull/358)).
- Improved desktop-manager checkout discovery using environment, saved configuration, launch directory and executable parent directories, with validation and persistence of usable paths ([#368](https://github.com/gpkvt/pyinfra-toolkit/pull/368)).

### Fixed

- Fixed deployment initialization by avoiding host-fact calls before pyinfra binds the host context; corrected local-host secret selection and CI shell command handling ([#363](https://github.com/gpkvt/pyinfra-toolkit/pull/363)).
- Fixed host-secret lookup to fall back to the inventory alias when no explicit/system-hostname entry exists, while preserving explicit-hostname precedence and shared-secret merging ([#364](https://github.com/gpkvt/pyinfra-toolkit/pull/364)).
- Fixed MkDocs homepage heading rendering and strict documentation builds, including nested HTML/Markdown sections ([#361](https://github.com/gpkvt/pyinfra-toolkit/pull/361), [#366](https://github.com/gpkvt/pyinfra-toolkit/pull/366), [#367](https://github.com/gpkvt/pyinfra-toolkit/pull/367)).

### Documentation

- Added a complete feature and configuration reference indexing every task module, optional inclusion gate, workstation/COSMIC feature, Docker application and top-level configuration family; restored automatic GitHub Pages publishing on every main update.
- Added a Docker guide covering services, endpoints, storage, deployment lifecycle and security; expanded the task reference and homepage navigation ([#331](https://github.com/gpkvt/pyinfra-toolkit/pull/331), [#333](https://github.com/gpkvt/pyinfra-toolkit/pull/333)).
- Added a MkDocs-based project website and GitHub Pages publishing workflow, with strict build validation and PR builds that do not publish ([#322](https://github.com/gpkvt/pyinfra-toolkit/pull/322), [#337](https://github.com/gpkvt/pyinfra-toolkit/pull/337)).
- Added GitHub issue forms for bug reports and feature requests, and documented safe reporting and contribution guidance ([#321](https://github.com/gpkvt/pyinfra-toolkit/pull/321), [#371](https://github.com/gpkvt/pyinfra-toolkit/pull/371)).
- Documented GitHub Releases for semantic-version tags and the manual release process ([#338](https://github.com/gpkvt/pyinfra-toolkit/pull/338)).

## [14.11.2026]

### Added

- Added a Paperless consume-directory link at `~/Paperless` ([#214](https://github.com/gpkvt/pyinfra-toolkit/pull/214)).
- Added LiMusic AppImage deployment with checksum verification, an application icon and a COSMIC launcher ([#196](https://github.com/gpkvt/pyinfra-toolkit/pull/196), [#197](https://github.com/gpkvt/pyinfra-toolkit/pull/197)).
- Added LiMusic now-playing metadata integration for HyFetch ([#209](https://github.com/gpkvt/pyinfra-toolkit/pull/209), [#210](https://github.com/gpkvt/pyinfra-toolkit/pull/210), [#211](https://github.com/gpkvt/pyinfra-toolkit/pull/211)).
- Added configurable cron jobs ([#187](https://github.com/gpkvt/pyinfra-toolkit/pull/187)).

### Changed

- Replaced duplicated Dehydrated domain definitions with hostname-derived certificates, an explicit DNS-zone allowlist, manual hostname/IP exclusions, wildcard overrides and an automatic-discovery opt-out.
- Changed Sablier's default idle strategy to pause containers ([#256](https://github.com/gpkvt/pyinfra-toolkit/pull/256)).
- Changed cron deployment so removal-only changes do not start or restart the cron daemon ([#255](https://github.com/gpkvt/pyinfra-toolkit/pull/255)).
- Changed `hostnames` configuration to use lists; an empty list removes that IP's `/etc/hosts` entries ([#298](https://github.com/gpkvt/pyinfra-toolkit/pull/298)).
- Expanded COSMIC applet configuration and adjusted configuration-directory handling; expanded Docker application-service configuration ([#241](https://github.com/gpkvt/pyinfra-toolkit/pull/241), [#251](https://github.com/gpkvt/pyinfra-toolkit/pull/251), [#253](https://github.com/gpkvt/pyinfra-toolkit/pull/253), [#254](https://github.com/gpkvt/pyinfra-toolkit/pull/254)).

### Fixed

- Fixed Samba systemd state checks to use pyinfra's `Command` fact and normalize its line-based output ([#264](https://github.com/gpkvt/pyinfra-toolkit/issues/264)).
- Fixed fact-output handling and deployment idempotency across multiple tasks, including Docker, Caddy, Proton, LiMusic, Sablier and Syncthing ([#219](https://github.com/gpkvt/pyinfra-toolkit/pull/219)).
- Corrected `runas` shell argument handling, X11 cleanup, Mullvad Browser configuration and privileged script links ([#223](https://github.com/gpkvt/pyinfra-toolkit/pull/223), [#224](https://github.com/gpkvt/pyinfra-toolkit/pull/224), [#225](https://github.com/gpkvt/pyinfra-toolkit/pull/225)).
- Added validation for APT signing keys and sources, WireGuard, UFW, Docker power-save configuration and SSH key pairs ([#226](https://github.com/gpkvt/pyinfra-toolkit/pull/226), [#227](https://github.com/gpkvt/pyinfra-toolkit/pull/227), [#230](https://github.com/gpkvt/pyinfra-toolkit/pull/230), [#231](https://github.com/gpkvt/pyinfra-toolkit/pull/231), [#235](https://github.com/gpkvt/pyinfra-toolkit/pull/235), [#242](https://github.com/gpkvt/pyinfra-toolkit/pull/242), [#243](https://github.com/gpkvt/pyinfra-toolkit/pull/243), [#249](https://github.com/gpkvt/pyinfra-toolkit/pull/249), [#250](https://github.com/gpkvt/pyinfra-toolkit/pull/250)).
- Corrected Git credential file attributes, sudoers metadata, Flatpak update error handling, USBGuard restart behavior and Dehydrated certificate-expiry handling ([#228](https://github.com/gpkvt/pyinfra-toolkit/pull/228), [#229](https://github.com/gpkvt/pyinfra-toolkit/pull/229), [#232](https://github.com/gpkvt/pyinfra-toolkit/pull/232), [#233](https://github.com/gpkvt/pyinfra-toolkit/pull/233), [#252](https://github.com/gpkvt/pyinfra-toolkit/pull/252)).
- Fixed COSMIC applet configuration formatting and newline handling, Docker battery-stop retry behavior and configuration-directory creation ([#241](https://github.com/gpkvt/pyinfra-toolkit/pull/241), [#251](https://github.com/gpkvt/pyinfra-toolkit/pull/251)).

### Documentation

- Updated group-data examples and deployment documentation, including COSMIC, SSH, UFW and Sablier guidance ([#221](https://github.com/gpkvt/pyinfra-toolkit/pull/221), [#236](https://github.com/gpkvt/pyinfra-toolkit/pull/236), [#238](https://github.com/gpkvt/pyinfra-toolkit/pull/238), [#239](https://github.com/gpkvt/pyinfra-toolkit/pull/239), [#247](https://github.com/gpkvt/pyinfra-toolkit/pull/247)).
## [13.11.2026]

### Added

- Added the AppFlowy Self-Hosted Commercial Docker Compose deployment with PostgreSQL, MinIO and Search host bind mounts, encrypted credentials, loopback-only Nginx publishing, Caddy/Sablier integration and a basic Homepage link.

### Changed

- Changed COSMIC workstation settings to use the nested configuration structure and expanded configurable appearance, input and keyboard-shortcut settings ([#207](https://github.com/gpkvt/pyinfra-toolkit/pull/207), [#208](https://github.com/gpkvt/pyinfra-toolkit/pull/208), [#212](https://github.com/gpkvt/pyinfra-toolkit/pull/212)).
- Changed Flatpak installation to use the user scope, prefer Flathub and manage required runtimes ([#198](https://github.com/gpkvt/pyinfra-toolkit/pull/198), [#199](https://github.com/gpkvt/pyinfra-toolkit/pull/199), [#200](https://github.com/gpkvt/pyinfra-toolkit/pull/200), [#201](https://github.com/gpkvt/pyinfra-toolkit/pull/201), [#202](https://github.com/gpkvt/pyinfra-toolkit/pull/202), [#203](https://github.com/gpkvt/pyinfra-toolkit/pull/203)).
- Increased the default Sablier inactivity duration from 10 to 30 minutes ([#188](https://github.com/gpkvt/pyinfra-toolkit/pull/188)).

### Fixed

- Improved AppFlowy first-deployment handling and corrected Docker, Redis, Sablier and Caddy integration issues ([#159](https://github.com/gpkvt/pyinfra-toolkit/pull/159), [#160](https://github.com/gpkvt/pyinfra-toolkit/pull/160), [#161](https://github.com/gpkvt/pyinfra-toolkit/pull/161), [#181](https://github.com/gpkvt/pyinfra-toolkit/pull/181), [#182](https://github.com/gpkvt/pyinfra-toolkit/pull/182), [#183](https://github.com/gpkvt/pyinfra-toolkit/pull/183)).
- Corrected Linkwarden API handling and improved manual synchronization, collection grouping, filtering and favicon handling ([#162](https://github.com/gpkvt/pyinfra-toolkit/pull/162), [#164](https://github.com/gpkvt/pyinfra-toolkit/pull/164), [#165](https://github.com/gpkvt/pyinfra-toolkit/pull/165), [#175](https://github.com/gpkvt/pyinfra-toolkit/pull/175), [#178](https://github.com/gpkvt/pyinfra-toolkit/pull/178), [#186](https://github.com/gpkvt/pyinfra-toolkit/pull/186), [#193](https://github.com/gpkvt/pyinfra-toolkit/pull/193), [#194](https://github.com/gpkvt/pyinfra-toolkit/pull/194)).
- Corrected Docker systemd handling, LiMusic locale metadata and Homepage integration; added no-op detection to avoid unnecessary deployment operations ([#166](https://github.com/gpkvt/pyinfra-toolkit/pull/166), [#180](https://github.com/gpkvt/pyinfra-toolkit/pull/180)).

### Tests

- Expanded automated checks and behavioral coverage for the recent deployment changes ([#189](https://github.com/gpkvt/pyinfra-toolkit/pull/189), [#190](https://github.com/gpkvt/pyinfra-toolkit/pull/190), [#191](https://github.com/gpkvt/pyinfra-toolkit/pull/191), [#192](https://github.com/gpkvt/pyinfra-toolkit/pull/192)).


## [12.11.2026]

### Added

- Added Docker-based Caddy and Sablier deployment. Sablier uses the Docker provider and Compose labels to start application containers on demand; Caddy uses host networking to retain loopback upstreams.
- Added Dehydrated certificate renewal inside the Caddy container with the Hetzner DNS-01 hook. `dehydrated_domains` in `group_data/@local.py` supports multiple certificates, each defined by one list of primary name and SANs.
- Added Snipe-IT asset management with MariaDB, persistent host bind mounts under `~/.docker/snipe-it/`, encrypted application/database credentials, loopback publishing, Caddy reverse proxy and Homepage integration.
- Added custom Homepage API widgets for supported services and an RSS feed widget.
- Added on-demand Docker service startup with Sablier, including Homepage integration and dynamic loading pages.

### Changed

- Configured Homepage API requests to bypass Sablier so dashboard widgets remain available without starting application containers.
- Set Caddy's HTTP response deadline to two minutes.

### Fixed

- Made Sablier Compose service ordering deterministic.
- Corrected Caddy/Sablier route handler ordering and preserved response headers.
- Improved Docker and Caddy systemd execution under the configured user, including no-op detection to avoid unnecessary operations.
- Fixed Docker deployment and repository-check regressions.
- Added Sablier labels for configured Compose dependencies so they start with applications and can stop with the same session group.
- Removed overlapping certificate renewal during deployment, added Caddy container health checks, and kept Caddy state in explicit host bind mounts below `~/.docker/caddy/`.
- Replaced the broken in-container cron setup with an idempotently deployed user systemd timer that runs Dehydrated daily at 03:00.
- Created Dehydrated's configured `conf.d` directory in the Caddy image and fixed the Hetzner hook's handling of textual exit-hook arguments.
- Fixed Caddy deployment change detection so unchanged renewal, image-build, container-start and health-check operations are skipped.

## [11.11.2026]

### Added

- Added Firefly III with MariaDB, scheduled maintenance, and the FinTS importer; application, database and importer configuration persist under `~/.docker/firefly-iii/` with Caddy routes for both web interfaces.
- Added Paperless-ngx with PostgreSQL, Valkey, Gotenberg and Tika, persistent host-directory mounts under `~/.docker/paperless/`, and the `paperless.21x9.org` Caddy reverse-proxy route.
- Added the WG-Easy Docker service with persistent WireGuard configuration under `~/.docker/wg-easy/`, loopback-only administration UI publishing and Caddy reverse proxy integration.
- Expanded Homepage bookmarks with personal links grouped into Misc, Social, Entertainment and Proton categories, including locally stored service icons.
- Added local Homepage icon assets and idempotent synchronization to the dashboard's public icon directory.
- Added Homepage widgets for Miniflux, Forgejo and Portainer, with API credentials sourced from encrypted secrets ([#67](https://github.com/gpkvt/pyinfra-toolkit/pull/67), [#68](https://github.com/gpkvt/pyinfra-toolkit/pull/68), [#73](https://github.com/gpkvt/pyinfra-toolkit/pull/73)).
- Added the OpenWeatherMap widget with configurable API key and location ([#77](https://github.com/gpkvt/pyinfra-toolkit/pull/77)).

### Changed

- Centralized Docker-to-host UFW rules in the local host configuration ([#75](https://github.com/gpkvt/pyinfra-toolkit/pull/75)).
- Updated Homepage Docker networking to support HTTPS access to host-based services ([#74](https://github.com/gpkvt/pyinfra-toolkit/pull/74)).
- Changed the Homepage weather location to Cologne, Germany ([#80](https://github.com/gpkvt/pyinfra-toolkit/pull/80)).

### Fixed

- Corrected the Mullvad configuration structure ([#78](https://github.com/gpkvt/pyinfra-toolkit/pull/78)).
- Fixed a missing host import in the Homepage task ([#79](https://github.com/gpkvt/pyinfra-toolkit/pull/79)).
- Aligned Homepage icon directory and file permissions with the running container, preventing repeated permission changes on subsequent deployments.

### Documentation

- Expanded Homepage documentation for service bookmarks, Proton links, widgets, local icon assets and change-triggered container restarts.
- Documented the WG-Easy v15 deployment, storage and reverse-proxy setup.

## [10.11.2026]

### Added

- Added Linkwarden with PostgreSQL and Meilisearch, persistent Docker volumes under `~/.docker/linkwarden/`, configurable credentials, loopback publishing and Caddy integration.
- Added shared and per-host secret scopes with recursive host-over-shared merging, while retaining support for the legacy flat secrets format.
- Added the VS Code GPG Vault extension for file and selection encryption/decryption, including a keyboard shortcut to toggle file encryption ([#21](https://github.com/gpkvt/pyinfra-toolkit/pull/21)).
- Added VPN task integration with the Zsh configuration workflow ([#19](https://github.com/gpkvt/pyinfra-toolkit/pull/19)).
- Added the `gpg-vault` command-line helper for creating, editing, viewing, encrypting, decrypting and rekeying the GPG-encrypted secrets file. The helper is deployed with the user scripts and does not replace deployment-time secret loading ([#13](https://github.com/gpkvt/pyinfra-toolkit/pull/13)).
- Added a `uv` project configuration with a Python 3.12 development environment and a development dependency group for pytest, coverage, pre-commit and deptry ([#15](https://github.com/gpkvt/pyinfra-toolkit/pull/15)).
- Added Docker services for Forgejo, Portainer, TasmoAdmin, Wallabag and Vaultwarden, including persistent storage, local hostnames and Caddy reverse proxy integration ([#31](https://github.com/gpkvt/pyinfra-toolkit/pull/31), [#34](https://github.com/gpkvt/pyinfra-toolkit/pull/34), [#36](https://github.com/gpkvt/pyinfra-toolkit/pull/36), [#39](https://github.com/gpkvt/pyinfra-toolkit/pull/39), [#41](https://github.com/gpkvt/pyinfra-toolkit/pull/41)).
- Added a script to temporarily disable the keyboard for 60 seconds.
- Added Chromecast and DLNA firewall rules.
- Added task and module docstrings to improve documentation and discoverability.
- Added an opt-in workstation role with separate configuration for backup, power management, hardware, storage, peripherals, desktop utilities, and maintenance ([#4](https://github.com/gpkvt/pyinfra-toolkit/pull/4)).
- Added workstation backup tooling (Restic, Borg, Borgmatic, and rsync) and a configurable Borgmatic template with exclusion and retention settings ([#4](https://github.com/gpkvt/pyinfra-toolkit/pull/4)).

### Changed

- Updated the Docker service storage layout to use persistent volume directories and corrected service-specific volume mappings, including Wallabag and TimeTagger ([#42](https://github.com/gpkvt/pyinfra-toolkit/pull/42), [#43](https://github.com/gpkvt/pyinfra-toolkit/pull/43), [#47](https://github.com/gpkvt/pyinfra-toolkit/pull/47)).
- Replaced Wallabag bind-mounted application storage with Docker-managed named volumes to resolve SQLite permission problems; existing data requires manual migration ([#40](https://github.com/gpkvt/pyinfra-toolkit/pull/40)).
- Corrected TasmoAdmin's persistent data directory and container mount path ([#37](https://github.com/gpkvt/pyinfra-toolkit/pull/37), [#38](https://github.com/gpkvt/pyinfra-toolkit/pull/38)).
- Updated Forgejo SSH configuration and local hostname handling ([#32](https://github.com/gpkvt/pyinfra-toolkit/pull/32), [#33](https://github.com/gpkvt/pyinfra-toolkit/pull/33)).
- Updated the Miniflux local hostname configuration ([#35](https://github.com/gpkvt/pyinfra-toolkit/pull/35)).
- Switched GPG Vault encryption output to ASCII-armored format while retaining compatibility with existing binary ciphertext ([#45](https://github.com/gpkvt/pyinfra-toolkit/pull/45)).
- Corrected the UFW active-state fact handling ([#20](https://github.com/gpkvt/pyinfra-toolkit/pull/20)).
- Added JSON linting to the configured development checks ([#22](https://github.com/gpkvt/pyinfra-toolkit/pull/22)).
- Updated the VS Code GPG Vault workflow to replace existing destination files without prompting and remove plaintext after successful encryption.
- Updated the pinned pip dependency from 24.0 to 26.2 ([#16](https://github.com/gpkvt/pyinfra-toolkit/pull/16)).
- Improved APT repository handling, including automatic source renewal when repository configuration changes.
- Improved SSH key handling and generation.
- Improved documentation for deployment, system configuration, secrets, udev and USBGuard.
- Consolidated configured APT and Flatpak application installation into batch operations instead of creating one operation per package ([#4](https://github.com/gpkvt/pyinfra-toolkit/pull/4)).

### Security

- Restricted the deployed Borgmatic configuration file permissions from `0644` to `0600`, limiting access to the root-owned file ([#17](https://github.com/gpkvt/pyinfra-toolkit/pull/17)).

### Tests

- Added coverage for host isolation, nested secret merging, legacy compatibility, and invalid secrets documents.

### Documentation

- Expanded deployment and task documentation to cover Docker service dispatch, UFW rules and remote lockout risk, mocked pytest coverage and its GitHub Actions workflow, and the Borgmatic template's fallback-passphrase warning ([#14](https://github.com/gpkvt/pyinfra-toolkit/pull/14)).
- Documented the `gpg-vault` workflow, its commands, deployment, and security considerations ([#13](https://github.com/gpkvt/pyinfra-toolkit/pull/13)).
- Improved the Docker task reference, clarified service-specific configuration and storage behavior, and documented volume migration considerations ([#46](https://github.com/gpkvt/pyinfra-toolkit/pull/46), [#48](https://github.com/gpkvt/pyinfra-toolkit/pull/48)).
- Added usage instructions for udev and USBGuard.
- Added contribution guidelines and a security policy.
- Improved the README and deployment documentation.
- Reworked the README and expanded the task, system, and template documentation ([#1](https://github.com/gpkvt/pyinfra-toolkit/pull/1), [#3](https://github.com/gpkvt/pyinfra-toolkit/pull/3)).

### Fixed

- Separated Docker container-specific deployment from the main Docker setup and added it to the deployment entry point ([#4](https://github.com/gpkvt/pyinfra-toolkit/pull/4)). This avoids the multiple execution of deployment steps.

## [09.11.2026]

### Added

- Added automated APT package management and support for additional APT repositories and signing keys.
- Added Flatpak package and runtime management, including detection and removal of unused packages.
- Added COSMIC desktop panel and dock applet configuration.
- Added font deployment with optional Powerline font download and installation.
- Added SSH key management, including generation and deployment.
- Added system configuration management for hostname, timezone, keyboard layout, locale, and default editor.
- Added sudoers configuration.
- Added sysctl configuration options.
- Added udev rule management and USBGuard configuration for USB device access control.
- Added VSCodium extension installation.
- Added support for Waydroid, Synaptics, and WineHQ APT repositories.
- Added Mullvad browser extensions.

### Changed

- Replaced the keyboard-disabling Python script with a Bash implementation.
- Improved Chromecast and DLNA firewall rules.
- Improved detection of unused Flatpak packages and runtimes.
- Updated the Flatpak package list.

### Fixed

- Pull Docker images before starting systemd services to prevent startup timeouts.
- Fixed APT repository signing key formats.
- Fixed missing imports and errors occurring during dry-run execution.
- Fixed an incorrect applet ID in the COSMIC configuration.
- Fixed an incorrect parameter in the deployment documentation.
- Fixed various code quality and linting issues.

### Removed

- Removed automatic APT unused-package cleanup because it could report changes on every run due to the lack of dry-run support.

### Documentation

- Added deployment and system configuration documentation.
- Added information about secrets and SSH keys.
