"""Evidence retrieval tests; no real inference or private project data."""
import ast
from pathlib import Path

from manager_grounding import setting_context, setting_evidence
from manager_knowledge import DocumentationIndex, semantic_facts, task_docstring


def test_relevant_docs_require_code_evidence_and_exclude_private_examples(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text(
        "# Feature\n"
        "- \x60app.enabled\x60: Enable the application.\n"
        "- \x60app.other\x60: Unrelated option.\n"
        "- \x60app.enabled\x60: password synthetic-private-doc-4567\n"
        "\x60\x60\x60python\napp.enabled = 'synthetic-private-code-4567'\n\x60\x60\x60\n"
        "- \x60other.enabled\x60: Enable another application.\n", encoding="utf-8")
    (docs / "secrets.md").write_text("app.enabled synthetic-private-vault-4567\n", encoding="utf-8")
    (tmp_path / "operations.py").write_text("if host.data.app.enabled:\n    install_app()\n", encoding="utf-8")
    evidence = setting_evidence(tmp_path, ["operations.py"], {"app.enabled", "app.other"})
    index = DocumentationIndex(tmp_path)
    context = setting_context({"path": "app.enabled", "kind": "boolean"}, evidence["app.enabled"], index)
    assert context["documentation"][0]["text"].endswith("Enable the application.")
    assert context["documentation"][0]["source"] == "docs/guide.md"
    assert "synthetic-private-" not in repr(context)
    assert index.relevant("app.other", evidence["app.other"]) == []
    assert index.relevant("app.enabled", []) == []
    (docs / "guide.md").write_text("- \x60app.enabled\x60: Changed documentation.\n", encoding="utf-8")
    updated = setting_context({"path": "app.enabled", "kind": "boolean"}, evidence["app.enabled"], DocumentationIndex(tmp_path))
    assert updated != context
    (docs / "guide.md").unlink()
    assert "documentation" not in setting_context({"path": "app.enabled", "kind": "boolean"}, evidence["app.enabled"], DocumentationIndex(tmp_path))


def test_semantic_facts_preserve_operation_context_not_arbitrary_literals():
    tree = ast.parse(
        "if host.data.get('enabled', True):\n"
        "    apt.packages(name='Install Example', packages=['example-app'])\n"
        "    flatpak_apps.append('org.example.App')\n"
        "    server.shell(commands=['synthetic-private-command-4567'])\n"
        "    configure(password='synthetic-private-password-4567')\n")
    facts = semantic_facts(tree, {}, ("enabled",))
    assert "Task fallback: True" in facts
    assert "Operation label: Install Example" in facts
    assert "APT package: example-app" in facts
    assert "Application ID: org.example.App" in facts
    assert "synthetic-private-" not in repr(facts)


def test_no_docs_or_symlinked_docs_are_optional(tmp_path):
    assert not DocumentationIndex(tmp_path).passages
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "guide.md").write_text("app.enabled: Do not read.\n", encoding="utf-8")
    (tmp_path / "docs").symlink_to(outside, target_is_directory=True)
    assert not DocumentationIndex(tmp_path).passages


def test_long_fences_do_not_expose_embedded_code(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text(
        "\x60\x60\x60\x60markdown\n\x60\x60\x60\napp.enabled: embedded example\n"
        "\x60\x60\x60\x60\napp.enabled: actual documentation\n", encoding="utf-8")
    index = DocumentationIndex(tmp_path)
    assert [item["text"] for item in index.passages] == ["app.enabled: actual documentation"]


def test_imported_helpers_supply_actual_usage_and_provenance(tmp_path):
    helpers = tmp_path / "helpers"
    helpers.mkdir()
    (helpers / "service.py").write_text(
        "from helpers.operations import apply_port\n"
        "def configure(entry):\n"
        "    if entry.get('enabled', True):\n"
        "        apply_port(entry)\n", encoding="utf-8")
    (helpers / "operations.py").write_text(
        "def apply_port(entry):\n"
        "    configure_port(entry['port'])\n"
        "def unrelated(entry):\n"
        "    configure_private(entry['other'])\n", encoding="utf-8")
    (tmp_path / "deploy.py").write_text(
        "from helpers.service import configure as deploy_service\n"
        "for entry in host.data.get('services', {}).values():\n"
        "    deploy_service(entry)\n", encoding="utf-8")
    keys = {"services.one.enabled", "services.one.port", "services.one.other"}
    uses = setting_evidence(tmp_path, ["deploy.py"], keys)
    assert any(item["source"] == "helpers/service.py" and "if " in item["use"]
               for item in uses["services.one.enabled"])
    assert any(item["source"] == "helpers/operations.py" and "configure_port" in item["use"]
               for item in uses["services.one.port"])
    assert not uses["services.one.other"]


def test_rebound_imports_are_not_used_as_evidence(tmp_path):
    (tmp_path / "helper.py").write_text(
        "def configure(entry):\n    configure_port(entry['port'])\n", encoding="utf-8")
    (tmp_path / "deploy.py").write_text(
        "from helper import configure\n"
        "configure = other_function\n"
        "configure(host.data.get('service', {}))\n", encoding="utf-8")
    assert not setting_evidence(tmp_path, ["deploy.py"], {"service.port"})["service.port"]


def test_real_task_corpus_has_evidence_for_docker_firewall_and_workstation():
    """Exercise real configuration reads rather than mock task names."""
    root = Path(__file__).resolve().parents[1]
    sources = ["tasks/docker_container.py", "tasks/docker/miniflux.py", "tasks/ufw.py",
               "tasks/workstation/cosmic/deploy.py", "tasks/system.py"]
    keys = {"docker.miniflux", "docker.miniflux.port", "ufw",
            "workstation.cosmic.enabled", "keyboard", "timezone"}
    uses = setting_evidence(root, sources, keys)
    for key in keys:
        assert uses[key], key
    assert any("Task fallback: False" in item.get("facts", [])
               for item in uses["workstation.cosmic.enabled"])


def test_task_defaults_and_comparisons_are_not_current_values():
    tree = ast.parse("port = host.data.get('port', 8080)\n"
                     "if host.data.get('mode', 'auto') in ('auto', 'manual'):\n    configure()\n"
                     "name = host.data.get('name', 'synthetic-private-default-567')\n")
    assert "Task fallback: 8080" in semantic_facts(tree, {}, ("port",))
    mode = semantic_facts(tree, {}, ("mode",))
    assert "Task fallback: 'auto'" in mode
    assert "Task compares setting with: 'manual'" in mode
    assert not semantic_facts(tree, {}, ("name",))


def test_conflicting_documentation_default_is_excluded(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("- \x60app.enabled\x60: Disabled by default.\n", encoding="utf-8")
    (tmp_path / "deploy.py").write_text("if host.data.get('app', {}).get('enabled', True):\n    install_app()\n", encoding="utf-8")
    evidence = setting_evidence(tmp_path, ["deploy.py"], {"app.enabled"})["app.enabled"]
    context = setting_context({"path": "app.enabled", "kind": "boolean"}, evidence, DocumentationIndex(tmp_path))
    assert context["documentation_conflicts"] == ["docs/guide.md:1"]
    assert "documentation" not in context
    assert "Task fallback: True" in repr(context)


def test_docstring_uses_safe_purpose_paragraph_even_with_secret_section():
    tree = ast.parse('"""Install the application.\n\nCredentials: synthetic-private-doc-1234\n"""\n')
    assert task_docstring(tree) == "Install the application."


def test_documentation_retrieval_can_be_disabled(monkeypatch, tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("app.enabled: Enable the application.\n", encoding="utf-8")
    monkeypatch.setenv("PYINFRA_MANAGER_AI_DOCS", "0")
    assert not DocumentationIndex(tmp_path).passages
