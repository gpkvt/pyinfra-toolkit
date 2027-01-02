# Changelog

Notable user-facing changes to pyinfra-toolkit are recorded here, grouped by date and topic. This file is the source for the website changelog; GitHub Releases are published from semantic-version tags. See [Releasing](docs/releasing.md).

## Unreleased

### Added
- Add `make install`, which pulls, synchronizes the Python environment, and installs and restarts Pyinfra Manager. It never runs a deployment.
- Recognize checkouts whose origin uses a per-repository SSH host alias such as `git@github.com-owner.repository:owner/repository.git`. Previously the installer and `github_repositories` rejected them.

### Changed
- Replace the discontinued MinIO with [Silo](https://silo.pgsty.com/), a maintained fork, for the `minio` service and AppFlowy's file storage. Existing data, credentials, ports and configuration keys stay the same. Back up first, and **remove `docker.minio.image` from your host data** if it names a `minio/minio` image, because it overrides the new default; the deployment warns about it. See [Upgrade from MinIO](docs/docker/minio.md#upgrade-from-minio).
- Use the newest supported version of every Docker image. AdGuard Home, AppFlowy, Forgejo, Grav, Mosquitto, RabbitMQ, Redis, MariaDB, Valkey and the Firefly III cron container no longer stay on fixed or older versions. **Back up before the next deployment**: AdGuard Home moves to 1.0, AppFlowy to its current release, Redis to 8, and the MariaDB databases of Icinga and Snipe-IT to the newest long-term release. They convert their data on start and cannot simply be downgraded. Versions set in your own host data still apply; remove them to receive updates.
- Keep existing PostgreSQL databases on their major version and use PostgreSQL 18 for new installations of Huginn, Miniflux, Nextcloud and Paperless-ngx. `docker.miniflux.postgres_version` is now optional. A configured version that does not match the existing database stops the deployment. See [PostgreSQL major versions](docs/docker.md#postgresql-major-versions).
- Leave unchanged image and database version defaults out of the host data written by the Docker setup wizards, so they do not freeze the version.

### Fixed
- Show GPG's own message and the next step when the encrypted vault cannot be decrypted, instead of a Python traceback.
- Pass the encrypted administrator password to Grafana. Previously every deployment of `docker.grafana` failed with a missing `GF_SECURITY_ADMIN_PASSWORD`, and its data directory was not writable.
- Let Prometheus read its configuration and write its database. Previously the container restarted endlessly.
- Let Mosquitto start again after the first start. Previously every restart, including a host reboot, failed because the password file already existed.
- Close the old SSH port after a port change where systemd opens it. Previously an `sshd` left behind by the first start could keep port 22 open. Existing sessions stay connected, and affected hosts are repaired by the next deployment.
- Resolve the newest MDMesh release without GitHub's hourly API limit.
- Run Forgejo with the IDs of the configured host user. Previously it restarted endlessly unless that user had the ID 1000. Existing containers are recreated once.
- Leave the ownership and permissions of the TasmoAdmin and Grav data directories to their containers. Previously every deployment changed them back.
- Seed a new MDMesh database only after the server has finished its migrations. Previously a fast host could fail with `relation "plugins" does not exist`.
- Let Icinga 2 and Icinga Web 2 write their data directories, and copy the image's default Icinga 2 configuration once if none exists. Previously both containers restarted endlessly on a new installation.
- Use Tika 3 with Paperless-ngx. The `latest` Tika image is version 4, which Paperless-ngx cannot read, so importing Office documents and e-mails failed.
- Apply Fail2ban's SSH bans to a changed SSH port as well. Previously banned addresses were blocked on port 22 only and could continue on the configured port. Hosts with a changed port restart Fail2ban once.
- Fix a crash (`'HostData' object does not support item assignment`) that made deployments fail with the server role's firewall, OpenSSH, WG-Easy or Samba feature enabled, and a similar crash of the MPD user session. **These settings take effect with the next deployment**, including the hardened SSH policy and the firewall: review them and read [Lockout recovery](docs/lockout-recovery.md) first.
- Apply a changed `Port` in `server.ssh.options` where systemd opens the SSH port (`ssh.socket`, such as Ubuntu 24.04). Previously SSH stayed on the old port. **The next deployment moves SSH to the configured port**: update `ssh_port` in the inventory afterwards. The server firewall's default SSH rule now opens the configured port instead of always port 22, unless another rule mentions that port.
- Look for Flatpak on the target instead of the machine running pyinfra. Remote hosts with Flatpak were skipped if the local machine had none, and remote hosts without it were not skipped if the local machine had it. Remote hosts that were skipped are now managed: configured applications are installed, **all user-installed Flatpaks are updated and unused runtimes are removed**. If `flatpak_packages` is set for a host without Flatpak, the deployment shows a warning.
- Remove ZFS snapshot and scrub schedules that are no longer configured. Previously they kept running, and retired snapshot schedules kept pruning old snapshots. This includes schedules removed from the configuration **before this update**: the next deployment with `zfs.enabled` removes them, so add any that you still need. Snapshots are kept. With `zfs.enabled: False`, deployed schedules stay unchanged.
- Stop changing unrelated root crontab entries when ZFS schedules are updated or removed.
- Remove cron jobs that are no longer in `cron_jobs`. Previously they kept running on the target. The task now records what it deploys in `/var/lib/pyinfra-toolkit/cron-jobs.json` and keeps recorded jobs that were edited on the target. The first deployment reports this record as a change. For jobs you removed from the configuration **before this update**, set `present: False` once or delete them by hand. `tasks/cron.py` is now part of every deployment, but installs cron only if jobs are configured.
- Stop changing unrelated crontab entries. Updating or removing a job in `cron_jobs` also replaced or deleted other entries whose line contained the same command, for example `/usr/bin/backup --full` for the job `/usr/bin/backup`. **Check the crontabs** of hosts where you updated or removed jobs for missing entries.
- Remove sysctl parameters and udev rule files that are no longer configured. Previously they stayed on the target. The task now records what it deploys in `/var/lib/pyinfra-toolkit/system-settings.json` and removes only recorded entries that were not edited on the target. The first deployment reports this record as a change. Entries you removed from the configuration **before this update** are not recorded and must be deleted by hand.
- Keep one assignment per configured parameter in `/etc/sysctl.d/99-local.conf`. Changing a value and later changing it back left the wrong value last in the file, so it returned after a reboot. The next deployment repairs affected files.
- Remove `/etc/sudoers.d/99-local` when `sudoers_rules` is empty or missing. Previously, clearing the list left the old sudo rules active. Only a file with the header written by this task is removed. **Before deploying**, check that the deployment account does not need rules left over from an earlier configuration.
- Keep secrets and home directories separate when one run deploys several hosts. They were shared between hosts, so a host could receive another host's credentials or paths. Runs limited to one host were not affected. If you deployed several hosts together, check the credentials on those hosts and rotate any that reached the wrong one.
- Stop selecting vault entries for remote hosts by the hostname of the machine running pyinfra. Remote hosts now use their configured `hostname` or inventory name.
- **Custom tasks:** `builtins.secrets`, `builtins.homedir` and `builtins.flatpak` no longer exist. Use `host_secrets(host)` and `host_homedir(host)` from `common.py`, and call `initialize(host)` without `check_flatpak`.
- Compare ZFS sizes by their exact value, so settings such as `quota: "1.5T"`, `1024G` or `recordsize: "128k"` are no longer set again on every deployment, and differences hidden by rounded output are corrected.
- Pass dataset properties to `zfs create`, so creation-only properties such as `volblocksize`, `casesensitivity` and `normalization` take effect on new datasets and volumes.
- Refuse enabled ZFS snapshot schedules that share a dataset and prefix. Each schedule prunes every snapshot with its prefix, so two of them, including two that both used the default `pyinfra` prefix, could delete each other's snapshots. Give each schedule its own `prefix`; snapshots kept under the old prefix are no longer pruned automatically.
- Keep inventory edits aligned with the Python source in the Docker setup wizards and the Linkwarden, Mullvad Browser, USBGuard and VSCodium sync commands. Characters such as form feed or U+2028, or accented Homepage service names on the same line as their icon, could shift an edit and damage the host data file. The Docker wizards also handle a parenthesized last entry or a comma on its own line, and now refuse to write an edit that does not parse back to the requested configuration.
- Reject single backslashes in Docker setup wizard secrets, matching the deployment check. Previously only consecutive backslashes were refused, so the wizard could save a credential that deployment then rejected.
- Give Caddy-facing Docker services unique default host ports (Miniflux 8081, TimeTagger 8082, Portainer 9002) and reject duplicate host ports across configured automatic Caddy routes. Existing explicit port overrides are preserved; services using old defaults will reconcile their published ports on deployment without touching persistent data.

### Added
- Add a [lockout recovery guide](docs/lockout-recovery.md) for SSH, firewall, Fail2ban, sudo and USBGuard, including a timed rollback before risky deployments.
- Add opt-in ZFS management for explicitly configured pools, datasets, selected properties and named snapshots, with stable disk-ID validation, scheduled snapshots/scrubs and prefix-scoped retention; pool/dataset destruction remains unmanaged.
- Integrate Samba into the opt-in Server role through `server.samba.enabled`, reusing the existing native on-demand task and top-level Samba share/network configuration.
- Integrate WG-Easy into the opt-in Server role through `server.wg_easy.enabled`; it continues using the normal Docker dispatcher, Compose lifecycle and persistent host bind mount, with existing `docker[\"wg-easy\"]` overrides retained.
- Add opt-in Grafana, Prometheus, Redis and RabbitMQ Docker tasks with loopback-only ports, encrypted service credentials where required, persistent host bind mounts, service guides and dispatcher coverage.
- Add opt-in authenticated Mosquitto MQTT and loopback DNSCrypt Proxy Docker tasks, plus native public-key-only Dropbear SSH and Fail2ban system services with validated SSH settings, trusted-IP allowlists and service-specific operator documentation.
- Add interactive setup wizards for all 32 Docker services, with preview-first host-data prompts, service-specific secret generation, host-scoped encrypted-vault updates and safe preservation of unrelated configuration.
- Add an explicit `--show-secrets` option to Docker service wizards, printing newly generated or entered credentials only after a successful encrypted write and only to an interactive terminal.
- Add Nextcloud with ONLYOFFICE as an opt-in Docker service, backed by PostgreSQL and Valkey, with vault-managed credentials, persistent host bind mounts, configurable images/ports/domain and reverse-proxy guidance ([#740](https://github.com/gpkvt/pyinfra-toolkit/pull/740)).
- Add independent plain-file Proton Drive configuration backups, installer recovery and remote-only inventory with explicit publishing; keep this separate from ordinary backup workflows.
- Add a read-only summary of recorded Restic and SMART job outcomes.

## [16.12.2026]

### Configuration and deployment
- Add opt-in GitHub repository checkouts with home-relative paths, branch/tag selection and HTTPS/SSH support; dry runs remain read-only.
- Remove the obsolete parallel drift framework and its registries, helpers, Manager action and split privileged audit. Use pyinfra's native JSON dry-run plan for deployment drift while retaining independent coverage, backup health, job health and upstream freshness reports.
- Improve the configuration preflight, audit secret handling, nested COSMIC custom-file aliases and selected feature comparisons.
- Add selected desktop, audio, font, MPD and SMART preference discovery and preview-first inventory synchronization.

### Monitoring and diagnostics
- Make Nagios deployment checks warn only for definite dry-run changes by default; retain conditional counts and add strict mode, safe task labels and classified failure messages.
- Add read-only configuration drift monitoring with standard Nagios exit codes, performance data, timeouts and optional reason codes.
- Improve audit handling for unavailable credentials, unsupported policy, permission failures and incomplete evidence; keep unknown distinct from drift.

### Networking, storage and services
- Improve Samba Dropbox connectivity selection and optional temporary local hotspot lifecycle.
- Correct MPD ACL reconciliation to preserve other principals' effective permissions and masked access.
- Extend read-only checks for Docker, APT, WireGuard, Caddy, Flatpak, Samba, MPD, Restic, SMART, printer/scanner and selected desktop/system policies.

### Tooling
- Run documentation builds with the project Python environment to avoid stale system MkDocs launchers.
- Isolate Manager CI dependency setup from unrelated third-party APT repositories.

## [15.12.2026]

### Backup and integrity
- Add explicit Restic and Borg repository access, metadata integrity and full-data verification, with vault opt-in, bounded execution, remote-mount consent and private output.
- Add read-only checks for Restic freshness, Borgmatic policy, generated backup wrappers and storage-health timers.

### Read-only audits
- Add anonymous upstream freshness checks for selected applications, Docker images and shell plugins without downloading or installing updates.
- Extend saved-configuration checks across Docker Compose, Caddy/Dehydrated, Samba, MPD, WireGuard, Flatpak, VSCodium, shell plugins, firmware, systemd and desktop preferences.
- Check selected Docker image identity, bind mounts, ports, restart/capability policy and opt-in runtime environment without starting or changing containers.
- Remove the public Borgmatic fallback passphrase, require vault-only credentials and safely migrate matching legacy configurations.

## [14.12.2026]

### Configuration and desktop
- Expand read-only configuration drift checks and report unsupported declared inputs as unknown rather than silently treating them as current.
- Add opt-in VSCodium profile and extension management, selected KDE Connect settings, Bluetooth aliases/trust state, desktop MIME/autostart preferences and reviewed custom launchers.
- Manage selected GTK themes, fonts, cursors, Fontconfig rules, COSMIC display groups, Mullvad Browser preferences, tmux and Midnight Commander settings.
- Add preview-first synchronization for selected Zsh, Git, rclone, NetworkManager, Flatpak, SSH, CUPS, Syncthing, systemd, boot, journald, logind, TLP and supplementary-group configuration.

### Storage, backup and maintenance
- Add selected persistent mount and LUKS mapping configuration without activating mounts or unlocking devices.
- Add opt-in Restic backup, maintenance and sample-restore timers; keep live data untouched.
- Add selected Restic snapshot freshness and SMART/NVMe monitoring with optional failure handlers.
- Add vault-backed ntfy and HTTPS webhook notifications with private configuration.

### Inventory and audit
- Add read-only local configuration coverage reporting with privacy-safe metadata and optional JSON output.
- Improve inventory synchronization diffs, source diagnostics and privacy safeguards; keep preview as the default and require explicit write authorization.

## [12.12.2026]

### Installation and recovery
- Add a repeatable shell bootstrap with numbered stages, terminal-aware colors, created/preserved statuses and vault-aware next steps.
- Initialize APT sync exclusions and a private plaintext secrets placeholder only when missing; preserve existing inventory, plaintext secrets and encrypted vaults.
- Keep installation/bootstrap separate from deployment and avoid overwriting user configuration.

## [10.12.2026]

### Docker and documentation
- Add opt-in Home Assistant Container with LAN discovery and persistent configuration.
- Reduce redundant Docker, Flatpak, Proton, Samba, inventory preflight and account checks; share safe facts and schedule common Docker setup once per target.
- Resolve Caddy, Sablier and Dehydrated release metadata concurrently with bounded fallback behavior.
- Add MkDocs configuration examples, command reference and collapsible deployment samples.

## [09.12.2026]

### Developer workflow
- Use GitHub CLI as the HTTPS credential helper for GitHub and Gist while retaining the existing credential store for other hosts.

## [06.12.2026]

### Security and configuration
- Move backup credentials to the encrypted `backup_secrets` namespace; retain inventory backup settings and reject the retired vault key with migration guidance.
- Provision Restic credentials from encrypted secrets or preserve existing passwords; fail safely if neither is available and never generate or rotate credentials automatically.
- Add mandatory duplicate-key and retired-key preflight checks before full or partial deployments, including dry runs.
- Split workstation configuration into independent top-level feature settings and migrate tasks, sync tools, examples and tests; document the inventory migration.
- Add combined inventory synchronization with preview, collector selection and shared CLI options.
- Add opt-in Proton Drive rclone configuration without exposing credentials or replacing refreshed tokens.
- Improve Restic exclusions, compression, retention and explicit integrity checks; keep backup, pruning and snapshot removal outside deployment.
- Validate workstation and COSMIC configuration types before deployment.

### Firefly III / FinTS
- Rework balance and transaction synchronization around verified bank-reported balances, booked and provisional transaction states, duplicate detection and explicit warnings.
- Revert experimental importer and Firefly source patches from PR #553 onward; retain the upstream TAN polling fix and image configuration only. Existing financial data is not changed by the deployment rollback.

## [05.12.2026]

### FinTS and Firefly III
- Add conservative read-only balance and pending/booked reconciliation previews, unique reference matching and import outcome reporting.
- Improve duplicate and conflict detection, preserve importer ownership markers and verify any enabled balance adjustment after writing.
- Keep bank balance checks independent of import outcomes and avoid automatically deleting uncertain or unmatched transactions.

### Pyinfra Manager
- Improve responsive layout, operation feedback, task selection, settings grouping, staged edits and backup safety.
- Add static project analysis, task/configuration discovery, custom inventory and deployment entrypoints, and classified deployment diagnostics.
- Add opt-in local AI setup, cached task/settings descriptions, private authenticated inference, cancellable operations and local model discovery. Keep project data and raw logs private.

## [04.12.2026]

### Project and developer experience
- Simplify README and move detailed usage into documentation.
- Add configuration discovery, host/group targeting, searchable settings and typed controls to Pyinfra Manager.
- Move shared helpers to `helpers/`, Linkwarden sync to `scripts/` and test fixtures to `tests/fixtures/`.
- Standardize local development checks, Python dependency management, documentation builds and repository naming.
- Remove obsolete deployed sync-tool migration cleanup; preserve existing deployed files and links.

## [25.12.2026]

### Added
- Add opt-in Icinga 2 with Icinga Web 2 and MariaDB, Munin master monitoring, and loopback-only Postfix outbound SMTP relay Docker tasks.
- Add encrypted Icinga/Web and Postfix upstream credentials, host bind-mount persistence, service dispatch, examples, operator docs and regression coverage.

## [03.12.2026]

### Inventory synchronization and quality
- Add preview-first synchronization for APT, Flatpak, system settings, hosts, udev, cron, SSH, UFW, VSCodium and USBGuard.
- Improve grouped semantic diffs, concise summaries, verbose discovery, credential detection and write protection.
- Preserve APT repository metadata, public signing keys, disabled sources and signing restrictions; warn when repository portability cannot be verified.
- Add repository-local sync tools with shared safe CLI options and explicit `--write` authorization.
- Unify local and CI checks through Makefile targets, pinned development tools, dependency caching and sanitized test summaries.
- Add behavioral and coverage-driven regression tests with strict facts and isolated deployment fixtures.

## [02.12.2026]

### Changed
- Exclude volatile Mullvad Browser startup state from preference synchronization.
- Consolidate Docker endpoint configuration for managed hostnames, Caddy, Sablier and Dehydrated while preserving manual entries and service overrides.

## [01.12.2026]

### Docker lifecycle and browser preferences
- Clean up obsolete pyinfra-managed Compose projects, including paused containers, while preserving persistent data and reporting removed container names.
- Add portable Mullvad Browser preference synchronization and a maintenance command to gracefully stop paused containers without removing containers or volumes.
- Resolve latest stable Caddy, Sablier plugin and Dehydrated releases by default; retain version overrides and digest-aware image updates.

## [19.11.2026]

### Added
- Add safe preview/write synchronization for Mullvad Browser extensions and managed preferences.
- Add opt-in Huginn with separate web/worker containers, PostgreSQL, encrypted credentials, persistent host bind mounts, loopback publishing and Caddy guidance.
- Add opt-in MinIO S3-compatible object storage with loopback API/console, persistent host bind data, encrypted root credentials and a preview-first configuration wizard.
- Add GitHub Actions for pytest, pre-commit and strict MkDocs checks; keep GitHub Pages publishing manual-only.

### Changed and fixed
- Make the Firefly FinTS importer image configurable and apply the exact-match upstream TAN polling fix without a custom image.
- Improve Mullvad extension reconciliation, retries and duplicate-ID validation.
- Preserve intentionally paused, stopped or created Sablier-managed containers during deployments.
- Avoid resetting MDMesh runtime directory ownership and permissions.
- Fix Docker Compose/systemd change detection, dependency compatibility and Forgejo host-port conflict.

## [17.11.2026]

### Added
- Add the native COSMIC Pyinfra Manager, configuration editor, validation and dry-run-first deployment workflow.
- Add an opt-in public AdGuard Home DNS example with TCP/UDP, IPv6 and open-resolver warnings.

### Changed and fixed
- Improve Flatpak discovery and AdGuard Home web-port configuration.
- Fix deployment initialization, host-secret selection, Manager checkout discovery and MkDocs rendering.

### Documentation
- Add task, feature, configuration and Docker service references; document release tags, deployment lifecycle, storage and security.
- Add issue templates, contribution guidance and project website support.

## [14.11.2026]

### Added
- Add LiMusic AppImage deployment, metadata integration, configurable cron jobs and Paperless consume-directory shortcut.

### Changed
- Simplify Dehydrated certificate discovery and expand COSMIC applet and Docker service configuration.
- Change Sablier idle behavior to pause containers and avoid cron daemon restarts for removal-only changes.

### Fixed
- Improve pyinfra fact handling and idempotency across Docker, Caddy, Proton, LiMusic, Sablier and Syncthing.
- Validate APT sources/signing keys, WireGuard, UFW, Docker power-save and SSH key configuration.
- Correct Git credential attributes, sudoers metadata, Flatpak error handling, USBGuard restarts and certificate-expiry handling.

## [13.11.2026]

### Added
- Add AppFlowy Self-Hosted Commercial with PostgreSQL, MinIO and Search, encrypted credentials, loopback publishing and Caddy/Sablier integration.

### Changed and fixed
- Expand COSMIC settings and switch Flatpak deployment to user scope with Flathub and runtime management.
- Improve AppFlowy first deployment, Linkwarden synchronization, Docker systemd handling, LiMusic locale metadata and Homepage integration.
- Add no-op detection to reduce unnecessary deployment operations.

## [12.11.2026]

### Added
- Add Docker-based Caddy and Sablier, on-demand application startup, Dehydrated DNS-01 certificate renewal and Snipe-IT asset management.
- Add Homepage API/RSS widgets and application loading pages.

### Changed and fixed
- Improve Caddy/Sablier routing, Compose ordering, service health checks, systemd execution and certificate renewal scheduling.
- Keep Caddy state in persistent host bind mounts and avoid unnecessary rebuilds, restarts and health checks.

## [11.11.2026]

### Added
- Add Firefly III with MariaDB and FinTS importer, Paperless-ngx with PostgreSQL/Valkey/Tika/Gotenberg, and WG-Easy with persistent configuration.
- Expand Homepage bookmarks, local icons, API widgets and weather integration.

### Changed and fixed
- Centralize Docker-to-host firewall rules and improve Homepage networking.
- Fix Mullvad configuration, Homepage imports and container icon permissions; document service storage and reverse proxy setup.

## [10.11.2026]

### Added
- Add Linkwarden, shared/per-host secret merging, GPG Vault editor/CLI, Docker services (Forgejo, Portainer, TasmoAdmin, Wallabag, Vaultwarden), workstation roles and backup backends.
- Add APT/Flatpak batching, SSH key management, system settings, COSMIC applets, udev/USBGuard, VSCodium extensions and developer environment tooling.

### Changed and fixed
- Improve Docker persistent storage mappings, Forgejo/Miniflux hostnames, APT repository reconciliation, SSH handling, GPG Vault compatibility and UFW facts.
- Add JSON linting, task/module docstrings and safe private Borgmatic configuration.
- Expand deployment, secrets, Docker, backup, udev and USBGuard documentation and test coverage.

## [09.11.2026]

### Initial toolkit
- Add foundational APT and Flatpak package management, COSMIC applets, fonts, SSH keys, hostname/timezone/locale/editor settings, sudoers, sysctl, udev, USBGuard and VSCodium extensions.
- Add Mullvad Browser extensions, Waydroid, Synaptics and WineHQ repository support.
- Establish deployment, system configuration, secrets and SSH documentation.
- Replace automatic APT unused-package cleanup with explicit safe behavior because it could report changes repeatedly without reliable dry-run support.
