"""Cover crypttab reconciliation creation, race handling and private CLI outcomes."""

import json
import os
import runpy
import sys
from io import StringIO

import pytest

from helpers import crypttab_config as crypt


UUID = "11111111-2222-3333-4444-555555555555"
SETTINGS = {"archive": {"uuid": UUID}}
LINE = f"archive\tUUID={UUID}\tnone\tluks,noauto,nofail\n"


def hooks():
    """Provide deterministic synthetic device and key checks."""
    return crypt.CrypttabHooks(
        probe=lambda _uuid: [{"type": "part", "mountpoints": [None]}],
        key_check=lambda _key: None,
        identity=lambda _source: None,
    )


def test_reconcile_creates_missing_file_with_private_mode_and_no_temporary_leftovers(tmp_path):
    path = tmp_path / "crypttab"

    assert crypt.reconcile(path, SETTINGS, {}, apply=True, hooks=hooks()) is True

    assert path.read_text(encoding="utf-8") == LINE
    assert path.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob(".pyinfra-crypttab-*"))


@pytest.mark.parametrize("change", ["replace", "remove"])
def test_reconcile_refuses_concurrent_file_changes_and_cleans_temporary_file(
    tmp_path, monkeypatch, change
):
    path = tmp_path / "crypttab"
    original = "# existing\n"
    path.write_text(original, encoding="utf-8")
    real_fsync = os.fsync
    concurrent = "# concurrent administrator edit\n"

    def change_during_write(descriptor):
        real_fsync(descriptor)
        if change == "remove":
            path.unlink()
        else:
            path.write_text(concurrent, encoding="utf-8")

    monkeypatch.setattr(crypt.os, "fsync", change_during_write)

    with pytest.raises(ValueError, match="crypttab changed during deployment"):
        crypt.reconcile(path, SETTINGS, {}, apply=True, hooks=hooks())

    if change == "remove":
        assert not path.exists()
    else:
        assert path.read_text(encoding="utf-8") == concurrent
    assert not list(tmp_path.glob(".pyinfra-crypttab-*"))


def test_discover_requires_every_selected_mapping_and_checks_probe_results():
    with pytest.raises(ValueError, match="Selected crypttab mapping is absent"):
        crypt.discover("", ["archive"])

    imported = crypt.discover(
        LINE,
        ["archive"],
        probe=lambda _uuid: [{"type": "part", "mountpoints": [None]}],
    )
    assert imported == crypt.normalize(SETTINGS)

    with pytest.raises(ValueError, match="boot, system or swap"):
        crypt.discover(
            LINE,
            ["archive"],
            probe=lambda _uuid: [{"type": "part", "mountpoints": ["/"]}],
        )


def test_private_cli_reports_status_and_apply_without_exposing_errors(monkeypatch, capsys, tmp_path):
    payload = {"settings": SETTINGS, "secrets": {}}
    calls = []

    def reconcile(path, settings, secrets, apply=False):
        calls.append((path, settings, secrets, apply))
        return apply

    monkeypatch.setattr(crypt, "reconcile", reconcile)
    monkeypatch.setattr(sys, "argv", ["crypttab_config.py", "status", str(tmp_path / "crypttab")])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(payload)))
    assert crypt.main() == 0
    assert capsys.readouterr().out == "current\n"

    monkeypatch.setattr(sys, "argv", ["crypttab_config.py", "apply", str(tmp_path / "crypttab")])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(payload)))
    assert crypt.main() == 0
    assert capsys.readouterr().out == "needed\n"
    assert calls == [
        (tmp_path / "crypttab", SETTINGS, {}, False),
        (tmp_path / "crypttab", SETTINGS, {}, True),
    ]


@pytest.mark.parametrize(
    ("arguments", "payload"),
    [
        (["crypttab_config.py"], "{}"),
        (["crypttab_config.py", "unknown", "/tmp/crypttab"], "{}"),
        (["crypttab_config.py", "status", "/tmp/crypttab"], "{invalid"),
        (["crypttab_config.py", "status", "/tmp/crypttab"], "{}"),
    ],
)
def test_private_cli_fails_closed_for_invalid_invocations(monkeypatch, capsys, arguments, payload):
    monkeypatch.setattr(sys, "argv", arguments)
    monkeypatch.setattr(sys, "stdin", StringIO(payload))

    assert crypt.main() == 1
    assert capsys.readouterr().out == "invalid\n"


def test_private_cli_suppresses_sensitive_reconciliation_errors(monkeypatch, capsys):
    payload = {"settings": SETTINGS, "secrets": {"keyfile": "/etc/cryptsetup-keys.d/synthetic-private.key"}}
    monkeypatch.setattr(sys, "argv", ["crypttab_config.py", "apply", "/etc/crypttab"])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(payload)))
    monkeypatch.setattr(
        crypt, "reconcile",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("synthetic-private-key-path")),
    )

    assert crypt.main() == 1
    output = capsys.readouterr().out
    assert output == "invalid\n"
    assert "synthetic-private-key-path" not in output

def test_normalize_rejects_non_mapping_reserved_names_and_unknown_fields():
    with pytest.raises(ValueError, match="crypttab must be a mapping"):
        crypt.normalize(None)
    with pytest.raises(ValueError, match="Unsupported LUKS mapping name"):
        crypt.normalize({"cryptroot": {"uuid": UUID}})
    with pytest.raises(ValueError, match="Unsupported crypttab field"):
        crypt.normalize({"archive": {"uuid": UUID, "password": "not-supported"}})


def test_discover_without_probe_and_safe_info_missing_without_permission(tmp_path):
    assert crypt.discover(LINE, ["archive"]) == crypt.normalize(SETTINGS)
    with pytest.raises(FileNotFoundError):
        crypt.safe_info(tmp_path / "missing")


def test_module_entrypoint_dispatches_status_without_touching_storage(monkeypatch, capsys, tmp_path):
    payload = {"settings": {}, "secrets": {}}
    monkeypatch.setattr(sys, "argv", [crypt.__file__, "status", str(tmp_path / "crypttab")])
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(payload)))

    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(crypt.__file__, run_name="__main__")

    assert exit_info.value.code == 0
    assert capsys.readouterr().out == "current\\n"
    assert not (tmp_path / "crypttab").exists()
