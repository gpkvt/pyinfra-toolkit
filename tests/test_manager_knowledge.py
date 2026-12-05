"""Evidence retrieval tests; no real inference or private project data."""
import ast

from manager_grounding import setting_context, setting_evidence
from manager_knowledge import DocumentationIndex, semantic_facts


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
