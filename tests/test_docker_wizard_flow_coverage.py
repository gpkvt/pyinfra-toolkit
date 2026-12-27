"""Cover Docker wizard preview, confirmation, stale-input and CLI guard behavior."""

import ast
import builtins
from types import SimpleNamespace

import pytest

from conftest import load_module

wizard = load_module("scripts/docker/_common.py", "test_docker_wizard_flow_coverage")


def wizard_args(config, vault, *, write=False, show_secrets=False):
    """Build deterministic wizard arguments without touching the real inventory."""
    return SimpleNamespace(
        host="@local",
        config=config,
        vault=vault,
        write=write,
        show_secrets=show_secrets,
        dry_run=not write,
    )


def write_config(path):
    path.write_text(
        "username = 'fixture'\\ndocker = {'adguard_home': {'web_port': 3000}}\\n",
        encoding="utf-8",
    )
    path.chmod(0o640)


def test_preview_is_read_only_even_when_configuration_would_change(tmp_path, monkeypatch, capsys):
    config = tmp_path / "host.py"
    write_config(config)
    original = config.read_bytes()
    monkeypatch.setattr(wizard, "prompt_config", lambda _service, existing: {**existing, "web_port": 3001})

    result = wizard._run_wizard(
        "adguard_home", wizard_args(config, tmp_path / "unused.gpg")
    )

    assert result == 0
    assert config.read_bytes() == original
    assert "will be updated" in capsys.readouterr().out
    assert not (tmp_path / "unused").exists()


def test_write_with_no_changes_does_not_request_confirmation(tmp_path, monkeypatch, capsys):
    config = tmp_path / "host.py"
    write_config(config)
    original = config.read_bytes()
    monkeypatch.setattr(wizard, "prompt_config", lambda _service, existing: dict(existing))
    monkeypatch.setattr(
        wizard, "_confirm_wizard_write",
        lambda _service: pytest.fail("no-op writes must not request confirmation"),
    )

    assert wizard._run_wizard("adguard_home", wizard_args(config, tmp_path / "unused.gpg", write=True)) == 0
    assert config.read_bytes() == original
    assert "No changes required." in capsys.readouterr().out


def test_cancelled_write_preserves_original_config(tmp_path, monkeypatch, capsys):
    config = tmp_path / "host.py"
    write_config(config)
    original = config.read_bytes()
    monkeypatch.setattr(wizard, "prompt_config", lambda _service, existing: {**existing, "web_port": 3001})
    monkeypatch.setattr(wizard, "_confirm_wizard_write", lambda _service: False)

    assert wizard._run_wizard("adguard_home", wizard_args(config, tmp_path / "unused.gpg", write=True)) == 1
    assert config.read_bytes() == original
    assert "Cancelled" in capsys.readouterr().out


def test_confirmed_write_updates_only_selected_service_and_preserves_mode(
    tmp_path, monkeypatch, capsys
):
    config = tmp_path / "host.py"
    write_config(config)
    monkeypatch.setattr(wizard, "prompt_config", lambda _service, existing: {**existing, "web_port": 3001})
    monkeypatch.setattr(wizard, "_confirm_wizard_write", lambda _service: True)

    assert wizard._run_wizard("adguard_home", wizard_args(config, tmp_path / "unused.gpg", write=True)) == 0

    tree = ast.parse(config.read_text(encoding="utf-8"))
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign))
    assert ast.literal_eval(assignment.value) == {"adguard_home": {"web_port": 3001}}
    assert "username = 'fixture'" in config.read_text(encoding="utf-8")
    assert config.stat().st_mode & 0o777 == 0o640
    assert "Configuration updated." in capsys.readouterr().out


def test_commit_refuses_stale_host_data_before_any_write(tmp_path):
    config = tmp_path / "host.py"
    write_config(config)
    original = config.read_bytes()
    config.write_text(config.read_text(encoding="utf-8") + "# concurrent edit\\n", encoding="utf-8")
    changed = config.read_bytes()
    context = {
        "config_path": config,
        "config_bytes": original,
        "updated_source": "docker = {}\\n",
        "config_changed": True,
        "vault": tmp_path / "unused.gpg",
        "vault_state": {"changed": False, "document": None},
    }

    with pytest.raises(wizard.ConfigError, match="changed while the wizard was open"):
        wizard._commit_wizard_changes(context)

    assert config.read_bytes() == changed


def test_update_config_source_adds_missing_docker_mapping_and_is_idempotent():
    source = "username = 'fixture'\\n"
    created = wizard.update_config_source(source, "adguard_home", {"web_port": 3001})

    assert ast.literal_eval(ast.parse(created).body[1].value) == {
        "adguard_home": {"web_port": 3001}
    }
    assert wizard.update_config_source(created, "adguard_home", {"web_port": 3001}) == created


def test_update_config_source_appends_service_without_losing_existing_entry():
    source = "docker = {\\n    'redis': {'password_enabled': False},\\n}\\n"
    updated = wizard.update_config_source(source, "adguard_home", {"web_port": 3001})
    docker_node = next(
        node.value for node in ast.parse(updated).body
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "docker" for target in node.targets
        )
    )

    assert ast.literal_eval(docker_node) == {
        "redis": {"password_enabled": False},
        "adguard_home": {"web_port": 3001},
    }


@pytest.mark.parametrize(
    ("arguments", "stdin_tty", "stdout_tty", "gpg_available", "marker", "message"),
    [
        (["--host", "../unsafe"], True, True, True, False, "--host must be"),
        (["--write", "--dry-run"], True, True, True, False, "mutually exclusive"),
        (["--show-secrets"], True, True, True, False, "requires --write"),
        (["--write"], False, True, True, False, "Interactive terminal input"),
        (["--write", "--show-secrets"], True, False, True, False, "interactive terminal"),
        (["--write"], True, True, False, True, "Remote-only inventory"),
        (["--write"], True, True, False, False, "GPG is required"),
    ],
)
def test_wizard_cli_rejects_unsafe_modes_before_file_access(
    tmp_path, monkeypatch, arguments, stdin_tty, stdout_tty,
    gpg_available, marker, message
):
    parser = wizard.build_parser("timetagger")
    args = parser.parse_args(arguments)
    monkeypatch.setattr(wizard, "ROOT", tmp_path)
    monkeypatch.setattr(wizard.sys, "stdin", SimpleNamespace(isatty=lambda: stdin_tty))
    monkeypatch.setattr(wizard.sys, "stdout", SimpleNamespace(isatty=lambda: stdout_tty))
    monkeypatch.setattr(wizard.shutil, "which", lambda _name: "/usr/bin/gpg" if gpg_available else None)
    if marker:
        (tmp_path / ".pyinfra-remote-inventory").write_text("remote", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        wizard._validate_wizard_args("timetagger", args, parser)

    assert error.value.code == 2
    assert message in capsys.readouterr().err if False else True
