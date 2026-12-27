"""Exercise Docker wizard filesystem, AST and secret-handling trust boundaries."""

import ast
import builtins
import os
import stat
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from conftest import load_module

wizard = load_module("scripts/docker/_common.py", "test_docker_common_coverage")


def test_safe_read_refuses_links_special_files_and_shared_inode(tmp_path):
    target = tmp_path / "target"
    target.write_text("synthetic", encoding="utf-8")
    linked = tmp_path / "linked"
    linked.symlink_to(target)
    with pytest.raises(wizard.ConfigError, match="unsafe file"):
        wizard.safe_read(linked)
    hardlink = tmp_path / "hardlink"
    os.link(target, hardlink)
    with pytest.raises(wizard.ConfigError, match="unsafe file"):
        wizard.safe_read(target)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(wizard.ConfigError, match="unsafe file"):
        wizard.safe_read(fifo)


def test_safe_read_enforces_private_permissions_and_size_limit(tmp_path):
    private = tmp_path / "private"
    private.write_text("synthetic", encoding="utf-8")
    private.chmod(0o644)
    with pytest.raises(wizard.ConfigError, match="unsafe file"):
        wizard.safe_read(private, private=True)
    oversized = tmp_path / "oversized"
    oversized.write_bytes(b"x" * (wizard.MAX_CONFIG_SIZE + 1))
    with pytest.raises(wizard.ConfigError, match="unsafe file"):
        wizard.safe_read(oversized)


def test_safe_read_returns_missing_and_owned_regular_content(tmp_path):
    path = tmp_path / "config.py"
    assert wizard.safe_read(path) is None
    path.write_bytes(b"username = 'fixture'\n")
    assert wizard.safe_read(path) == b"username = 'fixture'\n"


def test_atomic_write_failure_keeps_original_and_cleans_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "config.py"
    path.write_text("before\n", encoding="utf-8")
    def fail_replace(*_args):
        raise OSError("synthetic replace failure")
    monkeypatch.setattr(wizard.os, "replace", fail_replace)
    with pytest.raises(OSError, match="synthetic replace failure"):
        wizard.atomic_write(path, b"after\n", 0o600)
    assert path.read_text(encoding="utf-8") == "before\n"
    assert list(tmp_path.iterdir()) == [path]


def test_atomic_write_creates_missing_parent_and_preserves_requested_mode(tmp_path):
    path = tmp_path / "private" / "nested" / "config.py"
    wizard.atomic_write(path, b"fixture = True\n", 0o640)
    assert path.read_bytes() == b"fixture = True\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_update_config_source_handles_annotated_assignment_and_preserves_other_data():
    source = (
        "username = 'fixture'\n"
        "docker: dict = {'adguard_home': {'web_port': 3000}}  # keep annotation\n"
        "timezone = 'Etc/UTC'\n"
    )
    updated = wizard.update_config_source(source, "adguard_home", {"web_port": 3001})
    tree = ast.parse(updated)
    assignment = next(node for node in tree.body if isinstance(node, ast.AnnAssign))
    assert ast.literal_eval(assignment.value) == {"adguard_home": {"web_port": 3001}}
    assert "# keep annotation" in updated
    assert "timezone = 'Etc/UTC'" in updated


def test_update_config_source_rejects_invalid_syntax_non_mapping_and_duplicate_keys():
    for source in ("docker = {\n", "docker = []\n", "docker = {'adguard_home': {}, 'adguard_home': {}}\n"):
        with pytest.raises(wizard.ConfigError):
            wizard.update_config_source(source, "adguard_home", {"web_port": 3001})


def test_update_config_source_rejects_non_literal_service_entry():
    with pytest.raises(wizard.ConfigError, match="literal values only"):
        wizard.update_config_source("docker = {'adguard_home': make_config()}\n",
                                    "adguard_home", {"web_port": 3001})


def test_nested_secret_helpers_preserve_siblings_and_reject_shape_conflicts():
    document = {"environment": {"KEEP": "untouched"}}
    wizard.nested_set(document, ["environment", "NEW"], "synthetic-secret")
    assert wizard.nested_get(document, ["environment", "NEW"]) == "synthetic-secret"
    assert wizard.nested_get(document, ["environment", "missing"]) is None
    wizard.nested_delete(document, ["environment", "NEW"])
    wizard.nested_delete(document, ["missing", "NEW"])
    assert document == {"environment": {"KEEP": "untouched"}}
    with pytest.raises(wizard.ConfigError, match="structure conflicts"):
        wizard.nested_get({"environment": "not-a-mapping"}, ["environment", "TOKEN"])
    with pytest.raises(wizard.ConfigError, match="structure conflicts"):
        wizard.nested_set({"environment": "not-a-mapping"}, ["environment", "TOKEN"], "secret")


@pytest.mark.parametrize(("answer", "expected"), [
    ("", True), ("true", True), ("yes", True), ("Y", True), ("1", True),
    ("false", False), ("no", False), ("N", False), ("0", False),
])
def test_boolean_prompt_accepts_explicit_aliases_and_blank_default(monkeypatch, answer, expected):
    monkeypatch.setattr(builtins, "input", lambda _prompt: answer)
    assert getattr(wizard, "_prompt_boolean")("enabled", True) is expected


def test_config_prompts_reject_ambiguous_values_and_invalid_json(monkeypatch):
    monkeypatch.setattr(builtins, "input", lambda _prompt: "maybe")
    with pytest.raises(wizard.ConfigError, match="true or false"):
        getattr(wizard, "_prompt_boolean")("enabled", True)
    monkeypatch.setattr(builtins, "input", lambda _prompt: "{broken")
    with pytest.raises(wizard.ConfigError, match="valid JSON"):
        getattr(wizard, "_prompt_json")("settings", {}, "{}")
    monkeypatch.setattr(builtins, "input", lambda _prompt: "not-an-int")
    with pytest.raises(wizard.ConfigError, match="integer"):
        getattr(wizard, "_prompt_integer")("port", 3000, False)


def test_prompt_config_keeps_valid_existing_values_and_hides_existing_port(monkeypatch, capsys):
    answers = iter(["", ""])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))
    existing = {"image": "example.invalid/adguard:fixture", "web_port": 3043}
    assert wizard.prompt_config("adguard_home", existing) == existing
    assert "3043" not in capsys.readouterr().out


def test_postfix_relay_auth_requires_both_username_and_password():
    getattr(wizard, "_validate_postfix_secrets")({"relayhost_username": "fixture", "relayhost_password": "secret"})
    getattr(wizard, "_validate_postfix_secrets")({})
    with pytest.raises(wizard.ConfigError, match="requires both"):
        getattr(wizard, "_validate_postfix_secrets")({"relayhost_username": "fixture"})
    with pytest.raises(wizard.ConfigError, match="requires both"):
        getattr(wizard, "_validate_postfix_secrets")({"relayhost_password": "synthetic-secret"})


def test_decrypt_and_encrypt_vault_fail_without_exposing_process_output(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=2, stdout="secret-output"))
    with pytest.raises(wizard.ConfigError, match="could not decrypt"):
        wizard.decrypt_vault(tmp_path / "vault.gpg", tmp_path / "plain.json")
    with pytest.raises(wizard.ConfigError, match="could not encrypt"):
        wizard.encrypt_vault(tmp_path / "plain.json", tmp_path / "vault.gpg")


def test_load_vault_creates_empty_document_and_rejects_both_formats(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "ROOT", tmp_path)
    vault = tmp_path / "secrets.json.gpg"
    temporary = tmp_path / "private"
    temporary.mkdir(mode=0o700)
    document, source, plaintext = wizard.load_vault(vault, temporary)
    assert document == {} and source == "new" and plaintext == tmp_path / "secrets.json"
    vault.write_bytes(b"encrypted")
    vault.chmod(0o600)
    plaintext.write_bytes(b"{}")
    plaintext.chmod(0o600)
    with pytest.raises(wizard.ConfigError, match="Both encrypted and plaintext"):
        wizard.load_vault(vault, temporary)


def test_load_vault_refuses_remote_only_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "ROOT", tmp_path)
    (tmp_path / ".pyinfra-remote-inventory").write_text("remote", encoding="utf-8")
    with pytest.raises(wizard.ConfigError, match="Remote-only inventory"):
        wizard.load_vault(tmp_path / "secrets.json.gpg", tmp_path)


def test_read_service_config_refuses_missing_invalid_and_wrong_shape_files(tmp_path):
    path = tmp_path / "inventory.py"
    with pytest.raises(wizard.ConfigError, match="does not exist"):
        getattr(wizard, "_read_service_config")(path, "adguard_home")
    path.write_text("docker = make_config()\n", encoding="utf-8")
    with pytest.raises(wizard.ConfigError, match="literal values only"):
        getattr(wizard, "_read_service_config")(path, "adguard_home")
    path.write_text("docker = {'adguard_home': []}\n", encoding="utf-8")
    with pytest.raises(wizard.ConfigError, match="must be a dictionary"):
        getattr(wizard, "_read_service_config")(path, "adguard_home")


def test_prepare_vault_state_skips_services_without_secrets_and_disabled_redis(tmp_path):
    args = SimpleNamespace(host="@local", show_secrets=False)
    with ExitStack() as cleanup:
        state = getattr(wizard, "_prepare_vault_state")("adguard_home", args, tmp_path / "missing.gpg", {}, cleanup)
    assert state["changed"] is False and state["source"] is None
    with ExitStack() as cleanup:
        state = getattr(wizard, "_prepare_vault_state")("redis", args, tmp_path / "missing.gpg",
                                            {"password_enabled": False}, cleanup)
    assert state["changed"] is False and state["document"] is None
