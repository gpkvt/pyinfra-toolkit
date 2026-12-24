# Docker service configuration wizards

Each dispatched Docker service has a dedicated interactive setup command in
`scripts/docker/`. The wizard asks for the service's public `docker` options
and the encrypted values its task actually consumes. This page documents the commands, generated values and safety behavior.

## Usage

Run the desired service script from the repository root:

```bash
./scripts/docker/nextcloud.py
./scripts/docker/nextcloud.py --write --show-secrets
./scripts/docker/homepage.py --host @local --write --show-secrets
./scripts/docker/nextcloud.py --config group_data/server01.py --host server01 --write
```

Every service has a matching script, for example `scripts/docker/firefly-iii.py`
and `scripts/docker/wg-easy.py`.

| Option | Behavior |
| --- | --- |
| default | Interactive preview; does not write files. |
| `--dry-run` | Explicitly select preview mode. |
| `--write` | After prompting, require typing the exact service name before writing. |
| `--show-secrets` | With `--write`, print newly generated or entered secret values after a successful encrypted write. Requires a terminal; redirected output is refused. Existing values kept unchanged are not printed. |
| `--host NAME` | Select the inventory hostname for the encrypted `hosts.NAME` secret scope and default host-data filename. |
| `--config PATH` | Override the host-data Python file. |
| `--vault PATH` | Override the encrypted vault path. |

A wizard retains existing values when the operator accepts the default. It
generates random credentials only where the service contract defines their
format and length. API tokens and other externally issued values must be
copied from their issuing application. Vaultwarden requires an Argon2id PHC
hash rather than the plaintext admin token; TimeTagger uses `htpasswd` from
`apache2-utils` to create a bcrypt hash.

## Storage and safety

- Public options are written only under `docker.<service>` in the selected
  host-data Python file. Every generated option has an inline explanation.
- Credential-like keys nested in public JSON options are rejected so API keys,
  passwords and tokens cannot accidentally be written to plaintext host data.
  Homepage widget credentials may use exact `{{HOMEPAGE_VAR_NAME}}` or
  `{{HOMEPAGE_FILE_NAME}}` references; store the referenced values in the
  encrypted Homepage environment mapping, never directly in the widget config.
- Modern vaults store secrets under
  `hosts.<inventory-host>.docker.<service>`. Existing shared, other-host and
  unrelated service entries are preserved.
- Legacy flat vaults stay flat: the wizard adds `docker.<service>` at the
  existing top level rather than silently migrating secret scopes.
- The wizard uses the same AES-256 symmetric GPG format and directory lock as
  `gpg-vault`. Decrypted JSON is held only in a private temporary directory.
- If the installer-created plaintext `secrets.json` exists without an
  encrypted vault, a confirmed write through a service wizard that manages secrets encrypts
  it and removes the plaintext file, even when existing values are retained. If both files exist, the wizard refuses to continue.
- The wizard refuses remote-only checkouts; edit and publish those through
  `scripts/config-backup.py run --publish -- ./scripts/docker/nextcloud.py --write`.
- Preview is the default. No host-data or vault changes occur until `--write`
  and explicit confirmation. Generated values are never printed by default. To explicitly reveal newly generated or entered values after they have been encrypted successfully, add `--show-secrets` to a `--write` command. The flag refuses preview mode and redirected output. Treat the terminal session as sensitive: scrollback, terminal recording and shell-session capture may retain the values. Values accepted unchanged are not repeated. TimeTagger's password is shown only in this explicit mode; its vault entry remains a bcrypt hash.

After writing, inspect the local diff and run a pyinfra dry-run before applying
any deployment. The wizard does not deploy containers, change DNS, create
external API tokens or migrate existing databases.
