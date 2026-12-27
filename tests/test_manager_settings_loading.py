"""Regression coverage for independent and resilient settings discovery."""
import pytest

import manager
import manager_support


@pytest.fixture(name="data_directory")
def data_directory_fixture(monkeypatch, tmp_path):
    """Use a disposable project and no real AI preferences."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", "")
    directory = tmp_path / "group_data"
    directory.mkdir()
    (tmp_path / "deploy.py").write_text(
        "host.data.get('proton', {}).get('pass')\n"
        "host.data.get('proton', {}).get('vpn')\n"
        "host.data.get('proton', {}).get('class')\n"
        "host.data.get('feature')\n"
        "host.data.get('service', {}).get('pass')\n"
        "host.data.get('service', {}).get('test-key')\n"
        "host.data.get('service', {}).get('retry')\n"
        "host.data.one\nhost.data.two\nhost.data.three\nhost.data.four\n",
        encoding="utf-8")
    return directory


def test_ai_catalog_accepts_keyword_dictionary_keys(monkeypatch, data_directory):
    """A valid key such as proton.pass is not a valid Python expression."""
    path = data_directory / "node.py"
    source = "proton = {'pass': True, 'vpn': False, 'class': 'test'}\n"
    path.write_text(source, encoding="utf-8")
    calls = []

    def describe(expression, subject, cache_only):
        assert subject == "configuration setting"
        assert cache_only
        assert expression['uses']
        calls.append(expression['path'])
        return {"status": "cached", "description": "Optional feature"}

    monkeypatch.setattr(manager, "local_description", describe)
    rows = {row["path"]: row for row in manager.description_catalog("settings")}
    assert rows["proton.pass"]["value"] is True
    assert rows["proton.class"]["value"] == "test"
    assert rows["proton.vpn"]["description"] == "AI suggestion: Optional feature"
    assert calls == ["proton.pass", "proton.vpn", "proton.class"]
    assert all(row["description"] == "AI suggestion: Optional feature" for row in rows.values())
    assert path.read_text(encoding="utf-8") == source


@pytest.mark.parametrize("broken", [b"private = 'synthetic-private-9427'\nvalue = (", b"\xff"])
def test_invalid_file_does_not_hide_other_settings(data_directory, broken):
    """Show safe per-file errors, not source contents or example substitutes."""
    invalid = data_directory / "bad.py"
    invalid.write_bytes(broken)
    (data_directory / "bad.py.example").write_text("feature = True\n", encoding="utf-8")
    valid = data_directory / "good.py"
    valid.write_text("enabled = False\n", encoding="utf-8")
    rows = manager.setting_catalog()
    errors = [row for row in rows if row["scope"] == "group_data/bad.py"]
    assert len(errors) == 1
    assert errors[0]["kind"] == "readonly"
    assert not errors[0]["editable"]
    assert errors[0]["value"] is None
    assert errors[0]["description"]
    assert "synthetic-private-9427" not in repr(rows)
    assert any(row["path"] == "enabled" and row["editable"] for row in rows)
    with pytest.raises(manager.ManagerError, match="Unknown"):
        manager.save_settings([{"id": "group_data/bad.py:feature", "expected": True,
                                "value": False, "present": True}])
    edit = {"id": "group_data/good.py:enabled", "expected": False,
            "value": True, "present": True}
    assert manager.save_settings([edit])
    assert not manager.save_settings([dict(edit, expected=True)])
    assert invalid.read_bytes() == broken
    assert valid.read_text(encoding="utf-8") == "enabled = True\n"


def test_invalid_example_does_not_hide_real_configuration(data_directory):
    """Ignore invalid defaults, never ignore a valid local value."""
    (data_directory / "node.py.example").write_text("feature = (\n", encoding="utf-8")
    (data_directory / "node.py").write_text("feature = False\n", encoding="utf-8")
    rows = manager.setting_catalog()
    assert any(row["kind"] == "readonly" and row["label"] == "Example unavailable" for row in rows)
    row = next(row for row in rows if row["path"] == "feature")
    assert row["editable"] and row["value"] is False
    assert manager.save_settings([{"id": row["id"], "expected": False, "value": True, "present": True}])


def test_unicode_comments_are_preserved(data_directory):
    """AST uses byte columns; Unicode text preceding comments must not truncate them."""
    target = data_directory / "node.py"
    target.write_text("name = 'éééééé'  # keep\nother = True  # another\n", encoding="utf-8")
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert rows["name"]["description"] == "keep"
    assert rows["other"]["description"] == "another"


def test_keyword_regression_with_real_ai_context(monkeypatch, data_directory):
    """Exercise real syntax sanitization with fake local inference, no engine needed."""
    (data_directory / "node.py").write_text("proton = {'pass': True, 'vpn': True}\n", encoding="utf-8")
    monkeypatch.setattr(manager_support, "model_status", lambda: {"status": "ready"})

    def advice(prompt, options=None, **_kwargs):
        assert options.cache_only
        assert '"proton.pass"' in prompt or '"proton.vpn"' in prompt
        return {"status": "not-cached", "description": ""}

    monkeypatch.setattr(manager_support, "local_advice", advice)
    rows = manager.description_catalog("settings")
    assert {row["path"] for row in rows} == {"proton.pass", "proton.vpn"}


def test_settings_work_without_any_example_file(data_directory):
    """Real data is sufficient for discovery, editing and unchanged saves."""
    target = data_directory / "node.py"
    source = "feature = {'enabled': False, 'name': 'demo'}\nlabel = 'local'  # Local comment\n"
    target.write_text(source, encoding="utf-8")
    rows = {row["path"]: row for row in manager.description_catalog("settings")}
    assert set(rows) == {"feature.enabled", "feature.name", "label"}
    assert all(row["editable"] for row in rows.values())
    assert rows["label"]["description"] == "Local comment"
    assert rows["feature.name"]["description"] == ""
    edit = {"id": rows["feature.enabled"]["id"], "expected": False, "value": True, "present": True}
    assert manager.save_settings([edit])
    assert not manager.save_settings([dict(edit, expected=True)])
    assert target.read_text(encoding="utf-8") == source.replace("False", "True")
    assert not list(data_directory.glob("*.example"))


def test_description_generation_propagates_safe_failure_detail(monkeypatch, data_directory):
    """A rejected description explains why without returning raw output."""
    (data_directory / "node.py").write_text("feature = True\n", encoding="utf-8")

    def describe(source, subject, cache_only=False):
        assert source["path"] == "feature" and source["uses"]
        assert subject == "configuration setting"
        if cache_only:
            return {"status": "not-cached", "description": ""}
        return {"status": "invalid-output", "description": "",
                "detail": "Generated answer has 501 characters; limit is 500"}

    monkeypatch.setattr(manager, "local_description", describe)
    assert manager.description_catalog("settings", cache_only=False, report_status=True) == {
        "description_catalog": True, "status": "invalid-output",
        "generated": 0, "cached": 0, "failed": 1, "skipped": 0,
        "detail": "Generated answer has 501 characters; limit is 500",
    }


def test_generate_all_missing_descriptions_resumes_and_preserves_documentation(monkeypatch, data_directory):
    """One explicit action attempts every eligible item, not just the first."""
    target = data_directory / "node.py"
    source = "documented = True  # Real documentation\nservice = {'pass': True, 'test-key': False, 'retry': 3}\n"
    target.write_text(source, encoding="utf-8")
    cache = {}
    attempted = []
    failures = {"service.retry"}

    def describe(context, subject, cache_only=False):
        assert subject == "configuration setting"
        assert context["uses"]
        path = context["path"]
        if path in cache:
            return {"status": "cached", "description": cache[path]}
        if cache_only:
            return {"status": "not-cached", "description": ""}
        attempted.append(path)
        if path in failures:
            return {"status": "invalid-output", "description": "", "detail": "No generated answer"}
        cache[path] = "Generated description"
        return {"status": "generated", "description": cache[path]}

    monkeypatch.setattr(manager, "local_description", describe)
    assert manager.description_catalog("settings", cache_only=False, report_status=True) == {
        "description_catalog": True, "status": "partial", "generated": 2,
        "cached": 0, "failed": 1, "skipped": 0, "detail": "No generated answer",
    }
    assert attempted == ["service.pass", "service.test-key", "service.retry"]
    failures.clear()
    result = manager.description_catalog("settings", cache_only=False, report_status=True)
    assert result["generated"] == 1 and result["cached"] == 2 and result["failed"] == 0
    assert attempted[-1] == "service.retry" and len(attempted) == 4
    rows = {row["path"]: row for row in manager.description_catalog("settings")}
    assert rows["documented"]["description"] == "Real documentation"
    assert all(rows[name]["description"].startswith("AI suggestion:") for name in cache)
    assert target.read_text(encoding="utf-8") == source
    result = manager.description_catalog("settings", cache_only=False, report_status=True)
    assert result["status"] == "complete" and result["cached"] == 3
    assert len(attempted) == 4


def test_batch_continues_after_bad_answer_but_stops_after_engine_failure(monkeypatch, data_directory):
    """Do not restart a broken engine for every remaining setting."""
    (data_directory / "node.py").write_text("one = True\ntwo = True\nthree = True\nfour = True\n", encoding="utf-8")
    attempted = []

    def describe(context, subject, cache_only=False):
        assert subject == "configuration setting"
        assert context["uses"]
        path = context["path"]
        if cache_only:
            return {"status": "not-cached", "description": ""}
        attempted.append(path)
        if path == "one":
            return {"status": "invalid-output", "description": ""}
        if path == "two":
            return {"status": "generated", "description": "Good answer"}
        if path == "three":
            return {"status": "engine-error", "description": "", "detail": "Server stopped"}
        raise AssertionError("unexpected generation after engine failure")

    monkeypatch.setattr(manager, "local_description", describe)
    result = manager.description_catalog("settings", cache_only=False, report_status=True)
    assert result["status"] == "partial"
    assert result["generated"] == 1 and result["failed"] == 3
    assert result["detail"] == "Server stopped"
    assert attempted == ["one", "two", "three"]


def test_description_batch_tolerates_disappearing_task(monkeypatch, data_directory):
    """A changed checkout must not abort inference for remaining readable tasks."""
    root = data_directory.parent
    (root / "valid.py").write_text("feature = True\n", encoding="utf-8")
    (root / "invalid.py").write_text("broken = (\n", encoding="utf-8")
    monkeypatch.setattr(manager, "discover_tasks", lambda: [
        {"path": "missing.py", "description": ""},
        {"path": "invalid.py", "description": ""},
        {"path": "valid.py", "description": ""},
    ])
    monkeypatch.setattr(manager_support, "model_status", lambda: {"status": "ready"})

    def advice(prompt, options=None, **_kwargs):
        assert "feature" in prompt
        cache_only = options.cache_only
        return ({"status": "not-cached", "description": ""} if cache_only else
                {"status": "generated", "description": "Configure a feature."})

    monkeypatch.setattr(manager_support, "local_advice", advice)
    result = manager.description_catalog("tasks", cache_only=False, report_status=True)
    assert result["generated"] == 1
    assert result["skipped"] == 2
    assert result["failed"] == 0
