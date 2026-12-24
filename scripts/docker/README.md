# Docker service configuration wizards

Run a dedicated wizard from the repository root for each Docker application:

```bash
./scripts/docker/nextcloud.py
./scripts/docker/nextcloud.py --write
./scripts/docker/homepage.py --host @local --write
./scripts/docker/nextcloud.py --config group_data/server01.py --host server01 --write
```

All 21 dispatched services have an entrypoint named after the service in
`scripts/docker/`. The default mode is an interactive preview; no file is
changed unless `--write` is supplied and the operator confirms by typing the
service name. `--dry-run` explicitly selects preview mode.

The wizard prompts for public host-data options and asks for the encrypted
credentials consumed by that service. It generates random values when the
service contract defines a safe generator. Values that must come from an
external application (API tokens, Vaultwarden's Argon2id hash) are requested
as hidden input. TimeTagger credentials are hashed with `htpasswd` when
`apache2-utils` is installed.

By default, host configuration is updated in `group_data/<host>.py`
(`group_data/@local.py` for `@local`). Encrypted credentials are stored in
`hosts.<host>.docker.<service>` inside `secrets.json.gpg`. Existing values
are retained unless explicitly replaced. Tracked placeholder values beginning with
`REPLACE_` are treated as missing and regenerated or requested again. Existing unrelated Docker services,
host-data statements and vault entries are preserved.

The wizard uses the same symmetric AES-256 GPG format as `gpg-vault` and
takes an exclusive lock on the vault directory, matching the vault editor's
writer lock. Decrypted data exists only in a private temporary directory.
When a seeded plaintext `secrets.json` exists without an encrypted vault, any
confirmed write through a service wizard that manages secrets encrypts the
vault and removes the plaintext file, even when existing credential values are kept.
The wizard refuses simultaneous plaintext/encrypted files, unsafe file types
or permissions, duplicate JSON keys, ambiguous Python configuration, and
remote-only inventory checkouts.

**Security:** generated credentials are never printed, placed in command-line
arguments, or written to tracked files. API credentials are not generated
locally; obtain them from their issuing application. Keep the vault backup
independent from service data backups.

After applying, review the local diff and run:

```bash
pyinfra inventory.py deploy.py --dry --diff --limit @local
```

Do not deploy merely because the wizard completed. Review hostnames, reverse
proxy settings, network exposure and persistent database versions first.
