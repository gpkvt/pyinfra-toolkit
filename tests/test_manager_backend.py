"""Tests for the Pyinfra Manager local backend."""
# pylint: disable=E1101,C0301
import importlib.util
from pathlib import Path

import pytest

import manager_support as support
from manager_support import inference_context, project_advice_context

MODULE = Path(__file__).resolve().parents[1] / "apps/pyinfra-manager/backend/manager.py"
SPEC = importlib.util.spec_from_file_location("manager_backend", MODULE)
manager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manager)


def test_discover_tasks_includes_core_and_nested_task_modules():
    tasks = {item["path"]: item for item in manager.discover_tasks()}
    assert tasks["tasks/apt.py"]["included_by_default"] is True
    assert tasks["tasks/system.py"]["included_by_default"] is True
    assert tasks["tasks/cron.py"]["included_by_default"] is False
    assert "tasks/workstation/cosmic/deploy.py" in tasks
    assert "tasks/workstation/backup.py" in tasks
    assert "tasks/docker/miniflux.py" in tasks


def test_config_validation_does_not_execute_python(tmp_path):
    marker = tmp_path / "executed"
    source = f"open({str(marker)!r}, 'w').write('unsafe')"
    manager.validate_config(source)
    assert not marker.exists()


def test_invalid_config_reports_syntax_error():
    with pytest.raises(manager.ManagerError, match="syntax error"):
        manager.validate_config("broken = (")


def test_save_config_is_idempotent_and_creates_private_backup(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    target = tmp_path / "@local.py"
    target.write_text("hostname = 'before'\n", encoding="utf-8")
    monkeypatch.setattr(manager, "_safe_config_path", lambda _key: target)
    assert manager.save_config("local", "hostname = 'after'\n") is True
    assert target.read_text(encoding="utf-8") == "hostname = 'after'\n"
    backup, = (tmp_path / "state/pyinfra-manager/backups").glob("@local.py.*.bak")
    assert backup.read_text(encoding="utf-8") == "hostname = 'before'\n"
    assert backup.stat().st_mode & 0o777 == 0o600
    assert manager.save_config("local", "hostname = 'after'\n") is False


def test_save_config_keeps_previous_backups(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    target = tmp_path / "workstation.py"
    target.write_text("workstation = {}\n", encoding="utf-8")
    monkeypatch.setattr(manager, "_safe_config_path", lambda _key: target)
    assert manager.save_config("workstation", "workstation = {'cosmic': {}}\n")
    assert manager.save_config("workstation", "workstation = {'power': {}}\n")
    backups = list((tmp_path / "state/pyinfra-manager/backups").glob("workstation.py.*.bak"))
    assert {path.read_text(encoding="utf-8") for path in backups} == {
        "workstation = {}\n", "workstation = {'cosmic': {}}\n",
    }


def test_backup_config_creates_timestamped_private_backup(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    target = tmp_path / "@local.py"
    target.write_text("hostname = 'private'\n", encoding="utf-8")
    monkeypatch.setattr(manager, "_safe_config_path", lambda _key: target)
    backup = Path(manager.backup_config("local"))
    assert backup.is_file()
    assert backup.read_text(encoding="utf-8") == "hostname = 'private'\n"
    assert backup.stat().st_mode & 0o777 == 0o600


def test_deployment_defaults_to_dry_run_and_uses_argument_list(monkeypatch):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return type("Result", (), {
            "returncode": 0,
            "stdout": "preview",
            "stderr": "",
        })()

    monkeypatch.setattr(manager, "configured_hosts", lambda: ["@local"])
    monkeypatch.setattr(manager.subprocess, "run", fake_run)
    result = manager.run_deployment("@local")
    assert result["dry_run"] is True
    assert "--dry" in captured["command"]
    assert "shell" not in captured
    assert captured["cwd"] == manager.ROOT


def test_deployment_rejects_hosts_outside_inventory(monkeypatch):
    monkeypatch.setattr(manager, "configured_hosts", lambda: ["@local"])
    with pytest.raises(manager.ManagerError, match="Unknown inventory host"):
        manager.run_deployment("untrusted-host")


def test_partial_deployment_rejects_helper_paths(monkeypatch):
    monkeypatch.setattr(manager, "configured_hosts", lambda: ["@local"])
    with pytest.raises(manager.ManagerError, match="Unsupported partial"):
        manager.run_deployment("@local", tasks=["tasks/docker/linkwarden_bookmarks.py"])


def test_partial_deployment_passes_selection_without_shell(monkeypatch):
    monkeypatch.setattr(manager, "configured_hosts", lambda: ["@local"])
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(kwargs)
        assert "--dry" in command
        return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(manager.subprocess, "run", fake_run)
    manager.run_deployment("@local", tasks=["tasks/system.py"])
    assert captured["env"]["PYINFRA_TOOLKIT_TASKS"] == "tasks/system.py"


def test_scalar_edit_preserves_comments_and_unrelated_source(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "available_timezones", lambda: {"UTC", "Europe/Amsterdam"})
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "all.py"
    source = "timezone = 'UTC'  # keep comment\nzsh = False\n"
    target.write_text(source, encoding="utf-8")
    rows = {row["path"]: row["value"] for row in manager.setting_catalog()}
    assert rows == {"timezone": "UTC", "zsh": False}
    edit = {"id": "group_data/all.py:timezone", "expected": "UTC", "present": True}
    assert not manager.save_settings([dict(edit, value="UTC")])
    assert manager.save_settings([dict(edit, value="Europe/Amsterdam")])
    assert target.read_text(encoding="utf-8") == source.replace("'UTC'", "'Europe/Amsterdam'")


def test_scalar_edit_rejects_nonliteral_and_unknown_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "all.py"
    source = "timezone = lookup()\n"
    target.write_text(source, encoding="utf-8")
    for name in ("timezone", "password"):
        with pytest.raises(manager.ManagerError):
            manager.save_settings([{"id": f"group_data/all.py:{name}", "value": "value",
                                    "expected": None, "present": False}])
    assert target.read_text(encoding="utf-8") == source


def test_vault_edit_launches_bundled_helper_without_capturing_secrets(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "secrets.json.gpg").write_bytes(b"ciphertext")
    helper = tmp_path / "files/scripts/gpg-vault"
    helper.parent.mkdir(parents=True)
    helper.touch()
    monkeypatch.setattr(manager.shutil, "which", lambda _name: "/usr/bin/cosmic-term")
    calls = []
    monkeypatch.setattr(manager.subprocess, "Popen", lambda *args, **kwargs: calls.append((args, kwargs)))
    assert manager.edit_vault() == {"launched": True}
    args, kwargs = calls[0]
    assert args[0][-2:] == [str(tmp_path), "edit"]
    assert str(helper) not in args[0]
    assert "-I" in args[0]
    assert "-c" in args[0]
    assert kwargs["stdout"] == manager.subprocess.DEVNULL
    assert kwargs["stderr"] == manager.subprocess.DEVNULL
    assert (tmp_path / "secrets.json.gpg").read_bytes() == b"ciphertext"


def test_vault_edit_rejects_plaintext_and_existing_create(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "secrets.json.gpg").touch()
    with pytest.raises(manager.ManagerError, match="already exists"):
        manager.edit_vault(create=True)
    (tmp_path / "secrets.json").touch()
    with pytest.raises(manager.ManagerError, match="Plaintext"):
        manager.edit_vault()


def test_overview_reads_metadata_without_initializing_config(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setattr(manager, "configured_hosts", lambda: ["@local"])
    monkeypatch.setattr(manager, "discover_tasks", lambda: [{"path": "tasks/system.py"}])
    monkeypatch.setattr(manager, "_safe_config_path", lambda key: tmp_path / key)
    assert manager.overview() == {
        "hosts": ["@local"], "tasks": 1, "config_files": 0,
        "vault": {"encrypted": False, "plaintext": False},
    }
    assert not list(tmp_path.iterdir())


def test_catalog_exposes_docker_services_but_not_manual_bookmark_sync():
    catalog = {item["path"]: item for item in manager.discover_tasks()}
    assert catalog["tasks/docker/miniflux.py"]["selectable"]
    assert catalog["tasks/docker/forgejo.py"]["entrypoint"]
    assert "tasks/docker/linkwarden_bookmarks.py" not in catalog
    assert catalog["tasks/docker/miniflux.py"]["description"]


def test_catalog_contains_infrastructure_and_cosmic_entrypoints_only():
    catalog = {item["path"] for item in manager.discover_tasks()}
    assert {"tasks/docker.py", "tasks/docker_cleanup.py", "tasks/caddy.py",
            "tasks/ufw.py", "tasks/workstation/cosmic/panel.py"} <= catalog
    assert "tasks/docker_config.py" not in catalog
    assert "tasks/docker/ci-smoke.py" not in catalog


def test_enabled_hosts_are_read_without_executing_inventory(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "inventory.py").write_text(
        "disabled_hosts = {'disabled'}\n_all_hosts = {'@local': {}, 'remote': {}, 'disabled': {}}\n"
        "production = [(name, opts) for name, opts in _all_hosts.items() if name not in disabled_hosts]\n"
        "raise RuntimeError('must not execute')\n", encoding="utf-8",
    )
    assert manager.configured_hosts() == ["@local", "remote"]


def test_multi_host_deployment_validates_every_target(monkeypatch):
    monkeypatch.setattr(manager, "configured_hosts", lambda: ["@local", "remote"])
    calls = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(manager.subprocess, "run", fake_run)
    manager.run_deployment(["@local", "remote", "@local"])
    assert [calls[0][index + 1] for index, arg in enumerate(calls[0]) if arg == "--limit"] == ["[@]local", "[r]emote"]
    assert "--dry" in calls[0]
    for targets in ([], ["@local", "disabled"], ["*"]):
        with pytest.raises(manager.ManagerError):
            manager.run_deployment(targets, apply=True)
    assert len(calls) == 1


def test_settings_batch_preserves_comments_and_rejects_stale_edits(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "available_timezones", lambda: {"UTC", "Europe/Amsterdam"})
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "group_data").mkdir()
    local = tmp_path / "group_data/local.py"
    workstation = tmp_path / "group_data/workstation.py"
    local.write_text("timezone = 'UTC' # keep\nkeyboard = {'layout': 'us', 'model': 'pc105'}\n", encoding="utf-8")
    workstation.write_text("workstation = {'power': {'enabled': False}}\n", encoding="utf-8")
    changes = [
        {"id": "group_data/local.py:timezone", "value": "Europe/Amsterdam", "expected": "UTC", "present": True},
        {"id": "group_data/local.py:keyboard.model", "value": "pc104", "expected": "pc105", "present": True},
        {"id": "group_data/workstation.py:workstation.power.enabled", "value": True, "expected": False, "present": True},
    ]
    assert manager.save_settings(changes)
    assert "# keep" in local.read_text(encoding="utf-8")
    rows = {row["id"]: row for row in manager.setting_catalog()}
    assert rows["group_data/local.py:keyboard.model"]["value"] == "pc104"
    assert rows["group_data/workstation.py:workstation.power.enabled"]["value"] is True
    with pytest.raises(manager.ManagerError, match="externally"):
        manager.save_settings(changes)
    assert not manager.save_settings([])


def test_settings_batch_validates_all_edits_before_writing(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "available_timezones", lambda: {"UTC", "Europe/Amsterdam"})
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "group_data").mkdir()
    local = tmp_path / "group_data/local.py"
    source = "timezone = 'UTC'\n"
    local.write_text(source, encoding="utf-8")
    with pytest.raises(manager.ManagerError, match="Unknown"):
        manager.save_settings([
            {"id": "group_data/local.py:timezone", "value": "Europe/Amsterdam", "expected": "UTC", "present": True},
            {"id": "group_data/local.py:password", "value": "not-allowed", "expected": None, "present": False},
        ])
    assert local.read_text(encoding="utf-8") == source


@pytest.mark.parametrize("kind,value", [("integer", True), ("boolean", 1), ("integer", -1)])
def test_setting_value_rejects_invalid_numeric_types(kind, value):
    spec = {"kind": kind, "default": 0, "choices": [], "label": "Test setting"}
    with pytest.raises(manager.ManagerError, match="Invalid value"):
        manager.setting_value(spec, value)


def test_system_choices_and_lists_preserve_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "available_timezones", lambda: {"UTC", "Europe/Amsterdam"})
    monkeypatch.setattr(manager, "supported_locales", lambda: ["C.UTF-8", "nl_NL.UTF-8"])
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "group_data").mkdir()
    local = tmp_path / "group_data/local.py"
    source = "timezone = 'UTC'\nlocale = 'en_US.UTF-8'\napt_packages = ['git']\nzplug_plugins = ['a, as:\"command\"']\n"
    local.write_text(source, encoding="utf-8")
    rows = {row["id"]: row for row in manager.setting_catalog()}
    assert rows["group_data/local.py:timezone"]["kind"] == "choice"
    assert rows["group_data/local.py:timezone"]["choices"] == ["Europe/Amsterdam", "UTC"]
    assert rows["group_data/local.py:locale"]["choices"] == ["C.UTF-8", "nl_NL.UTF-8", "en_US.UTF-8"]
    assert rows["group_data/local.py:locale"]["value"] == "en_US.UTF-8"
    assert not manager.save_settings([{"id": "group_data/local.py:locale", "expected": "en_US.UTF-8",
                                       "value": "en_US.UTF-8", "present": True}])
    assert rows["group_data/local.py:apt_packages"]["value"] == ["git"]
    assert rows["group_data/local.py:zplug_plugins"]["value"] == ['a, as:"command"']
    edit = {"id": "group_data/local.py:timezone", "expected": "UTC", "present": True}
    with pytest.raises(manager.ManagerError, match="Invalid value"):
        manager.save_settings([dict(edit, value=42)])
    with pytest.raises(manager.ManagerError, match="supported"):
        manager.save_settings([dict(edit, value="Invalid/Timezone")])
    assert local.read_text(encoding="utf-8") == source
    assert manager.save_settings([dict(edit, value="Europe/Amsterdam")])
    assert local.read_text(encoding="utf-8") == source.replace("'UTC'", "'Europe/Amsterdam'")


def test_list_save_preserves_quotes_order_and_unrelated_source(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "group_data").mkdir()
    local = tmp_path / "group_data/local.py"
    local.write_text("zplug_plugins = []  # keep\napt_packages = ['git']\n", encoding="utf-8")
    entries = ['plugin, as:"command"', "another"]
    edit = {"id": "group_data/local.py:zplug_plugins", "value": entries, "expected": [], "present": True}
    assert manager.save_settings([edit])
    rows = {row["id"]: row for row in manager.setting_catalog()}
    assert rows["group_data/local.py:zplug_plugins"]["value"] == entries
    assert "  # keep\napt_packages = ['git']\n" in local.read_text(encoding="utf-8")
    assert not manager.save_settings([dict(edit, expected=entries)])


def test_inventory_targets_discover_groups_without_evaluation(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "inventory.py").write_text(
        "disabled_hosts = {'disabled'}\n"
        "_all_hosts = {'@local': {}, 'remote': {}, 'disabled': {}}\n"
        "workstation = ['@local', 'disabled', '@local']\n"
        "servers = [('remote', {'ssh_port': 22})]\n"
        "production = [(hostname, options) for hostname, options in _all_hosts.items() if hostname not in disabled_hosts]\n"
        "dynamic = discover()\n"
        "raise RuntimeError('must not execute')\n", encoding="utf-8",
    )
    result = manager.inventory_targets()
    assert result["hosts"] == ["@local", "remote"]
    assert result["groups"] == {
        "workstation": ["@local"], "servers": ["remote"], "production": ["@local", "remote"],
    }
    assert any("dynamic" in warning for warning in result["warnings"])


def test_generic_settings_and_inventory(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "host_data"
    data.mkdir()
    target = data / "node.py"
    source = "feature = True # enable feature\ncustom = {'ratio': 1.5, 'items': ['one']}\npassword = 'synthetic-private-61823'\ncomputed = load()\n"
    target.write_text(source, encoding="utf-8")
    (tmp_path / "inventory.py").write_text("servers = ['node', 'other']\nweb = ['node']\n", encoding="utf-8")
    rows = {row["id"]: row for row in manager.setting_catalog()}
    assert set(rows) == {"host_data/node.py:feature", "host_data/node.py:custom.ratio",
                         "host_data/node.py:custom.items", "host_data/node.py:computed"}
    assert rows["host_data/node.py:computed"]["editable"] is False
    assert rows["host_data/node.py:computed"]["value"] is None
    assert "synthetic-private-61823" not in repr(rows)
    assert rows["host_data/node.py:custom.ratio"]["kind"] == "number"
    assert manager.inventory_targets()["groups"]["web"] == ["node"]
    edit = {"id": "host_data/node.py:custom.ratio", "value": 2.5, "expected": 1.5, "present": True}
    assert manager.save_settings([edit])
    assert target.read_text(encoding="utf-8") == source.replace("1.5", "2.5")
    assert not manager.save_settings([dict(edit, expected=2.5)])


def test_project_metadata_is_not_required_or_authoritative(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    data = tmp_path / "group_data"
    data.mkdir()
    (data / "all.py").write_text("mode = 'safe'\npassword = 'synthetic-secret-471'\n", encoding="utf-8")
    (tmp_path / "pyinfra-manager.json").write_text(
        '{"group_data/all.py:mode": {"choices": ["fast"]}}', encoding="utf-8")
    row, = manager.setting_catalog()
    assert row["kind"] == "text"
    assert row["value"] == "safe"
    assert row["choices"] == []
    assert "synthetic-secret-471" not in repr(row)


def test_generic_task_discovery_does_not_import_project_helpers(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "deploy.py").write_text("local.include('setup.py')\n", encoding="utf-8")
    (tmp_path / "setup.py").write_text('"""Setup."""\nraise RuntimeError("never execute")\n', encoding="utf-8")
    helper = tmp_path / "helpers"
    helper.mkdir()
    (helper / "task_selection.py").write_text("raise RuntimeError('never import')\n", encoding="utf-8")
    task, = manager.discover_tasks()
    assert task["path"] == "setup.py"
    assert task["group"] == "Deployment"
    assert not task["selectable"]


def test_inference_context_omits_literal_values_and_comments():
    source = "password = 'synthetic-secret-47182' # synthetic-comment-54829\n"
    context = inference_context(source)
    assert "synthetic-secret-47182" not in context
    assert "synthetic-comment-54829" not in context
    assert "Assign" in context


def test_local_description_disabled(monkeypatch):
    monkeypatch.delenv("PYINFRA_MANAGER_MODEL", raising=False)
    assert manager.local_description("x = 1") == {"status": "disabled", "description": ""}


def test_local_description_caches_without_resending_literals(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.touch()
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(model))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    executable = tmp_path / "llama-server"
    executable.touch()
    monkeypatch.setattr(manager.shutil, "which", lambda name: str(executable) if name == "llama-server" else None)
    calls = []

    def complete(_engine, _model, prompt, tokens, _identity):
        calls.append(prompt)
        assert tokens == 96
        assert "synthetic-secret-76432" not in prompt
        return "Configure a service."

    monkeypatch.setattr(support, "request_completion", complete)
    assert manager.local_description("x = 'synthetic-secret-76432'")["status"] == "generated"
    assert manager.local_description("x = 'synthetic-secret-76432'")["status"] == "cached"
    assert len(calls) == 1
    assert manager.local_description("y = 1")["status"] == "generated"
    assert len(calls) == 2


def test_local_description_missing_model(monkeypatch, tmp_path):
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(tmp_path / "missing.gguf"))
    assert manager.local_description("x = 1")["status"] == "unavailable"



def test_description_catalog_only_changes_missing_presentation_fields(monkeypatch):
    rows = [{"path": "example.py", "description": "", "selectable": False},
            {"path": "documented.py", "description": "Existing documentation", "selectable": True}]
    monkeypatch.setattr(manager, "discover_tasks", lambda: rows)
    # Settings use identifiers, not current values or defaults.
    settings = [{"path": "service.enabled", "kind": "boolean", "description": "", "value": "synthetic-private-43211",
                 "editable": False, "choices": []}]
    monkeypatch.setattr(manager, "setting_catalog", lambda: settings)
    monkeypatch.setattr(manager, "project_analysis", lambda: {"includes": {"deploy.py": []}})
    monkeypatch.setattr(manager, "setting_evidence", lambda *_args: {"service.enabled": [{"task": "deploy", "use": "host.data.service.enabled"}]})

    def fake_description(source, subject="task", cache_only=False):
        assert source == {"path": "service.enabled", "kind": "boolean", "uses": [{"task": "deploy", "use": "host.data.service.enabled"}]}
        assert subject == "configuration setting"
        assert cache_only
        return {"status": "cached", "description": "Enable the service."}

    monkeypatch.setattr(manager, "local_description", fake_description)
    result = manager.description_catalog("settings")
    assert result[0]["description"] == "AI suggestion: Enable the service."
    assert result[0]["value"] == "synthetic-private-43211"
    assert result[0]["editable"] is False
    assert result[0]["choices"] == []


def test_alternative_project_entrypoints(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    (tmp_path / "hosts.py").write_text("web = ['example']\n", encoding="utf-8")
    (tmp_path / "site.py").write_text("pass\n", encoding="utf-8")
    assert manager.project_entrypoints() == {"inventory": "hosts.py", "deployment": "site.py"}
    assert manager.configured_hosts() == ["example"]
    (tmp_path / "deployment.py").write_text("pass\n", encoding="utf-8")
    with pytest.raises(manager.ManagerError, match="ambiguous"):
        manager.project_entrypoints()


def test_project_analysis_reports_entrypoint_nested_dependencies_and_aliases(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", "main.py")
    nested = tmp_path / "nested"
    nested.mkdir()
    (tmp_path / "main.py").write_text(
        "host.data.get('service', {}).get('enabled')\n"
        "host.data['password']\n"
        "host.data.get(dynamic_key)\n"
        "local.include('nested/child.py')\n"
        "local.include(dynamic_path)\n", encoding="utf-8")
    (nested / "child.py").write_text(
        "settings = host.data\n"
        "settings['feature']['enabled']\n"
        "settings = {}\n"
        "settings['unrelated']\n"
        "local.include('./leaf.py')\n", encoding="utf-8")
    (nested / "leaf.py").write_text(
        "host.data.feature.mode\nlocal.include('main.py')\n"
        "local.include('../outside.py')\n", encoding="utf-8")
    result = manager.project_analysis()
    assert result["references"]["service.enabled"] == ["main.py"]
    assert result["references"]["feature.mode"] == ["nested/leaf.py"]
    assert result["inferred_references"]["feature.enabled"] == ["nested/child.py"]
    assert "unrelated" not in repr(result["inferred_references"])
    assert "password" not in result["references"]
    assert "dynamic_key" not in result["references"]
    assert result["includes"] == {
        "main.py": ["nested/child.py"],
        "nested/child.py": ["nested/leaf.py"],
        "nested/leaf.py": ["main.py"],
    }
    assert set(result["warnings"]["main.py"]) == {
        "Computed configuration key", "Dynamic, missing or external include",
    }
    assert result["warnings"]["nested/leaf.py"] == ["Dynamic, missing or external include"]


def test_project_analysis_never_reads_external_symlink(monkeypatch, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("host.data.external_setting\n", encoding="utf-8")
    (root / "link.py").symlink_to(outside)
    (root / "deploy.py").write_text("local.include('link.py')\n", encoding="utf-8")
    monkeypatch.setattr(manager, "ROOT", root)
    monkeypatch.delenv("PYINFRA_MANAGER_DEPLOYMENT", raising=False)
    result = manager.project_analysis()
    assert result["references"] == {}
    assert result["includes"] == {"deploy.py": []}
    assert result["warnings"]["deploy.py"] == ["Dynamic, missing or external include"]


def test_deployment_analysis_does_not_retain_raw_log_lines():
    result = manager.deployment_analysis(
        "changed: 3\n", "Permission denied synthetic-private-97231", 1, True)
    assert result["mode"] == "preview"
    assert result["successful"] is False
    assert result["failure_signals"] == ["authentication"]
    assert result["reported_change_counts"] == [3]
    assert "synthetic-private-97231" not in repr(result)


def test_deployment_analysis_does_not_invent_change_counts():
    result = manager.deployment_analysis("Success\n", "", 0, False)
    assert result["successful"] is True
    assert result["reported_change_counts"] == []
    assert result["failure_signals"] == []


def test_explicit_entrypoints_allow_nested_files_without_executing(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    folder = tmp_path / "custom"
    folder.mkdir()
    (folder / "machines.py").write_text("web = ['node']\n", encoding="utf-8")
    (folder / "operations.py").write_text("raise RuntimeError('never execute')\n", encoding="utf-8")
    monkeypatch.setenv("PYINFRA_MANAGER_INVENTORY", "custom/machines.py")
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", str(folder / "operations.py"))
    assert manager.project_entrypoints() == {
        "inventory": "custom/machines.py", "deployment": "custom/operations.py",
    }
    assert manager.configured_hosts() == ["node"]
    assert manager.discover_tasks() == []
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", "../outside.py")
    with pytest.raises(manager.ManagerError, match="Invalid deployment entrypoint"):
        manager.project_entrypoints()


def test_explicit_entrypoints_reject_external_symlinks(monkeypatch, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("pass\n", encoding="utf-8")
    (project / "link.py").symlink_to(outside)
    monkeypatch.setattr(manager, "ROOT", project)
    monkeypatch.setenv("PYINFRA_MANAGER_INVENTORY", "link.py")
    with pytest.raises(manager.ManagerError, match="Invalid inventory entrypoint"):
        manager.project_entrypoints(("inventory",))


def test_minimal_project_uses_explicit_entrypoints_and_system_pyinfra(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_MANAGER_INVENTORY", "machines.py")
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", "operations.py")
    (tmp_path / "machines.py").write_text("web: list[str] = ['node']\n", encoding="utf-8")
    (tmp_path / "operations.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'example'\n", encoding="utf-8")
    monkeypatch.setattr(manager.shutil, "which", lambda _name: None)
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(manager.subprocess, "run", fake_run)
    assert manager.config_files() == {}
    assert manager.setting_catalog() == []
    assert manager.overview()["hosts"] == ["node"]
    assert manager.overview()["tasks"] == 0
    assert manager.run_deployment("node")["dry_run"]
    command, options = calls[0]
    assert command == ["pyinfra", "machines.py", "operations.py", "--diff", "--limit", "[n]ode", "--dry"]
    assert options["cwd"] == tmp_path
    assert "shell" not in options
    assert not (tmp_path / "group_data").exists()


def test_dynamic_inventory_warns_and_cannot_deploy(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    (tmp_path / "inventory.py").write_text("hosts = discover_hosts()\n", encoding="utf-8")
    targets = manager.inventory_targets()
    assert targets["hosts"] == []
    assert any("dynamic inventory" in warning for warning in targets["warnings"])
    with pytest.raises(manager.ManagerError, match="Unknown inventory host"):
        manager.run_deployment("node")


def test_project_advice_uses_anonymous_graph_and_documentation_topics(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_DEPLOYMENT", raising=False)
    (tmp_path / "deploy.py").write_text(
        "from pyinfra.operations import apt\n"
        "host.data.get('synthetic-private-84291')\n"
        "apt.packages(packages=['synthetic-literal-73492'])\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "# Installation\nConfiguration synthetic-document-32174", encoding="utf-8")
    context = project_advice_context(tmp_path, manager.project_analysis())
    assert context["sampled_nodes"][0]["operation_modules"] == ["apt"]
    assert context["documentation"]["topics"] == ["configuration", "installation"]
    assert context["observed_reference_count"] == 1
    assert "synthetic-" not in repr(context)
    assert str(tmp_path) not in repr(context)


def test_failure_advice_only_sends_allowlisted_classifications(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.touch()
    executable = tmp_path / "llama-server"
    executable.touch()
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(model))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(manager.shutil, "which", lambda name: str(executable) if name == "llama-server" else None)
    calls = []

    def complete(_engine, _model, prompt, tokens, _identity):
        calls.append(prompt)
        assert tokens == 180
        assert "synthetic-private-39124" not in prompt
        return "Check authentication."

    monkeypatch.setattr(support, "request_completion", complete)
    analysis = manager.deployment_analysis("", "Permission denied synthetic-private-39124", 1, True)
    analysis["raw_log"] = "synthetic-private-39124"
    assert manager.failure_advice(analysis)["status"] == "generated"
    assert manager.failure_advice(analysis)["status"] == "cached"
    assert manager.failure_advice(analysis, refresh=True)["status"] == "generated"
    assert len(calls) == 2
    assert manager.failure_advice(dict(analysis, failure_signals=[]))["status"] == "generated"
    with pytest.raises(ValueError, match="failed deployment"):
        manager.failure_advice(dict(analysis, successful=True))
    with pytest.raises(ValueError, match="Invalid deployment"):
        manager.failure_advice(dict(analysis, failure_signals=["synthetic-private-39124"]))


def test_cache_only_is_read_only_and_executable_change_invalidates(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.touch()
    executable = tmp_path / "llama-server"
    executable.touch()
    cache = tmp_path / "cache"
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(model))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setattr(manager.shutil, "which", lambda name: str(executable) if name == "llama-server" else None)

    def complete(*_args):
        return "Configure a service."

    monkeypatch.setattr(support, "request_completion", complete)
    assert manager.model_status() == {"status": "ready"}
    assert manager.local_description("x = 1", cache_only=True)["status"] == "not-cached"
    assert not cache.exists()
    assert manager.local_description("x = 1")["status"] == "generated"
    assert manager.local_description("x = 1")["status"] == "cached"
    executable.write_text("changed", encoding="utf-8")
    assert manager.local_description("x = 1", cache_only=True)["status"] == "not-cached"


def test_nested_inventory_data_and_readonly_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_MANAGER_INVENTORY", "inventories/prod.py")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    inventory = tmp_path / "inventories"
    data = inventory / "group_data"
    data.mkdir(parents=True)
    (inventory / "prod.py").write_text("web = ['node']\n", encoding="utf-8")
    target = data / "web.py"
    source = (
        "feature: bool = True\n"
        "timezone = 'application-specific'\n"
        "computed = load('synthetic-computed-23571')\n"
        "ambiguous = 1\nambiguous = 2\n"
        "mapping = {'x': 1}\nmapping['x'] = 3\n"
        "conditional = False\nif condition:\n    conditional = True\n"
        "password = 'synthetic-private-42951'\n"
    )
    target.write_text(source, encoding="utf-8")
    scope = "inventories/group_data/web.py"
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert set(rows) == {"feature", "timezone", "computed", "ambiguous", "mapping", "conditional"}
    assert rows["feature"]["editable"] is True
    assert rows["timezone"]["kind"] == "text"
    assert rows["timezone"]["value"] == "application-specific"
    assert not rows["timezone"]["choices"]
    for name in ("computed", "ambiguous", "mapping", "conditional"):
        assert rows[name]["editable"] is False
        assert rows[name]["value"] is None
        with pytest.raises(manager.ManagerError, match="Unknown"):
            manager.save_settings([{"id": f"{scope}:{name}", "value": None,
                                    "expected": None, "present": True}])
    assert "synthetic-" not in repr(rows)
    assert target.read_text(encoding="utf-8") == source
    edit = {"id": f"{scope}:feature", "value": False, "expected": True, "present": True}
    assert manager.save_settings([edit])
    assert target.read_text(encoding="utf-8") == source.replace("feature: bool = True", "feature: bool = False")
    assert not manager.save_settings([dict(edit, expected=False)])


def test_opening_one_configuration_does_not_initialize_other_files(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    data = tmp_path / "group_data"
    data.mkdir()
    for name in ("one", "two"):
        (data / f"{name}.py.example").write_text("feature = True\n", encoding="utf-8")
    assert set(manager.ensure_config_files("group_data/one.py")) == {"group_data/one.py"}
    assert (data / "one.py").is_file()
    assert not (data / "two.py").exists()
    assert (data / "one.py").stat().st_mode & 0o777 == 0o600
    before = (data / "one.py").stat().st_mtime_ns
    manager.ensure_config_files("group_data/one.py")
    assert (data / "one.py").stat().st_mtime_ns == before
    assert not (data / "two.py").exists()


def test_generic_catalog_follows_relative_and_nested_includes_without_selectability(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", "operations/main.py")
    folder = tmp_path / "operations"
    folder.mkdir()
    (folder / "main.py").write_text("local.include('./child.py')\n", encoding="utf-8")
    (folder / "child.py").write_text("local.include('./leaf.py')\n", encoding="utf-8")
    (folder / "leaf.py").write_text("host.data.enabled\n", encoding="utf-8")
    tasks = {row["path"]: row for row in manager.discover_tasks()}
    assert set(tasks) == {"operations/child.py", "operations/leaf.py"}
    assert tasks["operations/child.py"]["included_by_default"] is True
    assert tasks["operations/leaf.py"]["included_by_default"] is False
    assert not any(row["selectable"] for row in tasks.values())


def test_description_generation_reports_timeout_without_claiming_success(monkeypatch):
    rows = [{"path": "service.enabled", "kind": "boolean", "description": "", "editable": False}]
    monkeypatch.setattr(manager, "setting_catalog", lambda: rows)
    monkeypatch.setattr(manager, "project_analysis", lambda: {"includes": {"deploy.py": []}})
    monkeypatch.setattr(manager, "setting_evidence", lambda *_args: {"service.enabled": [{"task": "deploy", "use": "host.data.service.enabled"}]})

    def fake_description(_source, subject="task", cache_only=False):
        assert subject == "configuration setting"
        return {"status": "not-cached" if cache_only else "timeout", "description": ""}

    monkeypatch.setattr(manager, "local_description", fake_description)
    assert manager.description_catalog("settings", cache_only=False, report_status=True) == {
        "description_catalog": True, "status": "timeout",
        "generated": 0, "cached": 0, "failed": 1, "skipped": 0,
    }
    assert rows[0]["description"] == ""


def test_generic_inventory_excludes_literal_disabled_hosts(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    inventory = tmp_path / "inventory.py"
    inventory.write_text("web = ['one', 'two']\ndisabled_hosts = {'two'}\n", encoding="utf-8")
    assert manager.inventory_targets()["hosts"] == ["one"]
    assert manager.inventory_targets()["groups"] == {"web": ["one"]}
    inventory.write_text("web = ['one']\ndisabled_hosts = lookup()\n", encoding="utf-8")
    targets = manager.inventory_targets()
    assert targets["hosts"] == []
    assert any("Cannot verify disabled hosts" in warning for warning in targets["warnings"])


def test_exact_host_limits_do_not_expand_same_named_inventory_groups(tmp_path):
    """Exercise pyinfra's real group-first limit resolver without connecting."""
    from pyinfra.api import Inventory  # pylint: disable=import-outside-toplevel
    from pyinfra_cli.cli import _apply_inventory_limit  # pylint: disable=import-outside-toplevel

    inventory = Inventory((["web", "other", "third"], {}), web=(["web", "third"], {}))
    arguments = manager.exact_host_limits(tmp_path, "inventory.py", ["web", "other", "web"])
    patterns = arguments[1::2]
    selected = _apply_inventory_limit(inventory, patterns)
    assert {host.name for host in selected} == {"web", "other"}


def test_exact_host_limits_avoid_file_based_group_collisions(tmp_path):
    folder = tmp_path / "group_data"
    folder.mkdir()
    (folder / "[n]ode.py").touch()
    assert manager.exact_host_limits(tmp_path, "inventory.py", ["node"]) == ["--limit", "n[o]de"]
    for name in ("n[o]de", "no[d]e", "nod[e]"):
        (folder / f"{name}.py").touch()
    with pytest.raises(ValueError, match="unambiguous"):
        manager.exact_host_limits(tmp_path, "inventory.py", ["node"])


def test_real_pyinfra_preview_and_apply_only_touch_disposable_target(monkeypatch, tmp_path):
    """Use the installed pyinfra CLI, no remote connections or real inventory."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.setenv("PYINFRA_MANAGER_INVENTORY", "machines.py")
    monkeypatch.setenv("PYINFRA_MANAGER_DEPLOYMENT", "operations.py")
    for name in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        directory = tmp_path / name.lower()
        directory.mkdir()
        monkeypatch.setenv(name, str(directory))
    marker = tmp_path / "deployment-marker"
    (tmp_path / "machines.py").write_text("web = ['@local']\n", encoding="utf-8")
    (tmp_path / "operations.py").write_text(
        f"from pyinfra.operations import files\nfiles.file(path={str(marker)!r})\n",
        encoding="utf-8",
    )
    result = manager.run_deployment("@local")
    assert result["returncode"] == 0
    assert result["dry_run"] is True
    assert not marker.exists()
    result = manager.run_deployment("@local", apply=True)
    assert result["returncode"] == 0
    assert result["dry_run"] is False
    assert marker.is_file()
    before = marker.stat().st_mtime_ns
    result = manager.run_deployment("@local", apply=True)
    assert result["returncode"] == 0
    assert marker.stat().st_mtime_ns == before


def test_complex_workstation_values_are_readonly_and_safe_lists_remain_editable(monkeypatch, tmp_path):
    """Raw RON and multiline strings must never become truncated single-line inputs."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "workstation.py"
    source = (
        "workstation = {\n"
        "    'cosmic': {\n"
        "        'input': {'default': '(\\n    speed: 0.5,\\n)'},\n"
        "        'shortcuts': {'ron': '{\\n    key: action,\\n}'},\n"
        "        'workspaces': {'ron': '(mode: Global)'},\n"
        "        'panel': {'applets': ['one', 'two'], 'position': 'top'},\n"
        "    },\n"
        "    'mixed': ['one', 2],\n"
        "    'multiline_items': ['one\\ntwo'],\n"
        "    'duplicate_items': ['one', 'one'],\n"
        "    'spaced_items': [' one '],\n"
        "    'empty_item': [''],\n"
        "    'empty_list': [],\n"
        "    'text': 'first\\nsecond',\n"
        "    'mapping': {'enabled': True},\n"
        "    'commented': ['one',  # preserve\n                  'two'],\n"
        "}\n"
    )
    target.write_text(source, encoding="utf-8")
    rows = {row["path"]: row for row in manager.setting_catalog()}
    readonly = (
        "cosmic.input.default", "cosmic.shortcuts.ron", "cosmic.workspaces.ron",
        "multiline_items", "text", "commented",
    )
    for name in readonly:
        row = rows[f"workstation.{name}"]
        assert row["kind"] == "readonly"
        assert row["editable"] is False
        assert row["value"] is None
        with pytest.raises(manager.ManagerError, match="Unknown"):
            manager.save_settings([{"id": row["id"], "value": "(", "expected": None, "present": True}])
    for name, value in (("mixed", ["one", 2]), ("duplicate_items", ["one", "one"]),
                        ("spaced_items", [" one "]), ("empty_item", [""])):
        row = rows[f"workstation.{name}"]
        assert row["kind"] == "json" and row["editable"]
        assert row["value"] == value
    for name in ("cosmic.panel.applets", "empty_list"):
        row = rows[f"workstation.{name}"]
        assert row["kind"] == "list"
        assert row["editable"] is True
    assert rows["workstation.mapping.enabled"]["value"] is True
    row = rows["workstation.cosmic.panel.position"]
    with pytest.raises(manager.ManagerError, match="Invalid value"):
        manager.save_settings([{"id": row["id"], "value": "{", "expected": "top", "present": True}])
    assert target.read_text(encoding="utf-8") == source
    row = rows["workstation.cosmic.panel.applets"]
    edit = {"id": row["id"], "value": ["one", "three"], "expected": ["one", "two"], "present": True}
    assert manager.save_settings([edit])
    assert target.read_text(encoding="utf-8") == source.replace("['one', 'two']", "['one', 'three']")
    assert not manager.save_settings([dict(edit, expected=["one", "three"])])


def test_ai_setup_preferences_are_explicit_and_idempotent(monkeypatch, tmp_path):
    """Save only local AI preferences and respect explicit environment overrides."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("PYINFRA_MANAGER_MODEL", raising=False)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"synthetic")
    engine = tmp_path / "llama-server"
    engine.touch(mode=0o700)
    monkeypatch.setattr(support.shutil, "which", lambda name: str(engine) if name == "llama-server" else None)
    assert support.model_status()["status"] == "disabled"
    assert support.save_ai_preferences(str(model))["changed"]
    assert not support.save_ai_preferences(str(model))["changed"]
    assert support.model_status()["status"] == "ready"
    assert support.ai_preferences_path().stat().st_mode & 0o777 == 0o600
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", "")
    assert support.model_status()["status"] == "disabled"
    with pytest.raises(ValueError):
        support.save_ai_preferences(str(model))
    monkeypatch.delenv("PYINFRA_MANAGER_MODEL")
    assert support.save_ai_preferences("")["changed"]
    assert support.model_status()["status"] == "disabled"


def test_server_command_prefers_standalone_and_supports_unified(monkeypatch, tmp_path):
    """Use only the server interface, never the interactive CLI."""
    unified = tmp_path / "llama"
    standalone = tmp_path / "llama-server"
    unified.touch(mode=0o700)
    standalone.touch(mode=0o700)
    paths = {"llama": str(unified), "llama-server": str(standalone), "llama-cli": str(standalone)}
    monkeypatch.setattr(support.shutil, "which", paths.get)
    assert support.llama_command() == (str(standalone),)
    assert support.ai_setup_status()["engine"]
    del paths["llama-server"]
    assert support.llama_command() == (str(unified), "server")
    del paths["llama"]
    assert not support.llama_command()
    assert not support.ai_setup_status()["engine"]


def test_model_download_verifies_checksum_and_reuses_file(monkeypatch, tmp_path):
    """Download only verified bytes, and never replace an existing model."""
    import hashlib  # pylint: disable=import-outside-toplevel
    import io  # pylint: disable=import-outside-toplevel
    import json  # pylint: disable=import-outside-toplevel
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(support, "model_download_status", lambda: {"download_ready": True})
    payload = b"GGUF synthetic test bytes"
    metadata = [{"path": support.MODEL_FILENAME, "size": len(payload),
                 "lfs": {"oid": hashlib.sha256(payload).hexdigest()}}]
    calls = []
    def fetch(url, timeout):
        calls.append(url)
        assert timeout == 30
        if "/api/models/" in url:
            return io.BytesIO(json.dumps(metadata).encode())
        assert url.endswith("/resolve/main/" + support.MODEL_FILENAME)
        return io.BytesIO(payload)
    monkeypatch.setattr(support.urllib.request, "urlopen", fetch)
    result = support.download_model()
    target = Path(result["model"])
    assert target.read_bytes() == payload
    assert result["status"] == "downloaded"
    assert support.download_model()["status"] == "existing"
    assert len(calls) == 3
    target.write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="Existing model differs"):
        support.download_model()
    assert target.read_bytes() == b"unexpected"


@pytest.mark.parametrize("contents,expected", [
    ("MemFree: 2097152 kB\nMemAvailable: 17825792 kB\n", 17 * 1024**3),
    ("MemAvailable: 0 kB\n", 0),
    ("MemFree: 2097152 kB\n", 2 * 1024**3),
    ("MemAvailable: invalid kB\n", 2 * 1024**3),
])
def test_available_memory_uses_reclaimable_pages(monkeypatch, tmp_path, contents, expected):
    """Use MemAvailable rather than MemFree, including a real zero estimate."""
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(contents, encoding="ascii")
    values = {"SC_AVPHYS_PAGES": 524288, "SC_PAGE_SIZE": 4096}
    monkeypatch.setattr(support.os, "sysconf", values.__getitem__)
    assert support.available_memory(meminfo) == expected


def test_model_download_uses_available_memory(monkeypatch, tmp_path):
    """Permit a download when reclaimable memory satisfies the threshold."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(support, "available_memory", lambda: 17 * 1024**3)
    usage = support.shutil._ntuple_diskusage(40 * 1024**3, 10 * 1024**3, 30 * 1024**3)  # pylint: disable=protected-access
    monkeypatch.setattr(support.shutil, "disk_usage", lambda _path: usage)
    status = support.model_download_status()
    assert status["download_ready"]
    assert status["download_ram_gib"] == 17
    monkeypatch.setattr(support, "available_memory", lambda: 2 * 1024**3)
    assert not support.model_download_status()["download_ready"]


def test_dynamic_mapping_and_json_editor_round_trip(monkeypatch, tmp_path):
    """Dotted keys are data, not paths; types, comments and other source survive."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "node.py"
    source = (
        "hostnames = {\n"
        "    # Optional hosts\n"
        "    '192.0.2.1': ['old'],  # retain comment\n"
        "    '2001:db8::1': ['ipv6'],\n"
        "}\n"
        "sysctl = {\n    'vm.swappiness': 10, # tune\n"
        "    'net.ipv4.tcp_rmem': [1, 2, 3],\n}\n"
        "empty = {\n    # example\n}\n"
        "mixed = [{'name': 'job', 'enabled': False}]\n"
        "other = 'unchanged'\n"
    )
    target.write_text(source, encoding="utf-8")
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert rows["hostnames"]["kind"] == rows["sysctl"]["kind"] == "mapping"
    assert rows["empty"]["kind"] == rows["mixed"]["kind"] == "json"
    assert "sysctl.vm.swappiness" not in rows
    desired = {
        "hostnames": {"192.0.2.1": ["new"], "198.51.100.1": ["added"], "2001:db8::1": []},
        "sysctl": {"vm.swappiness": 20, "net.ipv4.tcp_rmem": [4, 5, 6]},
        "empty": {"new.entry": {"enabled": True}},
        "mixed": [{"name": "job", "enabled": True}],
    }
    edits = [{"id": rows[path]["id"], "expected": rows[path]["value"], "present": True,
              "value": json.dumps(value)} for path, value in desired.items()]
    assert manager.save_settings(edits)
    updated = target.read_text(encoding="utf-8")
    for comment in ("# Optional hosts", "# retain comment", "# tune", "# example"):
        assert comment in updated
    assert "other = 'unchanged'" in updated
    assert "# Optional hosts\n    '192.0.2.1'" in updated
    actual = {row["path"]: row["value"] for row in manager.setting_catalog()}
    for path, value in desired.items():
        assert actual[path] == value
    assert not manager.save_settings([dict(edit, expected=desired[path])
                                      for edit, path in zip(edits, desired)])
    assert target.read_text(encoding="utf-8") == updated
    assert manager.save_settings([{"id": rows["hostnames"]["id"], "expected": desired["hostnames"],
                                   "present": True, "value": {"192.0.2.1": ["new"]}}])
    assert "# retain comment" in target.read_text(encoding="utf-8")


def test_structured_editor_rejects_duplicate_keys_and_unsafe_values(monkeypatch, tmp_path):
    """JSON must not bypass schema, credential or stale-edit protection."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "node.py"
    source = ("sysctl = {'vm.swappiness': 10}\n"
              "unsafe = {'a.b': {'password': 'synthetic-private-48293'}}\n"
              "duplicate = {'a.b': 1, 'a.b': 2}\n")
    target.write_text(source, encoding="utf-8")
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert rows["unsafe"]["value"] is None and not rows["unsafe"]["editable"]
    assert rows["duplicate"]["value"] is None and not rows["duplicate"]["editable"]
    assert "synthetic-private-48293" not in repr(rows)
    row = rows["sysctl"]
    edit = {"id": row["id"], "expected": row["value"], "present": True}
    for value in ('{"vm.swappiness": 1, "vm.swappiness": 2}', '{"vm.swappiness": true}',
                  '{"secret.token": "x"}', '{"vm.swappiness": []}', '{"vm.swappiness": NaN}'):
        with pytest.raises(manager.ManagerError, match="Invalid"):
            manager.save_settings([dict(edit, value=value)])
    with pytest.raises(manager.ManagerError, match="externally"):
        manager.save_settings([dict(edit, expected={"vm.swappiness": 11}, value={"vm.swappiness": 20})])
    assert target.read_text(encoding="utf-8") == source
    assert not (tmp_path / "state").exists()


def test_structured_mapping_append_preserves_entry_comments_and_removes_last_key(monkeypatch, tmp_path):
    """Preserve comments, key order and valid Python even without trailing commas."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "node.py"
    source = "sysctl = {\n    'vm.swappiness': 10  # old comment\n}\n"
    target.write_text(source, encoding="utf-8")
    row = next(row for row in manager.setting_catalog() if row["path"] == "sysctl")
    edit = {"id": row["id"], "expected": row["value"], "present": True}
    value = {"vm.swappiness": 10, "net.ipv4.ip_forward": 1}
    assert manager.save_settings([dict(edit, value=value)])
    assert "'vm.swappiness': 10,  # old comment" in target.read_text(encoding="utf-8")
    assert manager.save_settings([dict(edit, expected=value, value={"vm.swappiness": 10})])
    assert next(row for row in manager.setting_catalog() if row["path"] == "sysctl")["value"] == {"vm.swappiness": 10}
