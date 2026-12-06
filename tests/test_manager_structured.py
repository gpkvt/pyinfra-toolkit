"""Regression tests for structured configuration editing."""
import json

import pytest

import manager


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
