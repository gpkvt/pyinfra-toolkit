# pyinfra-toolkit

[![License](https://img.shields.io/github/license/gpkvt/pyinfra-toolkit?label=license)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Pytest](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/pytest.yml/badge.svg?branch=main)](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/pytest.yml)
[![Pre-commit](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/pre-commit.yml/badge.svg?branch=main)](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/pre-commit.yml)
[![Docs and syntax](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/docs-check.yml/badge.svg?branch=main)](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/docs-check.yml)
[![Manager check](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/manager-check.yml/badge.svg?branch=main)](https://github.com/gpkvt/pyinfra-toolkit/actions/workflows/manager-check.yml)

Declarative Linux infrastructure, server and workstation automation powered by [pyinfra](https://pyinfra.com/), targeting Debian and Ubuntu. Manage local and remote hosts through reusable tasks, inventory and host-specific configuration.

## Features

- System configuration, package management and security
- Networking, [server role services](docs/server-examples.md), and Docker application deployment, including [MPD server and clients](docs/configuration.md#music-player-daemon-mpd)
- Desktop, workstation and developer environments, including [GitHub repository checkouts](docs/configuration.md#github-repository-checkouts)
- Inventory synchronization, including automatic portable preference discovery and selected MPD/SMART monitoring settings (preview all with `python3 scripts/sync-all.py`)
- Read-only [configuration coverage audit](docs/command-reference.md#audit-local-configuration-coverage) and [Nagios configuration check](docs/command-reference.md#nagios-configuration-check)
- GPG-encrypted secrets management and [independent Proton Drive configuration file backups and remote inventory](docs/deployment.md#proton-drive-configuration-storage)
- Native COSMIC deployment manager

Optional features are controlled by configuration and prerequisites.

## Getting started

### Quick installation

For a public checkout, run as your normal user:

```sh
curl -fsSL https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh | sh
```

This clones the toolkit into `~/pyinfra-toolkit`, installs missing Git and uv distribution packages through APT, synchronizes the Python environment and creates missing configuration files, APT sync exclusions and a private placeholder `secrets.json` from the tracked examples if neither secrets file exists. It does not run a deployment, update an existing checkout, overwrite inventory or modify existing secrets. Review the template, remove unused entries, replace placeholders privately and encrypt it with `bash files/scripts/gpg-vault encrypt` before using it for deployment.

For configuration recovery or remote-only inventory, see [Proton Drive configuration storage](docs/deployment.md#proton-drive-configuration-storage). The installer reports five stages, distinguishes created and preserved files, and prints configuration-specific next steps. It uses color only on interactive terminals; use `--no-color` or `NO_COLOR=1` for plain installer messages. Git, APT and uv retain their own live output.

For options, authenticated private-repository access, prerequisites and a download-before-execution alternative, see the [installation guide](docs/deployment.md#install-the-toolkit).

### Manual installation

For a fresh checkout, install Python and your distribution's [uv](https://docs.astral.sh/uv/) package.

```bash
git clone https://github.com/gpkvt/pyinfra-toolkit.git
cd pyinfra-toolkit
uv sync
source .venv/bin/activate
cp group_data/@local.py.example group_data/@local.py
cp group_data/workstation.py.example group_data/workstation.py
cp group_data/server.py.example group_data/server.py
```

Review `inventory.py` and the host/group configuration. Replace placeholders, check enabled targets, connection settings and privileges, and enable only the features you need. Keep private data out of Git and credentials in the encrypted vault. Existing inventories using the former `workstation` dictionary must follow the [configuration migration](docs/configuration.md#migrating-existing-configuration) before deployment. The mandatory [configuration preflight](docs/configuration.md#duplicate-configuration-keys) rejects duplicate top-level keys across active configuration sources before preparing operations.

> [!WARNING]
> Deployments can change packages, services, authentication, networking, firewall and USB authorization rules. A mistake can interrupt access. Use a disposable or recoverable target, maintain backups and never deploy the example configuration unchanged. Read [Lockout recovery](docs/lockout-recovery.md) before changing access-related settings.
>
> **Borgmatic:** set the repository passphrase as `backup_secrets.borgmatic_passphrase` in the encrypted vault before enabling it. Earlier versions used a public fallback passphrase. Treat repositories created with it as compromised and follow [Secrets](docs/secrets.md) to change it.

Preview and inspect the planned changes before applying:

```bash
pyinfra inventory.py deploy.py --dry --diff
```

To restrict a preview to the machine running pyinfra, add `--limit @local`. When the preview is satisfactory, apply with the same target selection and omit `--dry`.

## Pyinfra Manager

The optional native COSMIC desktop application requires GNU Make, Rust/Cargo and the native development libraries required by [libcosmic](https://github.com/pop-os/libcosmic).

Build and optionally install it from the project directory:

```bash
make manager
make -C apps/pyinfra-manager install
```

To update everything later, run `make install` from the project directory. It pulls, synchronizes the Python environment, installs the Manager and restarts it if it is running and idle. It does not run a deployment.

The release executable is built at `apps/pyinfra-manager/target/release/pyinfra-manager`. Installation defaults to `~/.local` and does not require sudo. Keep the project directory and its Python environment available when running the application. Manager supports independent pyinfra projects and remembers explicitly selected inventory and deployment Python files per project.

## Documentation

See [docs/](docs/) for the full guides. Start with [configuration examples](docs/configuration-examples.md) and the [command reference](docs/command-reference.md).

To generate a searchable HTML documentation site with [MkDocs Material](https://squidfunk.github.io/mkdocs-material/), run from the project directory:

```bash
uv sync --extra dev
make docs
```

Open `site/index.html` in your browser. Navigation and search work locally without a web server; the initial build may require internet access. Use `make docs-web` instead for HTTP hosting. Generated files under `site/` are ignored by Git.

## Development

```bash
uv sync --extra dev
make check
```

## Project policies

See [contributing](CONTRIBUTING.md), [support](SUPPORT.md), [the code of conduct](CODE_OF_CONDUCT.md), [accessibility](ACCESSIBILITY.md) and [security reporting](SECURITY.md).

## License

[MIT License](LICENSE). See [NOTICE.md](NOTICE.md) for notices.
