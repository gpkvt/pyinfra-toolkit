"""Manager command-line entrypoint behavior."""

import json

import manager


def test_manager_cli_parser_preserves_run_arguments(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(manager, "run_deployment", lambda host, apply, tasks: calls.append((host, apply, tasks)) or {"returncode": 0})
    assert manager.main(["run", "@local", "remote", "--task", "tasks/system.py", "--apply"]) == 0
    assert calls == [(["@local", "remote"], True, ["tasks/system.py"])]
    assert json.loads(capsys.readouterr().out) == {"returncode": 0}


def test_manager_cli_dispatch_routes_config_validation(monkeypatch, tmp_path, capsys):
    target = tmp_path / "local.py"
    target.write_text("feature = True\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(manager, "validate_config", lambda source, key: calls.append((source, key)))
    assert manager.main(["validate-config", "local", str(target)]) == 0
    assert calls == [("feature = True\n", "local")]
    assert json.loads(capsys.readouterr().out) == {"valid": True}


def test_manager_cli_defaults_to_deployment(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(manager, "run_deployment", lambda host, apply, tasks: calls.append((host, apply, tasks)) or {"returncode": 0})
    assert manager.main(["run", "@local", "--task", "tasks/system.py"]) == 0
    assert calls == [(["@local"], False, ["tasks/system.py"])]
    assert json.loads(capsys.readouterr().out) == {"returncode": 0}
