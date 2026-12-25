"""Regression tests for the per-service Docker configuration wizards."""

import ast
import builtins
import importlib.util
import json
import os
import re
import stat
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "docker" / "_common.py"
SPEC = importlib.util.spec_from_file_location("docker_config_wizard", SCRIPT)
wizard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wizard)


class InteractiveInput:
    """Minimal interactive stdin marker for the CLI without a real terminal."""

    def isatty(self):
        return True


def test_every_dispatched_service_has_a_dedicated_entrypoint():
    """The scripts cover exactly the current Docker task module set."""
    task_names = {
        path.stem for path in (ROOT / "tasks" / "docker").glob("*.py")
        if path.name != "__init__.py"
    }
    script_names = {
        path.stem for path in (ROOT / "scripts" / "docker").glob("*.py")
        if path.name not in {"__init__.py", "_common.py", "_service_config.py"}
    }
    assert script_names == task_names == set(wizard.CONFIG)
    for service in script_names:
        assert os.access(ROOT / "scripts" / "docker" / f"{service}.py", os.X_OK)


def test_homepage_wizard_defaults_match_homepage_yaml_types():
    """Homepage group and widget files use sequences, while settings stay mappings."""
    defaults = wizard.CONFIG["homepage"]
    assert defaults["settings"]["default"] == {}
    assert defaults["services"]["default"] == []
    assert defaults["bookmarks"]["default"] == []
    assert defaults["widgets"]["default"] == []
    assert defaults["docker"]["default"] == {}
    assert defaults["kubernetes"]["default"] == {}
    assert defaults["proxmox"]["default"] == {}


def test_update_existing_service_preserves_other_configuration_and_comments():
    source = (
        "username = 'operator'\n"
        "docker = {\n"
        "    'forgejo': {'port': 1},  # keep forgejo comment\n"
        "    'miniflux': {'port': 8080},\n"
        "}\n"
        "timezone = 'Etc/UTC'\n"
    )
    updated = wizard.update_config_source(
        source, "forgejo", {"image": "codeberg.org/forgejo/forgejo:17", "port": 8027}
    )
    tree = ast.parse(updated)
    docker = ast.literal_eval(next(
        node.value for node in tree.body
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "docker" for target in node.targets
        )
    ))
    assert docker["forgejo"] == {
        "image": "codeberg.org/forgejo/forgejo:17",
        "port": 8027,
    }
    assert docker["miniflux"] == {"port": 8080}
    assert "# keep forgejo comment" in updated
    assert "timezone = 'Etc/UTC'" in updated
    assert "'image': 'codeberg.org/forgejo/forgejo:17',  # Container image and release tag." in updated
    assert "'port': 8027,  # HTTP host port; container listens on 3000." in updated


def test_insert_service_into_existing_empty_docker_mapping():
    updated = wizard.update_config_source("username = 'operator'\ndocker = {}\n", "adguard_home",
                                          {"image": "adguard/adguardhome:v0.107.80", "web_port": 3000})
    tree = ast.parse(updated)
    docker = ast.literal_eval(tree.body[1].value)
    assert docker["adguard_home"]["web_port"] == 3000
    assert "# Loopback-only AdGuard web interface port." in updated


def test_append_docker_mapping_when_not_yet_configured():
    updated = wizard.update_config_source("username = 'operator'\n", "portainer", {"port": 9000})
    assert ast.parse(updated)
    assert "docker = {" in updated
    assert "'port': 9000,  # HTTP interface host port." in updated


@pytest.mark.parametrize("source", [
    "docker = make_docker()\n",
    "docker = {'forgejo': {'port': 1}, 'forgejo': {'port': 2}}\n",
    "docker = {}\ndocker = {}\n",
])
def test_ambiguous_docker_configuration_is_refused(source):
    with pytest.raises(wizard.ConfigError):
        wizard.update_config_source(source, "forgejo", {"port": 8027})


def test_secret_scope_uses_host_scope_and_preserves_shared_and_other_hosts():
    document = {
        "shared": {"git_credentials": ["https://example.invalid"]},
        "hosts": {
            "@local": {"docker": {"forgejo": {"existing": "keep"}}},
            "server01": {"docker": {"nextcloud": {"existing": "untouched"}}},
        },
    }
    scope = wizard.secret_scope(document, "@local")
    scope["homepage"] = {"environment": {"TOKEN": "synthetic-token"}}
    assert document["shared"]["git_credentials"] == ["https://example.invalid"]
    assert document["hosts"]["server01"]["docker"]["nextcloud"]["existing"] == "untouched"
    assert document["hosts"]["@local"]["docker"]["forgejo"]["existing"] == "keep"
    assert document["hosts"]["@local"]["docker"]["homepage"]["environment"]["TOKEN"] == "synthetic-token"


def test_new_vault_uses_host_scoped_secret_structure():
    document = {}
    scope = wizard.secret_scope(document, "@local")
    scope["mdmesh"] = {"database_password": "synthetic"}
    assert document == {
        "hosts": {"@local": {"docker": {"mdmesh": {"database_password": "synthetic"}}}}
    }


def test_legacy_flat_vault_is_preserved_without_mixing_formats():
    document = {"ssh": {"default_passphrase": "keep"}}
    scope = wizard.secret_scope(document, "@local")
    scope["forgejo"] = {"custom": "keep"}
    assert document["ssh"]["default_passphrase"] == "keep"
    assert document["docker"]["forgejo"]["custom"] == "keep"
    with pytest.raises(wizard.ConfigError):
        wizard.secret_scope({"shared": {}, "ssh": {}}, "@local")


def test_duplicate_json_keys_are_rejected():
    with pytest.raises(wizard.ConfigError, match="duplicate"):
        wizard.parse_secrets(b'{"hosts": {}, "hosts": {}}')


def test_generated_secret_formats_match_service_constraints():
    appflowy = {
        "postgres_password": wizard.generate_value(wizard.SECRETS["appflowy"][0]),
        "admin_password": wizard.generate_value(wizard.SECRETS["appflowy"][1]),
        "jwt_secret": wizard.generate_value(wizard.SECRETS["appflowy"][2]),
        "minio_access_key": wizard.generate_value(wizard.SECRETS["appflowy"][3]),
        "minio_secret_key": wizard.generate_value(wizard.SECRETS["appflowy"][4]),
    }
    for key, value in appflowy.items():
        wizard.validate_secret("appflowy", [key], value)
    assert len(appflowy["minio_access_key"]) == 20
    assert len(wizard.generate_value(wizard.SECRETS["firefly-iii"][3])) == 32
    assert wizard.generate_value(wizard.SECRETS["firefly-iii"][2]).startswith("base64:")
    for spec in wizard.SECRETS["mdmesh"]:
        wizard.validate_secret("mdmesh", spec["path"], wizard.generate_value(spec))



def test_example_placeholders_are_regenerated_instead_of_kept():
    """Tracked example strings must never be accepted as usable credentials."""
    placeholders = {
        "appflowy": {
            "postgres_password": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_CHARACTERS",
            "admin_password": "REPLACE_WITH_AT_LEAST_16_URL_SAFE_CHARACTERS",
            "jwt_secret": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_CHARACTERS",
            "minio_access_key": "REPLACE_WITH_EXACTLY_20_URL_SAFE_CHARACTERS",
            "minio_secret_key": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_CHARACTERS",
        }
    }
    updated, changed = wizard.prompt_secrets("appflowy", placeholders)
    assert changed == 5
    assert all(not wizard.is_placeholder(value) for value in updated.values())
    for key, value in updated.items():
        wizard.validate_secret("appflowy", [key], value)


def test_optional_external_placeholders_are_removed_when_skipped(monkeypatch):
    """Optional example API-key placeholders are removed, not preserved as live values."""
    monkeypatch.setattr(wizard.getpass, "getpass", lambda _prompt: "")
    existing = {
        "homepage": {
            "environment": {
                "HOMEPAGE_VAR_MINIFLUX_API_KEY": "REPLACE_WITH_MINIFLUX_API_KEY",
            }
        }
    }
    updated, changed = wizard.prompt_secrets("homepage", existing)
    assert changed == 1
    assert updated == {"environment": {}}



def test_credential_like_nested_config_keys_are_refused():
    """Homepage API keys and similar values must not be written to plaintext host data."""
    with pytest.raises(wizard.ConfigError, match="encrypted secrets"):
        wizard.validate_config_option("environment", {}, {"HOMEPAGE_VAR_API_KEY": "synthetic-token"})
    with pytest.raises(wizard.ConfigError, match="encrypted secrets"):
        wizard.validate_config_option("widgets", {}, {"weather": {"apiKey": "synthetic-token"}})


def test_homepage_widget_key_must_reference_an_encrypted_environment_value():
    """Homepage widget keys may be references, never literal credentials."""
    config = [{
        "Forgejo": {
            "widget": {
                "type": "gitea",
                "url": "https://git.example.com",
                "key": "{{HOMEPAGE_VAR_FORGEJO_API_KEY}}",
            }
        }
    }]
    wizard.validate_config_option("services", [], config)

    with pytest.raises(wizard.ConfigError, match="encrypted secrets"):
        wizard.validate_config_option(
            "services", [], [{"Forgejo": {"widget": {"key": "plaintext-api-token"}}}]
        )


def test_external_secret_validation_rejects_env_unsafe_characters():
    with pytest.raises(wizard.ConfigError):
        wizard.validate_secret("homepage", ["environment", "HOMEPAGE_VAR_API_KEY"], "bad'key")
    with pytest.raises(wizard.ConfigError):
        wizard.validate_secret("mdmesh", ["database_password"], "short")


def test_optional_homepage_tokens_can_be_skipped(monkeypatch):
    monkeypatch.setattr(builtins, "input", lambda _prompt: "")
    monkeypatch.setattr(wizard.getpass, "getpass", lambda _prompt: "")
    updated, changed = wizard.prompt_secrets("homepage", {})
    assert updated == {}
    assert changed == 0


def test_atomic_write_rejects_symlink_and_preserves_permissions(tmp_path):
    target = tmp_path / "config.py"
    target.write_text("before\n", encoding="utf-8")
    target.chmod(0o640)
    wizard.atomic_write(target, b"after\n", stat.S_IMODE(target.stat().st_mode))
    assert target.read_text(encoding="utf-8") == "after\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    linked = tmp_path / "linked.py"
    linked.symlink_to(target)
    with pytest.raises(wizard.ConfigError):
        wizard.atomic_write(linked, b"unsafe\n", 0o600)
    assert target.read_text(encoding="utf-8") == "after\n"


def test_save_vault_encrypts_and_removes_seeded_plaintext(tmp_path, monkeypatch):
    vault = tmp_path / "secrets.json.gpg"
    plaintext = tmp_path / "secrets.json"
    plaintext.write_text("{}", encoding="utf-8")
    plaintext.chmod(0o600)
    temporary = tmp_path / "private"
    temporary.mkdir(mode=0o700)

    def fake_encrypt(_source, destination):
        destination.write_bytes(b"synthetic ciphertext")
        destination.chmod(0o600)

    monkeypatch.setattr(wizard, "encrypt_vault", fake_encrypt)
    wizard.save_vault({"hosts": {"@local": {"docker": {"mdmesh": {"database_password": "synthetic-secret"}}}}},
                      vault, "plaintext", plaintext, temporary)
    assert vault.read_bytes() == b"synthetic ciphertext"
    assert stat.S_IMODE(vault.stat().st_mode) == 0o600
    assert not plaintext.exists()
    assert b"synthetic-secret" not in vault.read_bytes()


def test_preview_does_not_change_host_configuration(tmp_path, monkeypatch, capsys):
    config = tmp_path / "@local.py"
    original = "username = 'operator'\ndocker = {}\n"
    config.write_text(original, encoding="utf-8")
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    answers = iter(["", ""])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))
    result = wizard.main("adguard_home", ["--config", str(config), "--host", "@local"])
    assert result == 0
    assert config.read_text(encoding="utf-8") == original
    assert "Preview only" in capsys.readouterr().out


def test_write_requires_exact_service_confirmation_and_preserves_mode(tmp_path, monkeypatch):
    config = tmp_path / "@local.py"
    config.write_text("username = 'operator'\ndocker = {}\n", encoding="utf-8")
    config.chmod(0o600)
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    answers = iter(["", "", "adguard_home"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))
    result = wizard.main("adguard_home", ["--config", str(config), "--write"])
    assert result == 0
    docker = ast.literal_eval(ast.parse(config.read_text(encoding="utf-8")).body[1].value)
    assert docker["adguard_home"]["web_port"] == 3000
    assert stat.S_IMODE(config.stat().st_mode) == 0o600



def test_config_option_validation_rejects_wrong_types_and_invalid_ports():
    with pytest.raises(wizard.ConfigError):
        wizard.validate_config_option("web_port", 3000, "3000")
    with pytest.raises(wizard.ConfigError):
        wizard.validate_config_option("port", 8080, 0)
    with pytest.raises(wizard.ConfigError):
        wizard.validate_config_option("fints_bank_sync", "off", "pending")


def test_existing_valid_secrets_are_a_noop(monkeypatch):
    """Accepting every current credential must not rewrite the vault."""
    existing = {
        "mdmesh": {
            "database_password": "a" * 64,
            "hash_secret": "b" * 64,
            "admin_password": "c" * 64,
        }
    }
    monkeypatch.setattr(builtins, "input", lambda _prompt: "")
    updated, changed = wizard.prompt_secrets("mdmesh", existing)
    assert updated == existing["mdmesh"]
    assert changed == 0


def test_unchanged_config_write_does_not_rewrite_file(tmp_path, monkeypatch, capsys):
    config = tmp_path / "@local.py"
    original = (
        "docker = {\n"
        "    'adguard_home': {\n"
        "        'image': 'adguard/adguardhome:v0.107.80',\n"
        "        'web_port': 3000,\n"
        "    },\n"
        "}\n"
    )
    config.write_text(original, encoding="utf-8")
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    answers = iter(["", ""])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))
    result = wizard.main("adguard_home", ["--config", str(config), "--write"])
    assert result == 0
    assert config.read_text(encoding="utf-8") == original
    assert "No changes required" in capsys.readouterr().out



def test_secret_write_never_persists_plaintext_or_prints_generated_values(tmp_path, monkeypatch, capsys):
    config = tmp_path / "@local.py"
    config.write_text("username = 'operator'\ndocker = {}\n", encoding="utf-8")
    vault = tmp_path / "secrets.json.gpg"
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    monkeypatch.setattr(wizard.shutil, "which", lambda name: "/usr/bin/gpg" if name == "gpg" else None)
    answers = iter([""] * 7 + ["mdmesh"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))

    def fake_encrypt(_source, destination):
        destination.write_bytes(b"opaque synthetic ciphertext")
        destination.chmod(0o600)

    monkeypatch.setattr(wizard, "encrypt_vault", fake_encrypt)
    result = wizard.main("mdmesh", ["--config", str(config), "--vault", str(vault), "--write"])
    output = capsys.readouterr().out
    assert result == 0
    assert vault.read_bytes() == b"opaque synthetic ciphertext"
    assert not (tmp_path / "secrets.json").exists()
    assert "database_password" not in output
    assert "synthetic" not in output
    assert "docker = {" in config.read_text(encoding="utf-8")


def test_remote_only_checkout_is_refused_for_every_service(tmp_path, monkeypatch):
    """No service wizard may bypass the remote inventory publish transaction."""
    (tmp_path / ".pyinfra-remote-inventory").write_text("remote\n", encoding="utf-8")
    config = tmp_path / "@local.py"
    config.write_text("docker = {}\n", encoding="utf-8")
    monkeypatch.setattr(wizard, "ROOT", tmp_path)
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    with pytest.raises(SystemExit) as error:
        wizard.main("adguard_home", ["--config", str(config)])
    assert error.value.code == 2
    assert config.read_text(encoding="utf-8") == "docker = {}\n"


def test_vault_encryption_failure_leaves_host_config_unchanged(tmp_path, monkeypatch):
    """A failed vault write must prevent activation of a service without its secrets."""
    config = tmp_path / "@local.py"
    original = "username = 'operator'\ndocker = {}\n"
    config.write_text(original, encoding="utf-8")
    vault = tmp_path / "secrets.json.gpg"
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    monkeypatch.setattr(wizard.shutil, "which", lambda name: "/usr/bin/gpg" if name == "gpg" else None)
    answers = iter([""] * 7 + ["mdmesh"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))

    def fail_encrypt(_source, _destination):
        raise wizard.ConfigError("synthetic encryption failure")

    monkeypatch.setattr(wizard, "encrypt_vault", fail_encrypt)
    result = wizard.main("mdmesh", ["--config", str(config), "--vault", str(vault), "--write"])
    assert result == 2
    assert config.read_text(encoding="utf-8") == original
    assert not vault.exists()
    assert not (tmp_path / "secrets.json").exists()



def test_confirmed_write_encrypts_existing_plaintext_even_when_values_are_kept(tmp_path, monkeypatch):
    """An operator's explicit write converts an installer-seeded plaintext vault."""
    config = tmp_path / "@local.py"
    service_config = {key: details["default"] for key, details in wizard.CONFIG["mdmesh"].items()}
    original = wizard.update_config_source("docker = {}\n", "mdmesh", service_config)
    config.write_text(original, encoding="utf-8")
    vault = tmp_path / "secrets.json.gpg"
    plaintext = tmp_path / "secrets.json"
    document = {
        "hosts": {
            "@local": {
                "docker": {
                    "mdmesh": {
                        "database_password": "a" * 64,
                        "hash_secret": "b" * 64,
                        "admin_password": "c" * 64,
                    }
                }
            }
        }
    }
    plaintext.write_text(json.dumps(document), encoding="utf-8")
    plaintext.chmod(0o600)
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    monkeypatch.setattr(wizard.shutil, "which", lambda name: "/usr/bin/gpg" if name == "gpg" else None)
    answers = iter([""] * 10 + ["mdmesh"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))

    def fake_encrypt(_source, destination):
        destination.write_bytes(b"opaque encrypted vault")
        destination.chmod(0o600)

    monkeypatch.setattr(wizard, "encrypt_vault", fake_encrypt)
    result = wizard.main("mdmesh", ["--config", str(config), "--vault", str(vault), "--write"])
    assert result == 0
    assert vault.read_bytes() == b"opaque encrypted vault"
    assert not plaintext.exists()
    assert config.read_text(encoding="utf-8") == original



def flatten_secret_paths(value, prefix=()):
    """Return leaf paths in one documented JSON secret object."""
    if not isinstance(value, dict):
        return {prefix} if prefix else set()
    paths = set()
    for key, child in value.items():
        paths.update(flatten_secret_paths(child, prefix + (key,)))
    return paths


def test_wizard_schema_matches_each_service_documentation():
    """Prompted options and encrypted secret paths stay aligned with the service sites."""
    for service, options in wizard.CONFIG.items():
        page = (ROOT / "docs" / "docker" / f"{service}.md").read_text(encoding="utf-8")
        config_match = re.search(r"```python\n(.*?)\n```", page, re.DOTALL)
        secrets_match = re.search(r"```json\n(.*?)\n```", page, re.DOTALL)
        assert config_match, f"{service} documentation has no Python configuration example"
        config_tree = ast.parse(config_match.group(1))
        documented_config = ast.literal_eval(config_tree.body[0].value)[service]
        assert set(options) == set(documented_config), f"{service} wizard options drifted from its documentation"
        expected_paths = {tuple(spec["path"]) for spec in wizard.SECRETS.get(service, [])}
        if expected_paths:
            assert "## Encrypted secrets" in page, f"{service} is missing its encrypted-secret example"
            assert secrets_match, f"{service} documentation has no encrypted JSON example"
            documented_secrets = json.loads(secrets_match.group(1))
            assert flatten_secret_paths(documented_secrets) == expected_paths, (
                f"{service} wizard secret paths drifted from its documentation"
            )
        else:
            assert "## Encrypted secrets" not in page, (
                f"{service} has no deployment secrets; remove its empty vault example"
            )


class InteractiveOutput:
    """Capture explicitly revealed credentials while advertising a terminal."""

    def __init__(self):
        self.value = ""

    def isatty(self):
        return True

    def write(self, value):
        self.value += value

    def flush(self):
        pass


def test_prompt_secrets_collects_only_changed_values_for_explicit_reveal(monkeypatch):
    monkeypatch.setattr(wizard, "generate_value", lambda _spec: "new-synthetic-secret-value-1234567890")
    revealed = {}
    updated, changed = wizard.prompt_secrets("mdmesh", {}, revealed)
    assert changed == 3
    assert revealed == {
        "database_password": "new-synthetic-secret-value-1234567890",
        "hash_secret": "new-synthetic-secret-value-1234567890",
        "admin_password": "new-synthetic-secret-value-1234567890",
    }
    assert updated == {key: "new-synthetic-secret-value-1234567890" for key in revealed}


def test_timetagger_reveal_keeps_plaintext_out_of_the_vault_value(monkeypatch):
    password = "timetagger-synthetic-password"
    monkeypatch.setattr(builtins, "input", lambda _prompt: "operator")
    monkeypatch.setattr(wizard.getpass, "getpass", lambda _prompt: password)
    monkeypatch.setattr(wizard.shutil, "which", lambda _name: "/usr/bin/htpasswd")

    class Result:
        returncode = 0
        stdout = "operator:$2b$12$synthetic-hash\n"

    monkeypatch.setattr(wizard.subprocess, "run", lambda *_args, **_kwargs: Result())
    revealed = {}
    value = wizard.prompt_timetagger(None, revealed)
    assert value.startswith("operator:$2b$")
    assert password not in value
    assert revealed == {"credentials.password": password}


def test_show_secrets_requires_write_and_terminal_output(tmp_path, monkeypatch):
    config = tmp_path / "@local.py"
    config.write_text("docker = {}\n", encoding="utf-8")
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    with pytest.raises(SystemExit) as error:
        wizard.main("adguard_home", ["--config", str(config), "--show-secrets"])
    assert error.value.code == 2

    with pytest.raises(SystemExit) as error:
        wizard.main("adguard_home", ["--config", str(config), "--write", "--show-secrets"])
    assert error.value.code == 2
    assert config.read_text(encoding="utf-8") == "docker = {}\n"


def test_show_secrets_prints_changed_values_only_after_successful_encrypted_write(
    tmp_path, monkeypatch
):
    config = tmp_path / "@local.py"
    config.write_text("username = 'operator'\ndocker = {}\n", encoding="utf-8")
    vault = tmp_path / "secrets.json.gpg"
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    output = InteractiveOutput()
    monkeypatch.setattr(wizard.sys, "stdout", output)
    monkeypatch.setattr(wizard.shutil, "which", lambda name: "/usr/bin/gpg" if name == "gpg" else None)
    generated = iter(["db-password-synthetic-value-1234567890", "hash-secret-synthetic-value-1234567890", "admin-password-synthetic-value-1234567890"])
    monkeypatch.setattr(wizard, "generate_value", lambda _spec: next(generated))
    answers = iter([""] * len(wizard.CONFIG["mdmesh"]) + ["mdmesh"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))

    def fake_encrypt(_source, destination):
        destination.write_bytes(b"opaque synthetic ciphertext")
        destination.chmod(0o600)

    monkeypatch.setattr(wizard, "encrypt_vault", fake_encrypt)
    result = wizard.main(
        "mdmesh",
        ["--config", str(config), "--vault", str(vault), "--write", "--show-secrets"],
    )
    assert result == 0
    assert vault.read_bytes() == b"opaque synthetic ciphertext"
    assert "database_password: db-password-synthetic-value-1234567890" in output.value
    assert "hash_secret: hash-secret-synthetic-value-1234567890" in output.value
    assert "admin_password: admin-password-synthetic-value-1234567890" in output.value
    assert "New or replaced secret values" in output.value
    assert not (tmp_path / "secrets.json").exists()


def test_default_write_never_prints_secret_values(tmp_path, monkeypatch, capsys):
    config = tmp_path / "@local.py"
    config.write_text("username = 'operator'\ndocker = {}\n", encoding="utf-8")
    vault = tmp_path / "secrets.json.gpg"
    monkeypatch.setattr(wizard.sys, "stdin", InteractiveInput())
    monkeypatch.setattr(wizard.shutil, "which", lambda name: "/usr/bin/gpg" if name == "gpg" else None)
    monkeypatch.setattr(wizard, "generate_value", lambda _spec: "must-not-be-printed-synthetic-secret-long-enough-1234567890")
    answers = iter([""] * len(wizard.CONFIG["mdmesh"]) + ["mdmesh"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))

    def fake_encrypt(_source, destination):
        destination.write_bytes(b"opaque synthetic ciphertext")
        destination.chmod(0o600)

    monkeypatch.setattr(wizard, "encrypt_vault", fake_encrypt)
    result = wizard.main("mdmesh", ["--config", str(config), "--vault", str(vault), "--write"])
    assert result == 0
    assert "must-not-be-printed-synthetic-secret-long-enough-1234567890" not in capsys.readouterr().out

def test_redis_wizard_skips_vault_credentials_when_auth_is_disabled():
    """Disabling Redis password auth does not force unused secrets into the vault."""
    updated, changed = wizard.prompt_secrets("redis", {}, config={"password_enabled": False})
    assert updated == {}
    assert changed == 0


def test_optional_empty_string_service_options_are_accepted():
    """DNSCrypt/Munin/Postfix support empty optional list/relay configuration."""
    wizard.validate_config_option("nodes", "", "")
    wizard.validate_config_option("relayhost", "", "")


def test_network_security_service_wizard_secrets_and_public_key_validation():
    """Wizard inputs keep network exposure constrained and reject incomplete credentials."""
    for service in ("mosquitto", "grafana", "redis", "rabbitmq", "icinga"):
        assert service in wizard.CONFIG
        assert service in wizard.SECRETS
    for service in ("dnscrypt_proxy", "dropbear", "fail2ban", "munin", "prometheus"):
        assert service in wizard.CONFIG
        assert service not in wizard.SECRETS

    with pytest.raises(wizard.ConfigError, match="loopback"):
        wizard.validate_config_option("listen_address", "127.0.0.1", "0.0.0.0")
    with pytest.raises(wizard.ConfigError, match="public-key"):
        wizard.validate_config_option("authorized_keys", [], [])
    with pytest.raises(wizard.ConfigError, match="public-key"):
        wizard.validate_config_option("authorized_keys", [], ["bad-key"])
    with pytest.raises(wizard.ConfigError, match="invalid IP address"):
        wizard.validate_config_option("mynetworks", "127.0.0.0/8", "not-cidr")
    with pytest.raises(wizard.ConfigError, match="20 characters"):
        wizard.validate_secret("mosquitto", ["password"], "too-short")
    with pytest.raises(wizard.ConfigError, match="alphanumeric"):
        wizard.validate_secret("rabbitmq", ["username"], "bad-user")


def test_postfix_wizard_rejects_partial_upstream_authentication(monkeypatch):
    """Optional SMTP credentials must be stored as a complete pair."""
    answers = iter(["smtp-user", ""])
    monkeypatch.setattr(wizard.getpass, "getpass", lambda _prompt: next(answers))
    with pytest.raises(wizard.ConfigError, match="requires both"):
        wizard.prompt_secrets("postfix", {})
