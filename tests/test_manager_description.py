"""Structured inference and independent cache regression tests."""
import json

import pytest

import manager
import manager_description as descriptions
import manager_support as support


def context(path):
    return {"path": path, "kind": "boolean", "uses": [
        {"task": "app", "source": "tasks/app.py", "use": "if enabled: install_app()"},
    ]}


def test_groups_are_bounded_and_do_not_mix_unrelated_tasks():
    contexts = {index: context(f"app.item{index}") for index in range(7)}
    contexts[6]["uses"][0]["task"] = "unrelated"
    assert list(descriptions.group_candidates(contexts)) == [[0, 1, 2], [3, 4, 5]]


def test_structured_answers_require_valid_evidence_and_reject_type_errors():
    contexts = [context("app.enabled"), context("app.pass"), context("app.mail")]
    payload = {"0": {"description": "Enable the application.", "evidence": [0]},
               "1": {"description": "The password for the service.", "evidence": [0]},
               "2": {"description": "Enable mail.", "evidence": [9]}}
    assert descriptions.validated_answers(json.dumps(payload), contexts) == {0: "Enable the application."}
    payload["1"] = {"description": "UNKNOWN", "evidence": []}
    assert descriptions.validated_answers(json.dumps(payload), contexts)[1] == "UNKNOWN"
    assert not descriptions.validated_answers('{"0": {}, "0": {}}', contexts)
    payload["unrequested"] = payload["0"]
    assert not descriptions.validated_answers(json.dumps(payload), contexts)


def test_group_saves_only_validated_answers_and_retries_other_items(monkeypatch):
    contexts = [context("app.enabled"), context("app.pass")]
    calls = []

    def advice(prompt, **options):
        assert '"app.enabled"' in prompt and '"app.pass"' in prompt
        assert options["response_schema"]["required"] == ["0", "1"]
        assert options["max_chars"] is None
        return {"status": "generated", "description": json.dumps({
            "0": {"description": "Enable the application.", "evidence": [0]},
            "1": {"description": "Wrong answer.", "evidence": [12]},
        })}

    def describe(source, subject, **options):
        assert subject == "configuration setting"
        calls.append((source["path"], options))
        return {"status": "generated", "description": options.get("supplied", "Install the application.")}

    monkeypatch.setattr(support, "local_advice", advice)
    result = descriptions.generate_group(contexts, describe)
    assert calls == [("app.enabled", {"supplied": "Enable the application."}), ("app.pass", {})]
    assert result[1]["description"] == "Install the application."


def test_quality_report_does_not_expose_values():
    result = descriptions.quality_report([
        {"path": "app.enabled", "description_status": "cached", "value": "synthetic-private-89723"},
        {"path": "app.other", "description_status": "no-evidence", "value": "synthetic-private-89723"},
    ])
    assert result == {"counts": {"cached": 1, "no-evidence": 1},
                      "missing": [{"path": "app.other", "status": "no-evidence"}], "conflicts": [], "failures": []}
    assert "synthetic-private-89723" not in repr(result)


def test_regeneration_targets_only_one_setting_and_never_authored_docs(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.delenv("PYINFRA_MANAGER_DEPLOYMENT", raising=False)
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", "")
    (tmp_path / "group_data").mkdir()
    target = tmp_path / "group_data/node.py"
    source = "app = {'enabled': True, 'other': False}\nmanual = True  # Human description\n"
    target.write_text(source, encoding="utf-8")
    (tmp_path / "deploy.py").write_text("host.data.app.enabled\nhost.data.app.other\nhost.data.manual\n", encoding="utf-8")
    calls = []

    def describe(item, subject, cache_only=False, refresh=False):
        assert subject == "configuration setting"
        calls.append((item["path"], cache_only, refresh))
        return {"status": "cached" if cache_only else "generated", "description": "Enable the application."}

    monkeypatch.setattr(manager, "local_description", describe)
    result = manager.description_catalog("settings", cache_only=False, report_status=True,
                                         target="group_data/node.py:app.enabled")
    assert result["generated"] == 1
    assert calls == [("app.enabled", True, False), ("app.enabled", False, True)]
    with pytest.raises(manager.ManagerError, match="documented"):
        manager.description_catalog("settings", cache_only=False, target="group_data/node.py:manual")
    assert target.read_text(encoding="utf-8") == source
