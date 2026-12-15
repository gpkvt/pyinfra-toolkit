"""Test explicit Flatpak override and signed remote handling without modifying installations."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.flatpak_config import discover, flags, normalize, normalize_remotes, remote_additions, remote_rows


APP = "org.example.App"
REMOTE = {"example": {"url": "https://example.invalid/repo/", "gpg_key_file": "/tmp/example.gpg"}}
DESIRED = {APP: {"sockets": {"wayland": True, "x11": False}, "filesystems": {"xdg-download:ro": True}}}


def test_overrides_only_change_explicit_drift():
    actual = discover("[Context]\nsockets=wayland;!x11;\nfilesystems=xdg-download:ro;home;\n[Environment]\nSECRET=SYNTHETIC_ABC123\n")
    assert not flags(actual, normalize(DESIRED)[APP])
    assert flags(discover("[Context]\nsockets=x11;\n"), DESIRED[APP]) == [
        "--filesystem=xdg-download:ro", "--socket=wayland", "--nosocket=x11",
    ]
    assert "Environment" not in actual


@pytest.mark.parametrize("bad", [
    {APP: {"filesystems": {"home": True, "home:ro": True}}},
    {APP: {"sockets": {"--reset": True}}},
    {APP: {"filesystems": {"~/../outside": True}}},
    {APP: {"shared": {"network": "false"}}},
])
def test_invalid_override(bad):
    with pytest.raises(ValueError):
        normalize(bad)


def test_signed_remote_conflicts():
    assert remote_additions({}, REMOTE) == REMOTE
    assert not remote_additions(remote_rows("example https://example.invalid/repo user"), REMOTE)
    with pytest.raises(ValueError, match="conflicts"):
        remote_additions(remote_rows("example https://example.invalid/repo user,no-gpg-verify"), REMOTE)
    with pytest.raises(ValueError, match="conflicts"):
        remote_additions(remote_rows("example https://other.invalid/repo user"), REMOTE)
    with pytest.raises(ValueError):
        normalize_remotes({"bad": {"url": "https://user:pass@example.invalid/repo", "gpg_key_file": "/tmp/key"}})


@pytest.mark.parametrize("actual,changed", [("[Context]\nsockets=wayland;!x11;\nfilesystems=xdg-download:ro;\n", False), ("", True)])
def test_deploy_override_only_on_change(pyinfra_task_harness, actual, changed):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    command = "flatpak override --user --show org.example.App && printf '\\nPYINFRA_FLATPAK_OK\\n'"
    harness.explicit_facts[("Command", command)] = actual + "\nPYINFRA_FLATPAK_OK"
    harness.load("flatpak.py", {"flatpak_overrides": DESIRED})
    commands = [kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell") and kw["name"].startswith("Configure Flatpak")]
    assert bool(commands) is changed
    if changed:
        assert commands[0]["commands"] == ["flatpak override --user --filesystem=xdg-download:ro --socket=wayland --nosocket=x11 org.example.App"]
        assert commands[0]["_sudo"] is False


def test_new_remote_explicit_package_selection(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    command = "flatpak remotes --user --columns=name,url,options && printf '\\nPYINFRA_FLATPAK_OK\\n'"
    harness.explicit_facts.update({("Command", command): "PYINFRA_FLATPAK_OK", ("Command", "flatpak list --user --columns=ref"): ""})
    harness.load("flatpak.py", {"flatpak_remotes": REMOTE, "flatpak_packages": [APP], "flatpak_package_remotes": {APP: "example"}})
    remote = next(kw for ns, op, kw in harness.calls if (ns, op) == ("server", "shell") and kw["name"].startswith("Add signed"))
    assert "--gpg-import=/tmp/example.gpg" in remote["commands"][0]
    assert "--no-gpg-verify" not in remote["commands"][0]
    install = next(kw for ns, op, kw in harness.calls if (ns, op) == ("flatpak", "packages"))
    assert install["remote"] == "example" and install["packages"] == [APP]


def test_import_overrides_and_remote_preserves_inventory(tmp_path, monkeypatch):
    module = load_module("scripts/sync-flatpak.py", "flatpak_config_collector")
    data_dir = tmp_path / "data"
    folder = data_dir / "flatpak/overrides"
    folder.mkdir(parents=True)
    (folder / APP).touch()
    key = tmp_path / "public.gpg"
    key.write_bytes(b"synthetic public key fixture")
    monkeypatch.setenv("XDG_DATA_HOME", str(data_dir))
    answers = {
        ("flatpak", "override", "--user", "--show", APP): "[Context]\nsockets=wayland;!x11;\n[Environment]\nSECRET=SYNTHETIC_ABC123\n",
        ("flatpak", "remotes", "--user", "--columns=name,url,options"): "example https://example.invalid/repo user",
    }
    monkeypatch.setattr(module, "read_command", lambda *args: answers[args])
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(remote_key=[("example", str(key))], verbose=False, diff=True)
    source = "flatpak_overrides = {'org.example.App': {'sockets': {'wayland': False}}}\n"
    updated = module.collect_overrides(tmp_path, inventory, source, args, {APP})
    updated = module.collect_remotes(tmp_path, inventory, updated, args)
    assert assignment(updated, "flatpak_overrides")[0] == {APP: {"sockets": {"wayland": False, "x11": False}}}
    assert assignment(updated, "flatpak_remotes")[0]["example"]["gpg_key_file"] == str(key)
    assert "SYNTHETIC_ABC123" not in updated
    assert not inventory.exists()

def test_invalid_metadata_does_not_expose_values():
    with pytest.raises(ValueError, match="Invalid Flatpak override file") as error:
        discover("SYNTHETIC_ABC123\n")
    assert "SYNTHETIC_ABC123" not in str(error.value)
