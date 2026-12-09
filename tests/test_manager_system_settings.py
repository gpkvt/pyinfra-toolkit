"""Regression coverage for repository-independent system setting catalogs."""
import pytest

import manager


def test_supported_locales_uses_generatable_utf8_names(tmp_path):
    """Do not offer unsupported or malformed locale names."""
    supported = tmp_path / "SUPPORTED"
    supported.write_text(
        "en_US.UTF-8 UTF-8\nnl_NL.UTF-8 UTF-8\nen_US ISO-8859-1\n"
        "bad/locale.UTF-8 UTF-8\ninvalid UTF-8\n", encoding="utf-8",
    )
    assert manager.supported_locales(supported) == ["C.UTF-8", "en_US.UTF-8", "nl_NL.UTF-8"]
    assert manager.supported_locales(tmp_path / "missing") == ["C.UTF-8"]


def test_system_choices_in_arbitrary_host_data(monkeypatch, tmp_path):
    """Scope names do not affect catalogs; preserve existing remote-only values."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "host_data"
    data.mkdir()
    target = data / "custom-node.py"
    source = "timezone = 'Remote/Zone' # preserve\nlocale = 'remote.UTF-8'\nfeature = {'timezone': 'custom'}\n"
    target.write_text(source, encoding="utf-8")
    calls = []

    def zones():
        calls.append("timezone")
        return {"UTC", "Europe/Amsterdam"}

    monkeypatch.setattr(manager, "available_timezones", zones)
    monkeypatch.setattr(manager, "supported_locales", lambda: ["C.UTF-8"])
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert rows["timezone"]["kind"] == "choice"
    assert rows["timezone"]["value"] == "Remote/Zone"
    assert "Remote/Zone" in rows["timezone"]["choices"]
    assert rows["locale"]["value"] == "remote.UTF-8"
    assert rows["feature.timezone"]["kind"] == "text"
    assert calls == ["timezone"]
    edit = {"id": "host_data/custom-node.py:timezone", "expected": "Remote/Zone", "present": True}
    assert not manager.save_settings([dict(edit, value="Remote/Zone")])
    assert not (tmp_path / "state").exists()
    with pytest.raises(manager.ManagerError, match="supported"):
        manager.save_settings([dict(edit, value="Unknown/Zone")])
    assert target.read_text(encoding="utf-8") == source
    assert manager.save_settings([dict(edit, value="Europe/Amsterdam")])
    assert target.read_text(encoding="utf-8") == source.replace("Remote/Zone", "Europe/Amsterdam")


def test_application_specific_names_remain_editable_text(monkeypatch, tmp_path):
    """A matching name alone cannot impose system-specific validation."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(manager, "available_timezones", lambda: {"UTC", "Europe/Amsterdam"})
    monkeypatch.setattr(manager, "supported_locales", lambda: ["C.UTF-8"])
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "web.py"
    source = "timezone = 'application-specific'\nlocale = 'workspace'\n"
    target.write_text(source, encoding="utf-8")
    rows = {row["path"]: row for row in manager.setting_catalog()}
    assert rows["timezone"]["kind"] == rows["locale"]["kind"] == "text"
    assert not rows["timezone"]["choices"] and not rows["locale"]["choices"]
    edits = [
        {"id": "group_data/web.py:timezone", "expected": "application-specific", "value": "custom-mode", "present": True},
        {"id": "group_data/web.py:locale", "expected": "workspace", "value": "other-workspace", "present": True},
    ]
    assert manager.save_settings(edits)
    assert target.read_text(encoding="utf-8") == source.replace("application-specific", "custom-mode").replace("workspace", "other-workspace")
    assert not manager.save_settings([dict(edit, expected=edit["value"]) for edit in edits])


def test_system_example_retains_catalog_for_nonlocal_current_value(monkeypatch, tmp_path):
    """An example can establish system semantics even if the current value is unusual."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setattr(manager, "available_timezones", lambda: {"UTC", "Europe/Amsterdam"})
    data = tmp_path / "group_data"
    data.mkdir()
    (data / "web.py.example").write_text("timezone = 'UTC'\n", encoding="utf-8")
    target = data / "web.py"
    target.write_text("timezone = 'controller-alias'\n", encoding="utf-8")
    rows = manager.setting_catalog()
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "choice"
    assert row["value"] == "controller-alias"
    assert "controller-alias" in row["choices"]
    assert not manager.save_settings([{"id": row["id"], "expected": row["value"],
                                       "value": row["value"], "present": True}])
