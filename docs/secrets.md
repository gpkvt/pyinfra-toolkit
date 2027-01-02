# Secrets management

Store passwords, API tokens and private keys in an encrypted secrets file, and manage it through the gpg-vault workflow.

- **GPG:** Encrypted at rest
- **gpg-vault:** Create and edit safely
- **Runtime:** Decrypted only for deployment


The project stores sensitive values in a JSON document encrypted with GPG. Ordinary host configuration belongs in `group_data/`; credentials and private keys belong in the encrypted secrets document.

## Files

| File | Purpose | Commit? |
| --- | --- | --- |
| `secrets.json.gpg.example` | Plaintext JSON example/schema with placeholder values | Yes, after checking it contains no real secrets |
| `secrets.json` | Temporary plaintext working file | No |
| `secrets.json.gpg` | Encrypted secrets consumed by deployment | Normally no; keep outside version control |

Both real secret files are listed in `.gitignore`. [Proton Drive configuration storage](deployment.md#proton-drive-configuration-storage) optionally backs up only the encrypted vault and ordinary inventory files, independently of Borgmatic or Restic. Remote-only mode keeps the encrypted vault outside the persistent checkout and uses a private temporary runtime copy for deployment or explicit editing. The [shell installer](deployment.md#install-the-toolkit) initializes a private `secrets.json` from the tracked example only when neither real secrets file exists. It never encrypts placeholder values automatically or overwrites existing secrets. Review the template privately, remove unused entries, replace placeholders and run `bash files/scripts/gpg-vault encrypt` from the repository root to create the encrypted vault and remove the plaintext file. The helper requires GPG and flock; it can be used directly from the checkout before the first deployment.

The repository includes `files/scripts/gpg-vault`, an interactive helper deployed by `tasks/scripts.py`. It manages the plaintext/encrypted file pair locally; it does not change the JSON schema or the way pyinfra loads secrets. The repository also includes a [Visual Studio Code extension](https://github.com/gpkvt/pyinfra-toolkit/blob/main/vscode/gpg-vault/README.md) for performing the same GPG operations from the editor.

Pyinfra Manager also offers an [integrated vault editor](pyinfra-manager.md#secrets) with optional session-only passphrase caching and independent external editing. The integrated editor never creates a plaintext vault file.

## Populate Docker service secrets

Use the matching interactive wizard in `scripts/docker/` to create the
service's supported host-data values and encrypted credentials. The wizard
keeps existing entries by default, generates values only where the service
defines a valid generator, and requests externally issued API tokens or
precomputed hashes as hidden input. It never prints generated credentials.

The wizard edits the host-specific `hosts.<hostname>.docker.<service>` scope,
uses the same AES-256 GPG format and directory lock as `gpg-vault`, and
requires both `--write` and an exact service-name confirmation. Its default
mode is preview-only. See the [Docker wizard guide](docker-config-wizards.md).

## How loading works

`common.initialize()` checks for `secrets.json.gpg` using a local file check. If found, it executes `gpg --decrypt secrets.json.gpg`, parses standard output as JSON, selects the current inventory host's secrets, and keeps the resolved dictionary on that host's pyinfra object. Tasks read it with `common.host_secrets(host)`, so hosts deployed in the same run never see each other's secrets. If the file is absent, the dictionary is empty and deployment continues.

Decryption failures and invalid JSON are not silently ignored: GPG errors and JSON parsing errors stop initialization. The GPG process may prompt for the passphrase depending on the local GPG agent configuration. The native Nagios configuration check uses this same deployment authentication; for unattended monitoring, configure the existing credentials and agent for noninteractive use.

### Decryption problems

If decryption fails, the deployment stops before any change and shows GPG's message. Unlock the vault in the same terminal with `gpg --decrypt secrets.json.gpg > /dev/null`, then deploy again.

| GPG message | Cause and remedy |
| --- | --- |
| `No pinentry` | The passphrase prompt is not installed or `pinentry-program` in `~/.gnupg/gpg-agent.conf` is wrong. Install `pinentry-curses` or correct the path. |
| `Inappropriate ioctl for device` | GPG does not know the terminal. Run `export GPG_TTY=$(tty)`. |
| `cancelled by user` | The prompt was closed or could not be shown. |
| `Bad session key` without one of the above | The passphrase is wrong. |

GPG Agent keeps a passphrase only for a limited time, by default at most two hours, and forgets it when it restarts or reloads. It keeps the passphrase for one encrypted file, so every re-encryption requires it again, even if the passphrase is the same. To keep it longer, set `default-cache-ttl` and `max-cache-ttl` under [`portable_preferences.gpg_agent`](system.md).

### Docker service credentials

Docker service credentials are uploaded separately from Compose templates. The shared `deploy_docker_service()` helper writes `private_env` values to the service project's `.env` file with mode `0600`. Values are written as single-quoted entries, so characters such as `#` are interpreted literally. Newlines, carriage returns, NUL bytes, single quotes and backslashes are rejected to keep the generated environment file unambiguous.

The environment file is not included in Compose template diffs, and a change to it triggers a service restart. AppFlowy generates its own `.env` file using the same restrictive file permissions.

## Supported top-level keys

The example file documents the current data shape:

| Key | Consumer | Values |
| --- | --- | --- |
| `shared.git_credentials` | `tasks/git.py` | Git credentials inherited by every host unless overridden. |
| `hosts.<hostname>.network_secrets.<uuid>.psk` | `tasks/system.py` | Passphrase for explicit new WPA-PSK/SAE NetworkManager profile creation. Transferred via private stdin; existing credentials are not rotated. |
| `hosts.<hostname>.wireguard` | `tasks/wireguard.py` | Interface-indexed private keys and peer values, including optional preshared keys. |
| `hosts.<hostname>.backup_secrets.borgmatic_passphrase` | `tasks/workstation/backup.py` | Required existing (or new repository) encryption passphrase; private stdin, root-only config, no rotation. |
| `hosts.<hostname>.backup_secrets.restic_password` | `tasks/workstation/backup.py` | Restic repository password (required unless an existing usable file is present), privately provisioned to `~/.config/pyinfra-restic/password` (0600); existing different passwords are refused. |
| `hosts.<hostname>.backup_secrets.protondrive` | `tasks/workstation/backup.py` | Opt-in rclone Proton Drive seed: `username`, `password`, `2fa`, `mailbox_password`, `client_uid`, `client_access_token`, `client_refresh_token`, `client_salted_key_pass`. Copy values from a working configuration; passwords must already be rclone-obscured. All fields are strings, with empty optional fields allowed. Existing remote state is preserved. |
| `hosts.<hostname>.notification_secrets.<channel>` | `tasks/system.py` | HTTPS `url` and optional bearer `token` for an explicitly configured failure notification channel. Kept in a root-owned 0600 file; never printed in deployment diffs. |
| `hosts.<hostname>.dehydrated` | `tasks/caddy.py` | Hetzner DNS API token used by Caddy's Dehydrated DNS-01 certificate workflow. |
| `hosts.<hostname>.docker.huginn` | `tasks/docker/huginn.py` | Required PostgreSQL password, persistent application token, seed administrator password and signup invitation code. |
| `hosts.<hostname>.docker.miniflux` | `tasks/docker/miniflux.py` | Miniflux admin and PostgreSQL credentials. |
| `hosts.<hostname>.docker.nextcloud` | `tasks/docker/nextcloud.py` | PostgreSQL password, initial Nextcloud administrator username/password, and shared ONLYOFFICE JWT secret. |
| `hosts.<hostname>.docker.paperless` | `tasks/docker/paperless.py` | PostgreSQL password and Paperless secret key. |
| `hosts.<hostname>.docker.firefly-iii` | `tasks/docker/firefly-iii.py` | MariaDB credentials, Laravel application key and 32-character cron token. |
| `hosts.<hostname>.docker.snipe-it` | `tasks/docker/snipe-it.py` | MariaDB credentials and Laravel application key. |
| `hosts.<hostname>.docker.linkwarden` | Linkwarden deployment and Homepage bookmark sync | PostgreSQL password, NextAuth secret and Meilisearch master key. |
| `hosts.<hostname>.docker.mdmesh` | `tasks/docker/mdmesh.py` | `database_password`, `hash_secret` and `admin_password`. Each must be at least 32 characters and contain no quotes, backslashes or line breaks. |
| `hosts.<hostname>.docker.appflowy` | `tasks/docker/appflowy.py` | PostgreSQL password, initial GoTrue administrator password, JWT secret, and MinIO access/secret keys. |
| `hosts.<hostname>.docker.homepage.environment` | `tasks/docker/homepage.py`, `scripts/sync-linkwarden.py` | Homepage widget API keys and environment values, including the Linkwarden bearer API key reused by the bookmark synchronizer. Encrypted values override host-data defaults. |
| `hosts.<hostname>.docker.timetagger` | `tasks/docker/timetagger.py` | Required TimeTagger `credentials` value in `username:bcrypt-hash` format; written to `~/.docker/timetagger/.env` with mode `0600` and excluded from Compose diffs. |
| `hosts.<hostname>.docker.vaultwarden` | `tasks/docker/vaultwarden.py` | Optional Argon2 PHC hash for the Vaultwarden admin token (`admin_token`). |
| `hosts.<hostname>.ssh` | `tasks/ssh_keys.py` | Default and per-key passphrases. |



### Backup credential migration

For Borgmatic, enter the **current repository passphrase** in `backup_secrets.borgmatic_passphrase` using the encrypted vault editor. Never choose a different value for an existing repository simply to migrate configuration. The task rejects a mismatch or unrecognized legacy configuration before preparing operations. Align the public settings with the existing file before migrating, and verify repository access privately. Ambiguous legacy YAML scalars and customized files are refused; review those manually. The task owns only the recognized generated configuration format. Do not edit the file concurrently with deployment. Previously published fallback credentials must be treated as compromised; perform a separate, reviewed Borg passphrase change using Borg's own tooling, verify recovery, and then update the vault and existing local configuration together. Deployment does not initialize, unlock, contact or rotate any repository.

Rename the encrypted vault's `backup` dictionary to `backup_secrets` in its existing scope (flat, shared or selected host). Preserve all values. The inventory key `backup` is unchanged. Deployment rejects the old vault key during initialization before preparing operations.

### Shared and host-specific values

The document has two top-level sections:

- `shared`: values inherited by every inventory host.
- `hosts`: values scoped to an exact pyinfra inventory hostname, such as `@local` or `dns`.

At initialization, `common.py` recursively merges the selected host's values over `shared`. Host-specific scalar values and lists replace shared values; nested objects are merged recursively. A host without an entry under `hosts` receives only the shared values. Secrets for other hosts are never included in the resolved dictionary.

Existing flat-format files remain supported for migration. Once migrated, keep all secrets under `shared` or `hosts.<hostname>`; do not mix legacy top-level secret categories with the new sections.

The inventory hostname must match the key under `hosts` exactly. This is the value exposed as `host.name` by pyinfra. If the host data sets `hostname` and `hosts` contains that name, that entry takes precedence. Without a configured `hostname`, the hostname of the machine running pyinfra is considered only for `@local`, never for remote hosts.

A secret entry alone does not necessarily activate a task. For example, WireGuard also needs `wireguard_config` in host data. See [Deployment workflow](deployment.md).

## Example structure

Use `secrets.json.gpg.example` as the authoritative example. A simplified structure is shown below; replace every placeholder and remove categories you do not use.

```json
{
  "shared": {
    "git_credentials": ["https://user:REPLACE_ME@git.example.net"]
  },
  "hosts": {
    "@local": {
      "dehydrated": {"hetzner_api_token": "REPLACE_ME"},
      "wireguard": {
        "wg0": {
          "privatekey": "REPLACE_ME",
          "peers": [{
            "PublicKey": "REPLACE_ME",
            "PresharedKey": "REPLACE_ME",
            "AllowedIPs": "0.0.0.0/0,::/0",
            "Endpoint": "vpn.example.net:51820",
            "PersistentKeepalive": 25
          }]
        }
      },
      "docker": {
        "vaultwarden": {"admin_token": "$argon2id$REPLACE_WITH_GENERATED_HASH"},
        "miniflux": {
          "admin_username": "admin@example.net",
          "admin_password": "REPLACE_ME",
          "postgres_password": "REPLACE_ME"
        }
      },
      "ssh": {
        "default_passphrase": "REPLACE_ME",
        "id_ed25519": {"passphrase": "REPLACE_ME"}
      }
    },
    "dns": {
      "dehydrated": {"hetzner_api_token": "REPLACE_WITH_DNS_TOKEN"}
    }
  }
}
```

Do not use the placeholder values in a real deployment. Avoid storing secrets in shell history or temporary files on shared systems.

## Manage secrets with `gpg-vault`

`gpg-vault` is installed as a user utility by `tasks/scripts.py`. Once `files/scripts/` has been synchronized and the `/usr/local/bin/` link created, run it from the repository root (or pass an explicit path with `--file`). It requires GPG and uses the executable named by `$EDITOR`, defaulting to `nano`.

```bash
gpg-vault create   # Create a new encrypted file in the editor
gpg-vault edit     # Decrypt, edit and re-encrypt
gpg-vault view     # Print decrypted contents to standard output
gpg-vault encrypt  # Encrypt secrets.json and remove plaintext on success
gpg-vault decrypt  # Decrypt to secrets.json
gpg-vault rekey    # Change the GPG passphrase
gpg-vault status  # Show file presence
```

The default pair is `secrets.json` and `secrets.json.gpg`. Select another plaintext filename by placing `--file FILE` before the command:

```bash
gpg-vault --file /path/to/credentials.json create
gpg-vault --file /path/to/credentials.json edit
gpg-vault --file /path/to/credentials.json status
```

`create` and `edit` stage plaintext in a private temporary directory and replace the encrypted file only after encryption succeeds. `encrypt` removes the source plaintext after successful encryption. `decrypt` refuses to overwrite an existing plaintext file and sets its mode to `0600`. `view` writes decrypted data to the terminal; do not capture its output in logs. `status` reports file presence only, not passphrase or JSON validity.

The `view` and `decrypt` commands intentionally expose plaintext. Keep the terminal, filesystem and any resulting plaintext file secure. Temporary-directory cleanup is best-effort and does not replace sound host security or backups.

## Use the VS Code extension

The `vscode/gpg-vault/` directory contains a standalone VS Code extension. It provides Command Palette commands to encrypt or decrypt the active local file, toggle a file between encrypted and decrypted states, and encrypt or decrypt selected text. The toggle command is also bound to `Ctrl+Alt+E` on Windows/Linux and `Cmd+Alt+E` on macOS. Explorer context actions use the clicked local file: encrypt plaintext, decrypt a .gpg file, or view decrypted UTF-8 text (up to 16 MiB) in a read-only virtual editor without writing plaintext to disk. Palette commands retain active-editor behavior. Close sensitive views when finished.

The extension invokes the local GPG executable and delegates passphrase entry to GPG Agent/pinentry; it does not store passphrases in VS Code. Both the VS Code extension and the command-line `gpg-vault` helper use symmetric AES-256 and produce ASCII-armored ciphertext (`-----BEGIN PGP MESSAGE-----`). Both use standard GPG decryption and remain compatible with existing binary GPG ciphertext.

File encryption saves the active document first, writes or replaces the sibling `.gpg` file without an overwrite prompt, and then removes the plaintext source. It attempts to overwrite the regular plaintext file with random data and flush it before unlinking, but this is best-effort sanitization rather than a guarantee of physical erasure. File decryption writes the original filename and replaces an existing plaintext destination without prompting. Decrypted files are created with owner-only permissions where supported. The `gpg-vault.openDecryptedFile` setting (default `true`) controls whether the decrypted file is opened in the editor; `gpg-vault.gpgPath` selects the GPG executable.

Selection commands replace the selected text in the editor with its encrypted or decrypted form. The extension stages operation data in a private temporary directory and removes that directory after the operation. See the [extension README](https://github.com/gpkvt/pyinfra-toolkit/blob/main/vscode/gpg-vault/README.md) for installation and command details.

## Manual GPG fallback

The helper wraps symmetric AES-256 GPG encryption. If it is unavailable, the basic operations are:

```bash
gpg --symmetric --cipher-algo AES256 --output secrets.json.gpg secrets.json
gpg --decrypt secrets.json.gpg | python -m json.tool >/dev/null
```

For manual workflows, verify encrypted output before deleting plaintext. `shred` cannot guarantee secure erasure on every filesystem, SSD, snapshotting storage or backup system. Prefer encrypted storage and minimize plaintext lifetime. Ensure `secrets.json.gpg` has restrictive permissions (`chmod 600 secrets.json.gpg`). Keep a secure backup of the previous encrypted file until the new one has been verified and deployed.

## Security checklist

- Never commit `secrets.json` or `secrets.json.gpg`.
- Keep the example file free of real credentials.
- Use a strong, unique GPG passphrase and protect access to it.
- Restrict filesystem permissions on both encrypted and plaintext files.
- Do not print secret values in task logs or error messages.
- Rotate credentials immediately if they are exposed.
- Review backups, editor swap files, temporary directories and shell history for accidental plaintext copies.
- Do not assume that encryption makes a credential-bearing URL safe to share once decrypted.

## Sensitive values detected during synchronization

Sync utilities never update vault files. Detected credential values are withheld from plaintext imports or block the proposed write. In an interactive terminal, confirm the default-no prompt to reveal them, or explicitly pass `--show-secrets`. This affects display only, not write permissions. Revealed data may remain in scrollback or logs; use a private terminal. Use `gpg-vault edit` (or `gpg-vault create`) to manually store the information in encrypted storage. The displayed JSON is archive data, not a supported deployment schema: sync-related tasks do not automatically consume these values from the vault. If needed, store them in a separate encrypted archive using `gpg-vault --file sync-withheld.json create` outside the repository. Never place unsupported keys in active deployment secrets expecting them to work. Detection is heuristic and cannot guarantee discovery of every credential.
