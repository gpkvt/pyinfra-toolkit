"""Verify that setting suggestions are grounded in actual task usage."""
import ast
from pathlib import Path
import shutil

import pytest

import manager
from manager_grounding import optional_example_comments, setting_context, setting_evidence
import manager_support as support


@pytest.fixture(name="project")
def project_fixture(monkeypatch, tmp_path):
    """Use only disposable inventory and task files."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    for variable in ("PYINFRA_MANAGER_INVENTORY", "PYINFRA_MANAGER_DEPLOYMENT"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", "")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    data = tmp_path / "group_data"
    data.mkdir()
    (tmp_path / "deploy.py").write_text("local.include('operations.py')\n", encoding="utf-8")
    return tmp_path


def test_proton_example_comments_are_authoritative_not_ai(monkeypatch, project):
    """The actual toolkit example documents optional Proton application switches."""
    repository = Path(__file__).resolve().parents[1]
    example = project / "group_data/node.py.example"
    shutil.copyfile(repository / "group_data/@local.py.example", example)
    shutil.copyfile(repository / "tasks/proton.py", project / "operations.py")
    target = project / "group_data/node.py"
    source = "proton = {'pass': True, 'mail': False, 'vpn': True, 'bridge': True, 'flatpak': False, 'drive_cli': True}\n"
    target.write_text(source, encoding="utf-8")

    def unexpected(*_args, **_kwargs):
        pytest.fail("documented Proton switches must not use AI")

    monkeypatch.setattr(manager, "local_description", unexpected)
    rows = {row["path"]: row for row in manager.description_catalog("settings")}
    assert rows["proton.pass"]["description"] == "Install Proton Pass; defaults to True."
    assert rows["proton.pass"]["kind"] == "boolean"
    assert rows["proton.mail"]["description"].startswith("Install Proton Mail;")
    assert rows["proton.vpn"]["description"].startswith("Install Proton VPN;")
    assert rows["proton.bridge"]["description"].startswith("Install Proton Mail Bridge;")
    assert "Flathub" in rows["proton.flatpak"]["description"]
    assert rows["proton.drive_cli"]["description"].startswith("Install Proton Drive CLI;")
    assert "proton.drive_cli_version" not in rows
    assert target.read_text(encoding="utf-8") == source


def test_proton_task_evidence_contains_actual_guard_and_operation(project):
    """Consecutive get() calls must retain the Proton mapping alias."""
    repository = Path(__file__).resolve().parents[1]
    shutil.copyfile(repository / "tasks/proton.py", project / "operations.py")
    keys = {"proton.pass", "proton.mail", "proton.vpn", "proton.bridge"}
    uses = setting_evidence(project, ["operations.py"], keys)
    for name in ("pass", "mail", "vpn", "bridge"):
        snippets = [item["use"] for item in uses[f"proton.{name}"]]
        assert any(f"install_{name} =" in line for line in snippets)
        assert any(f"if install_{name}:" in line for line in snippets)
    assert any("flatpak_apps.append" in item["use"] for item in uses["proton.pass"])
    assert all("me.proton.Pass" not in item["use"] for item in uses["proton.pass"])
    assert any("Application ID: me.proton.Pass" in item.get("facts", []) for item in uses["proton.pass"])
    assert any("Task fallback: True" in item.get("facts", []) for item in uses["proton.pass"])


def test_no_name_only_suggestions_and_no_private_values_in_prompt(monkeypatch, project):
    """Only reachable exact usages, editor types and redacted syntax reach inference."""
    target = project / "group_data/node.py"
    source = "app = {'pass': True, 'unreferenced': False, 'label': 'synthetic-private-inventory-731'}\n"
    target.write_text(source, encoding="utf-8")
    task = project / "operations.py"
    task.write_text(
        "config = host.data.get('app', {})\n"
        "install_pass = config.get('pass', True)\n"
        "label = config.get('label', 'synthetic-private-default-731')\n"
        "if install_pass:\n"
        "    flatpak.install(app='synthetic-private-task-731')\n"
        "if label:\n"
        "    service.configure(label)\n"
        "config = {}\n"
        "not_a_setting = config.get('unreferenced')\n"
        "other = secrets.get('unreferenced')\n",
        encoding="utf-8")
    (project / "unreachable.py").write_text("host.data.app.unreferenced\n", encoding="utf-8")
    (project / "secrets.json").write_text('{"value":"synthetic-private-vault-731"}', encoding="utf-8")
    monkeypatch.setattr(support, "model_status", lambda: {"status": "ready"})
    prompts = []

    def advice(prompt, options=None, **_kwargs):
        assert options.cache_only
        prompts.append(prompt)
        return {"status": "cached", "description": "Configure the feature."}

    monkeypatch.setattr(support, "local_advice", advice)
    rows = {row["path"]: row for row in manager.description_catalog("settings")}
    assert rows["app.unreferenced"]["description"] == ""
    assert len(prompts) == 2
    switch = next(prompt for prompt in prompts if '"app.pass"' in prompt)
    assert '"kind": "boolean"' in switch
    assert "if install_pass:" in switch and "flatpak.install" in switch
    label = next(prompt for prompt in prompts if '"app.label"' in prompt)
    assert '"kind": "text"' in label
    assert "service.configure" in label
    assert "synthetic-private-" not in repr(prompts)
    assert target.read_text(encoding="utf-8") == source


def test_task_change_invalidates_evidence_and_unreferenced_setting_is_skipped(monkeypatch, project):
    """Old name-only and different-task cache entries cannot describe current behavior."""
    (project / "group_data/node.py").write_text("enabled = True\n", encoding="utf-8")
    task = project / "operations.py"
    task.write_text("if host.data.enabled:\n    install_package()\n", encoding="utf-8")
    monkeypatch.setattr(support, "model_status", lambda: {"status": "ready"})
    cache = {}

    def advice(prompt, options=None, **_kwargs):
        cache_only = options.cache_only
        if prompt in cache:
            return {"status": "cached", "description": cache[prompt]}
        if cache_only:
            return {"status": "not-cached", "description": ""}
        cache[prompt] = "Install package." if "install_package" in prompt else "Restart service."
        return {"status": "generated", "description": cache[prompt]}

    monkeypatch.setattr(support, "local_advice", advice)
    assert manager.description_catalog("settings", cache_only=False, report_status=True)["generated"] == 1
    assert manager.description_catalog("settings")[0]["description"] == "AI suggestion: Install package."
    task.write_text("if host.data.enabled:\n    restart_service()\n", encoding="utf-8")
    assert manager.description_catalog("settings")[0]["description"] == ""
    assert manager.description_catalog("settings", cache_only=False, report_status=True)["generated"] == 1
    assert manager.description_catalog("settings")[0]["description"] == "AI suggestion: Restart service."
    task.write_text("other = True\n", encoding="utf-8")
    result = manager.description_catalog("settings", cache_only=False, report_status=True)
    assert result["skipped"] == 1 and result["generated"] == 0
    assert result["status"] == "insufficient-evidence"
    assert manager.description_catalog("settings")[0]["description"] == ""
    assert len(cache) == 2


def test_example_comment_scope_and_type_mismatch(project):
    """Commented defaults cannot add settings or describe a mismatched type."""
    example = project / "group_data/node.py.example"
    example.write_text(
        "feature = {\n"
        "    # 'mode': False,  # Boolean switch.\n"
        "    # 'optional': True,  # Optional setting.\n"
        "    # 'ambiguous': False,  # First.\n"
        "    # 'ambiguous': True,  # Second.\n"
        "    # 'unused': {\n"
        "    #     'nested': True,  # Nested example.\n"
        "    # },\n"
        "    'existing': True,  # Existing.\n"
        "}\n", encoding="utf-8")
    current = project / "group_data/node.py"
    current.write_text("feature = {'mode': 'custom', 'ambiguous': True}\n", encoding="utf-8")
    comments = optional_example_comments(example, ast.parse(example.read_text(encoding="utf-8")))
    assert comments["feature.optional"] == ("boolean", "Optional setting.")
    assert "feature.nested" not in comments and "feature.ambiguous" not in comments
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert set(rows) == {"feature.mode", "feature.ambiguous"}
    assert not any(row["description"] for row in rows.values())


def test_unproven_purpose_is_not_displayed(monkeypatch, project):
    """A model abstention is not an AI description or an engine failure."""
    (project / "group_data/node.py").write_text("enabled = True\n", encoding="utf-8")
    (project / "operations.py").write_text("host.data.enabled\n", encoding="utf-8")
    monkeypatch.setattr(support, "model_status", lambda: {"status": "ready"})
    monkeypatch.setattr(support, "local_advice", lambda *_args, **_kwargs: {"status": "cached", "description": "UNKNOWN"})
    assert manager.description_catalog("settings")[0]["description"] == ""
    result = manager.description_catalog("settings", cache_only=False, report_status=True)
    assert result["status"] == "insufficient-evidence" and result["skipped"] == 1
    assert result["failed"] == 0
    assert support.local_description("enabled", subject="configuration setting")["status"] == "no-evidence"
    evidence = setting_evidence(project, ["operations.py"], {"enabled"})
    context = setting_context({"path": "enabled", "kind": "boolean"}, evidence["enabled"])
    assert support.local_description(context, subject="configuration setting")["status"] == "insufficient-evidence"


def test_apt_repository_fields_follow_mapping_entries_and_local_helpers(project):
    """Real APT task reads dynamically named repository fields and signing keys."""
    repository = Path(__file__).resolve().parents[1]
    shutil.copyfile(repository / "tasks/apt.py", project / "operations.py")
    # The task now uses a shared pure repository renderer. Keep its explicit
    # local imports reachable in the disposable grounding fixture.
    (project / "helpers").mkdir()
    shutil.copyfile(repository / "helpers/apt_repository.py", project / "helpers/apt_repository.py")
    fields = ("enabled", "repository.url", "repository.distribution", "repository.components",
              "repository.architectures", "repository.types", "key.path", "key.url", "key.keyid")
    keys = {f"apt_sources.custom.{field}" for field in fields}
    keys.add("apt_sources.custom.unused")
    uses = setting_evidence(project, ["operations.py"], keys)
    for field in fields:
        assert uses[f"apt_sources.custom.{field}"], field
    assert not uses["apt_sources.custom.unused"]
    assert any(item["reference"] == "apt_sources.*.repository.url"
               for item in uses["apt_sources.custom.repository.url"])
    assert "https://" not in repr(uses)


def test_loop_patterns_match_exact_fields_and_do_not_escape_scope(project):
    """A mapping entry is not evidence for every arbitrary child or unrelated key."""
    (project / "operations.py").write_text(
        "def configure(entry):\n"
        "    if entry.get('enabled'):\n"
        "        configure_service(entry['port'])\n"
        "def nested(entry):\n"
        "    configure(entry)\n"
        "for name, entry in host.data.get('services', {}).items():\n"
        "    nested(entry)\n"
        "    for option in entry.get('options', {}).values():\n"
        "        apply_option(option['value'])\n"
        "entry = {}\n"
        "entry.get('unrelated')\n"
        "for entry in secrets.values():\n"
        "    configure(entry)\n",
        encoding="utf-8")
    keys = {"services.one.enabled", "services.two.port", "services.one.options.x.value",
            "services.one.unrelated", "services.one.options.value", "other.one.enabled"}
    uses = setting_evidence(project, ["operations.py"], keys)
    assert any("configure_service" in item["use"] for item in uses["services.two.port"])
    assert any("if " in item["use"] for item in uses["services.one.enabled"])
    assert any("apply_option" in item["use"] for item in uses["services.one.options.x.value"])
    for key in ("services.one.unrelated", "services.one.options.value", "other.one.enabled"):
        assert not uses[key]


def test_singleton_mapping_fallback_is_traced_without_treating_mapping_keys_as_values(project):
    """Follow explicit list fallback, but do not assume normal mapping iteration yields values."""
    (project / "operations.py").write_text(
        "def configure(entry):\n"
        "    configure_service(entry['port'])\n"
        "config = host.data.get('app', {})\n"
        "entries = config.get('entries', [config['entry']] if 'entry' in config else [])\n"
        "for entry in entries:\n"
        "    configure(entry)\n"
        "for entry in config.get('other', {}):\n"
        "    configure(entry)\n"
        "entries = []\n"
        "for entry in entries:\n"
        "    configure_service(entry['unrelated'])\n",
        encoding="utf-8")
    keys = {"app.entry.port", "app.other.any.port", "app.entry.unrelated"}
    uses = setting_evidence(project, ["operations.py"], keys)
    assert any("configure_service" in item["use"] for item in uses["app.entry.port"])
    assert not uses["app.other.any.port"]
    assert not uses["app.entry.unrelated"]


def test_shadowed_helper_names_are_not_followed(project):
    """Do not resolve calls through potentially rebound local helper names."""
    (project / "operations.py").write_text(
        "def configure(entry):\n"
        "    configure_service(entry['port'])\n"
        "def run():\n"
        "    configure = unrelated_callback\n"
        "    for entry in host.data.get('services', {}).values():\n"
        "        configure(entry)\n"
        "run()\n",
        encoding="utf-8")
    assert not setting_evidence(project, ["operations.py"], {"services.one.port"})["services.one.port"]


def test_readonly_mapping_can_have_a_grounded_description_without_becoming_editable(monkeypatch, project):
    """A read-only editor warning is not a description of the setting's purpose."""
    target = project / "group_data/node.py"
    source = "apt_sources = build_sources()\nunused = build_sources()\n"
    target.write_text(source, encoding="utf-8")
    repository = Path(__file__).resolve().parents[1]
    shutil.copyfile(repository / "tasks/apt.py", project / "operations.py")

    def describe(context, subject, cache_only=True):
        assert subject == "configuration setting"
        assert cache_only and context["path"] == "apt_sources"
        assert any("apt_sources" in item["use"] for item in context["uses"])
        return {"status": "cached", "description": "Configure third-party APT repositories."}

    monkeypatch.setattr(manager, "local_description", describe)
    rows = {row["path"]: row for row in manager.description_catalog("settings")}
    row = rows["apt_sources"]
    assert row["description"].startswith("AI suggestion: Configure third-party APT repositories.")
    assert row["readonly_reason"] in row["description"]
    assert not row["editable"] and row["value"] is None
    assert rows["unused"]["description"] == rows["unused"]["readonly_reason"]
    assert target.read_text(encoding="utf-8") == source


def test_mapping_values_used_directly_remain_valid_evidence(project):
    """Dynamic entries may themselves be scalar values if directly consumed."""
    (project / "operations.py").write_text(
        "for label in host.data.get('labels', {}).values():\n"
        "    install_label(label)\n",
        encoding="utf-8")
    keys = {"labels.first", "labels.second", "labels.first.unrelated"}
    uses = setting_evidence(project, ["operations.py"], keys)
    for key in ("labels.first", "labels.second"):
        assert any("install_label" in item["use"] for item in uses[key])
    assert not uses["labels.first.unrelated"]
