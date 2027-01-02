"""Cover Docker wizard prompts, vault loading and refusal paths."""

import builtins
import json
import os
from types import SimpleNamespace

import pytest

from conftest import load_module

wizard = load_module("scripts/docker/_common.py", "test_docker_wizard_prompt_coverage")

HASH = "$2y$12$synthetic"
EXISTING = f"operator:{HASH}"


@pytest.fixture(name="answers")
def fixture_answers(monkeypatch):
    """Supply exact prompt answers and fail on any unexpected prompt."""
    def configure(*visible, hidden=()):
        visible, hidden = list(visible), list(hidden)

        def answer(queue, prompt):
            if not queue:
                pytest.fail(f"unexpected prompt: {prompt}")
            return queue.pop(0)

        monkeypatch.setattr(builtins, "input", lambda prompt="": answer(visible, prompt))
        monkeypatch.setattr(wizard.getpass, "getpass", lambda prompt="": answer(hidden, prompt))
        return visible, hidden
    return configure


@pytest.fixture(name="htpasswd")
def fixture_htpasswd(monkeypatch):
    """Replace htpasswd with a recorded synthetic process."""
    calls = []
    result = SimpleNamespace(returncode=0, stdout=f"operator:{HASH}\n\n")
    monkeypatch.setattr(wizard.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        wizard.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)) or result)
    return calls, result


def test_timetagger_keeps_a_valid_existing_credential(answers, htpasswd):
    answers("")
    assert wizard.prompt_timetagger(EXISTING) == EXISTING
    assert not htpasswd[0]


def test_timetagger_service_secret_is_unchanged_when_kept(answers):
    scope = {"timetagger": {"credentials": EXISTING}}
    answers("")
    assert wizard.prompt_secrets("timetagger", scope) == ({"credentials": EXISTING}, 0)


def test_timetagger_refuses_to_keep_an_invalid_existing_credential(answers):
    answers("yes")
    with pytest.raises(wizard.ConfigError, match="bcrypt-hash") as error:
        wizard.prompt_timetagger("operator:synthetic-plain")
    assert "synthetic-plain" not in str(error.value)


def test_timetagger_replacement_sends_the_password_on_stdin_only(answers, htpasswd):
    answers("no", "operator", hidden=["synthetic-password"])
    assert wizard.prompt_timetagger(EXISTING) == f"operator:{HASH}"
    (command, options), = htpasswd[0]
    assert "synthetic-password" not in " ".join(command)
    assert options["input"] == "synthetic-password\n"


@pytest.mark.parametrize("username", ["", "-option", "user:name", "user name"])
def test_timetagger_rejects_unsafe_usernames_before_running_a_process(answers, htpasswd, username):
    answers(username)
    with pytest.raises(wizard.ConfigError, match="username must use"):
        wizard.prompt_timetagger(None)
    assert not htpasswd[0]


def test_timetagger_requires_a_password_and_a_working_htpasswd(answers, htpasswd, monkeypatch):
    calls, result = htpasswd
    answers("operator", hidden=[""])
    with pytest.raises(wizard.ConfigError, match="must not be empty"):
        wizard.prompt_timetagger(None)
    assert not calls
    result.returncode = 1
    answers("operator", hidden=["synthetic-password"])
    with pytest.raises(wizard.ConfigError, match="could not generate") as error:
        wizard.prompt_timetagger(None)
    assert "synthetic-password" not in str(error.value)
    monkeypatch.setattr(wizard.shutil, "which", lambda _name: None)
    answers("operator", hidden=["synthetic-password"])
    with pytest.raises(wizard.ConfigError, match="Install apache2-utils"):
        wizard.prompt_timetagger(None)


def test_text_secrets_default_keep_and_replace(answers):
    scope = {"rabbitmq": {"username": "operator", "password": "p" * 32}}
    answers("", "")
    assert wizard.prompt_secrets("rabbitmq", scope) == (scope["rabbitmq"], 0)
    answers("replacement", "")
    updated, count = wizard.prompt_secrets("rabbitmq", scope)
    assert (updated, count) == ({"username": "replacement", "password": "p" * 32}, 1)
    assert scope["rabbitmq"]["username"] == "operator"


def test_external_secret_can_be_kept_replaced_or_skipped(answers):
    old, new = "$argon2id$synthetic-old", "$argon2id$synthetic-new"
    scope = {"vaultwarden": {"admin_token": old}}
    answers("")
    assert wizard.prompt_secrets("vaultwarden", scope) == ({"admin_token": old}, 0)
    answers("no", hidden=[new])
    assert wizard.prompt_secrets("vaultwarden", scope) == ({"admin_token": new}, 1)
    answers("no", hidden=[""])
    assert wizard.prompt_secrets("vaultwarden", scope) == ({"admin_token": old}, 0)


def test_required_external_secret_cannot_be_skipped(answers, monkeypatch):
    monkeypatch.setitem(wizard.SECRETS, "vaultwarden", [wizard.secret("admin_token", kind="external")])
    answers(hidden=[""])
    with pytest.raises(wizard.ConfigError, match="value is required for admin_token"):
        wizard.prompt_secrets("vaultwarden", {})


def test_managed_secret_accepts_a_validated_manual_value(answers):
    scope = {"grafana": {"admin_password": "o" * 16}}
    answers("no", "no", hidden=["n" * 16])
    assert wizard.prompt_secrets("grafana", scope) == ({"admin_password": "n" * 16}, 1)
    answers("no", "no", hidden=["synthetic"])
    with pytest.raises(wizard.ConfigError, match="at least 16") as error:
        wizard.prompt_secrets("grafana", scope)
    assert "synthetic" not in str(error.value)
    assert scope == {"grafana": {"admin_password": "o" * 16}}


def test_reentering_the_same_secret_is_not_a_change(answers):
    revealed = {}
    answers("no", "no", hidden=["o" * 16])
    assert wizard.prompt_secrets(
        "grafana", {"grafana": {"admin_password": "o" * 16}}, revealed) == ({"admin_password": "o" * 16}, 0)
    assert not revealed


def test_malformed_service_secrets_are_refused_and_services_without_secrets_skip(answers):
    answers()
    with pytest.raises(wizard.ConfigError, match="secrets.docker.redis must be an object"):
        wizard.prompt_secrets("redis", {"redis": []})
    assert wizard.prompt_secrets("adguard_home", {"adguard_home": {"other": "kept"}}) == ({}, 0)


def test_boolean_options_use_the_boolean_prompt(answers):
    remaining, _ = answers("", "", "no")
    updated = wizard.prompt_config("redis", {})
    assert updated["password_enabled"] is False
    assert not remaining


def test_secret_schema_rejects_excess_positional_options():
    with pytest.raises(wizard.ConfigError, match="Invalid secret schema"):
        wizard.secret("name", "hex", 32, True, None, None, "extra")


def test_source_editing_refuses_non_string_keys_and_non_mapping_services():
    with pytest.raises(wizard.ConfigError, match="keys must be literal strings"):
        wizard.update_config_source("docker = {1: {}}\n", "redis", {"port": 1})
    with pytest.raises(wizard.ConfigError, match="docker.redis must be a literal dictionary"):
        wizard.update_config_source("docker = {'redis': []}\n", "redis", {"port": 1})


def test_nested_secret_creates_missing_parents_without_touching_siblings():
    data = {"other": "kept", "environment": None}
    wizard.nested_set(data, ["environment", "TOKEN"], "synthetic")
    assert data == {"other": "kept", "environment": {"TOKEN": "synthetic"}}


def test_safe_read_refuses_a_file_replaced_while_opening(tmp_path, monkeypatch):
    path, replacement = tmp_path / "config.py", tmp_path / "replacement"
    path.write_text("original\n", encoding="utf-8")
    replacement.write_text("replaced\n", encoding="utf-8")
    real_open = os.open
    monkeypatch.setattr(wizard.os, "open", lambda _path, flags: real_open(replacement, flags))
    with pytest.raises(wizard.ConfigError, match="changed while opening"):
        wizard.safe_read(path)


def test_safe_read_refuses_a_file_growing_past_the_limit(tmp_path, monkeypatch):
    path = tmp_path / "config.py"
    path.write_bytes(b"small")
    real_open = os.open

    def grow(target, flags):
        path.write_bytes(b"much larger than allowed")
        return real_open(target, flags)

    monkeypatch.setattr(wizard, "MAX_CONFIG_SIZE", 8)
    monkeypatch.setattr(wizard.os, "open", grow)
    with pytest.raises(wizard.ConfigError, match="too large"):
        wizard.safe_read(path)


@pytest.fixture(name="gpg")
def fixture_gpg(tmp_path, monkeypatch):
    """Emulate GPG file output with readable synthetic framing."""
    def run(command, **_kwargs):
        output = command[command.index("--output") + 1]
        with open(command[-1], "rb") as handle:
            payload = handle.read()
        payload = payload.removeprefix(b"SEALED") if "--decrypt" in command else b"SEALED" + payload
        with open(output, "wb") as handle:
            handle.write(payload)
        os.chmod(output, 0o600)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(wizard, "ROOT", tmp_path)
    monkeypatch.setattr(wizard.subprocess, "run", run)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    return tmp_path / "secrets.json.gpg", private


def test_encrypted_vault_round_trip_keeps_unrelated_secrets(gpg):
    vault, private = gpg
    document = {"shared": {"other": "kept"}, "hosts": {"@local": {"docker": {}}}}
    wizard.save_vault(document, vault, "new", vault.with_suffix(""), private)
    assert vault.read_bytes().startswith(b"SEALED")
    assert vault.stat().st_mode & 0o777 == 0o600
    loaded, source, plaintext = wizard.load_vault(vault, private)
    assert (loaded, source, plaintext) == (document, "encrypted", vault.with_suffix(""))
    assert not plaintext.exists()


def test_plaintext_vault_is_loaded_without_being_removed(gpg):
    vault, private = gpg
    plaintext = vault.with_suffix("")
    plaintext.write_text(json.dumps({"shared": {}}), encoding="utf-8")
    plaintext.chmod(0o600)
    assert wizard.load_vault(vault, private) == ({"shared": {}}, "plaintext", plaintext)
    assert plaintext.exists()


def test_empty_encryption_output_preserves_the_existing_vault_and_plaintext(gpg, monkeypatch):
    vault, private = gpg
    plaintext = vault.with_suffix("")
    for path in (vault, plaintext):
        path.write_bytes(b"original")
        path.chmod(0o600)

    def empty(_source, target):
        target.write_bytes(b"")
        target.chmod(0o600)

    monkeypatch.setattr(wizard, "encrypt_vault", empty)
    with pytest.raises(wizard.ConfigError, match="empty encrypted vault"):
        wizard.save_vault({}, vault, "plaintext", plaintext, private)
    assert vault.read_bytes() == plaintext.read_bytes() == b"original"


def test_vault_lock_excludes_a_second_writer_until_released(tmp_path):
    vault = tmp_path / "secrets.json.gpg"
    descriptor = wizard.lock_vault_directory(vault)
    try:
        with pytest.raises(wizard.ConfigError, match="Another vault writer"):
            wizard.lock_vault_directory(vault)
    finally:
        os.close(descriptor)
    os.close(wizard.lock_vault_directory(vault))


@pytest.mark.parametrize(("source", "message"), [
    ("docker = {}\ndocker = {}\n", "Multiple top-level docker"),
    ("docker = ['redis']\n", "must be a dictionary"),
    ("docker = {'redis': []}\n", "docker.redis must be a dictionary"),
])
def test_ambiguous_host_data_is_reported_without_changes(tmp_path, monkeypatch, capsys, source, message):
    config = tmp_path / "host.py"
    config.write_text(source, encoding="utf-8")
    monkeypatch.setattr(wizard, "ROOT", tmp_path)
    monkeypatch.setattr(wizard.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(wizard.shutil, "which", lambda _name: "/usr/bin/gpg")
    assert wizard.main("redis", ["--config", str(config), "--write"]) == 2
    assert message in capsys.readouterr().err
    assert config.read_text(encoding="utf-8") == source


def test_missing_vault_directory_stops_before_locking_or_prompting(tmp_path, answers):
    answers()
    args = SimpleNamespace(host="@local", show_secrets=False)
    with wizard.ExitStack() as cleanup, pytest.raises(wizard.ConfigError, match="Vault directory does not exist"):
        getattr(wizard, "_prepare_vault_state")("grafana", args, tmp_path / "missing" / "vault.gpg", {}, cleanup)
    assert not (tmp_path / "missing").exists()


def test_reveal_reports_when_nothing_was_replaced(capsys):
    getattr(wizard, "_show_secret_reveal")({})
    assert "No new or replaced secret values" in capsys.readouterr().out
