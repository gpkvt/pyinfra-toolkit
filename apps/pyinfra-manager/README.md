# Pyinfra Manager

A native COSMIC desktop frontend for trusted pyinfra projects. The Python backend is embedded in the application; no particular deployment repository is required.

## Installation

Install GNU Make, Rust/Cargo with Clippy and rustfmt, Python 3, pyinfra (or uv for projects that use it), and the native development libraries required by [libcosmic](https://github.com/pop-os/libcosmic). GnuPG and COSMIC Terminal are optional for vault editing. Local AI requires a recent llama.cpp server (`llama-server` or `llama server`) with Unix socket support.

From this application's source directory:

```sh
make build
make install
```

The default prefix is ~/.local; ensure ~/.local/bin is on PATH. Use PREFIX and DESTDIR to override installation paths. Cargo builds use the committed lockfile; make upgrade explicitly updates dependencies. make help lists targets.

## Usage

Open a project directory in Overview. Choose inventory and deployment Python entrypoints explicitly or use conventional filenames. The Manager discovers literal inventory groups and group_data/host_data files without executing Python. Dynamic inventories may require the pyinfra CLI. Deploy previews the selected hosts with --dry; applying changes requires explicit confirmation. Only run trusted projects, including previews.

Settings supports typed literal edits, nested groups, private backups, and external editing. Diagnostics displays static dependency analysis, validation and optional local AI advice. The AI wizard discovers existing GGUF candidates in the XDG data model directory, offers a verified small model download, and accepts a manually entered local path. Discovery does not enable AI; inference testing is required. The smoke test checks the requested answer without imposing the normal description length limit. Inference is local and advisory, using structured JSON through a private socket rather than terminal output. The desktop reuses the loaded model and unloads it after inactivity. Generate missing AI descriptions fills all eligible missing descriptions in the selected catalog and can be cancelled and resumed.

Secrets supports an optional symmetric GPG JSON vault named secrets.json.gpg in the selected project. The integrated editor and bundled external editor do not require project scripts. External editing uses a private absolute user runtime directory and a blocking terminal editor; temporary plaintext is removed when the editor returns. Vault creation and updates use the same writer lock. Unchanged external edits preserve the existing ciphertext. The Manager does not assume that a deployment reads this vault.

The backend can also be run directly from any project directory using the absolute path to this application's backend/manager.py. Run it with --help for commands. Configuration identifiers are relative file paths, and included modules are informational rather than independently executed.

## Development

Run make check for Rust formatting, Clippy and tests. The app can be built and installed independently of its enclosing repository.

The Deploy page separates configuration, apply review and results. Settings keeps its action controls above the scrolling content and collapses large lists by default. Operation feedback is visible independently of page scroll position.

AI-generated settings descriptions have collapsed Description details with consulted sources, validation status and individual regeneration. Enable advanced task-reference details to inspect missing descriptions. Diagnostics includes a cache-only description-quality report with missing reasons, detected documentation conflicts and recorded failed attempts.

Diagnostics includes an explicit **Check local configuration drift** action for toolkit-style local/workstation inventory files. It compares supported literal declarations against the current machine using embedded read-only checks and reports status labels only, not configuration values. It does not execute project code, run a deployment, read the vault or inspect remote targets. Computed and ambiguous declarations are unknown.
