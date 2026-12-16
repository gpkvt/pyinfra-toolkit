"""Test selected managed policy imports and the shared read-only preview boundary."""

from argparse import Namespace
from pathlib import Path
import shutil

import pytest

from conftest import ROOT, load_module
import sync_inventory
from helpers.storage_health import normalize, units


@pytest.fixture(name="checkout")
def fixture_checkout(tmp_path):
    """Create isolated inventory and copies of the actual MPD templates."""
    group = tmp_path / "group_data"
    group.mkdir()
    (group / "@local.py").write_text("homedir = '/home/fixture'\nother = 17\n", encoding="utf-8")
    (group / "workstation.py").write_text("other_setting = True\n", encoding="utf-8")
    shutil.copytree(ROOT / "templates/mpd", tmp_path / "templates/mpd")
    return tmp_path


def mpd_file(root, mode):
    """Generate an actual supported saved configuration with synthetic values."""
    template = "mpd.conf.j2" if mode == "system" else "user-mpd.conf.j2"
    text = (root / "templates/mpd" / template).read_text(encoding="utf-8")
    for key, value in {
        "music_directory": "/srv/music", "port": "6601", "bind_address": "127.0.0.1",
        "alsa_device": "hw:0", "state_directory": "/home/fixture/.local/state/pyinfra-mpd",
    }.items():
        text = text.replace("{{ " + key + " }}", value)
    path = root / "mpd.conf"
    path.write_text(text, encoding="utf-8")
    return path


def storage_files(root, name="disk", device="/dev/disk/by-id/ata-fixture"):
    """Generate the real paired unit files without executing them."""
    entry = normalize({name: {"device": device, "interval_minutes": 30, "failure_unit": "notify.service"}})[name]
    for filename, text in units(name, entry).items():
        (root / filename).write_text(text, encoding="utf-8")
    return entry


@pytest.mark.parametrize("mode", ["system", "user"])
def test_mpd_preview_write_and_repeat(checkout, monkeypatch, capsys, mode):
    module = load_module("scripts/sync-mpd.py", "mpd_collector")
    monkeypatch.setattr(sync_inventory, "repository_root", lambda: checkout)
    inventory = checkout / "group_data/@local.py"
    source = inventory.read_bytes()
    path = mpd_file(checkout, mode)
    config_before = path.read_bytes()
    args = ["--mpd-config", str(path)]
    sync_inventory.run_sync(module.collect, argv=args, options=module.options)
    assert inventory.read_bytes() == source
    preview = capsys.readouterr().out
    assert "mpd:" in preview and "/srv/music" in preview and "6601" in preview
    sync_inventory.run_sync(module.collect, argv=[*args, "--write"], options=module.options)
    saved, _ = sync_inventory.assignment(inventory.read_text(encoding="utf-8"), "mpd")
    expected = {"enabled": False, "mode": mode, "music_directory": "/srv/music",
                "port": 6601, "bind_address": "127.0.0.1"}
    if mode == "system":
        expected["alsa_device"] = "hw:0"
    assert saved == {"server": expected}
    assert b"other = 17" in inventory.read_bytes()
    before = inventory.read_bytes(), inventory.stat().st_mtime_ns
    sync_inventory.run_sync(module.collect, argv=[*args, "--write"], options=module.options)
    assert (inventory.read_bytes(), inventory.stat().st_mtime_ns) == before
    assert path.read_bytes() == config_before


def test_mpd_preserves_explicit_fields_and_refuses_mode_switch(checkout):
    module = load_module("scripts/sync-mpd.py", "mpd_preserve")
    inventory = checkout / "group_data/@local.py"
    source = inventory.read_text(encoding="utf-8") + "\nmpd = {'server': {'enabled': True, 'port': 6602, 'manage_acl': True}, 'client': {'enabled': True}}\n"
    args = Namespace(mpd_config=mpd_file(checkout, "system"), verbose=False)
    updated = module.collect(checkout, inventory, source, args)
    value, _ = sync_inventory.assignment(updated, "mpd")
    assert value["server"]["port"] == 6602 and value["server"]["manage_acl"] is True
    assert value["server"]["enabled"] is True and value["client"] == {"enabled": True}
    args.mpd_config = mpd_file(checkout, "user")
    with pytest.raises(ValueError):
        module.collect(checkout, inventory, source, args)


def test_mpd_refuses_unmanaged_secret_directives_and_cross_inventory(checkout, monkeypatch, capsys):
    module = load_module("scripts/sync-mpd.py", "mpd_private")
    monkeypatch.setattr(sync_inventory, "repository_root", lambda: checkout)
    inventory = checkout / "group_data/@local.py"
    path = mpd_file(checkout, "system")
    secret = "synthetic-private-MPD-93718"
    path.write_text(path.read_text(encoding="utf-8") + f'password "{secret}"\n', encoding="utf-8")
    original = inventory.read_bytes()
    with pytest.raises(SystemExit) as exc:
        sync_inventory.run_sync(module.collect, argv=["--mpd-config", str(path), "--write"], options=module.options)
    assert exc.value.code == 1
    assert inventory.read_bytes() == original
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    (checkout / "group_data/workstation.py").write_text("mpd = {}\n", encoding="utf-8")
    args = Namespace(mpd_config=mpd_file(checkout, "system"), verbose=False)
    with pytest.raises(ValueError):
        module.collect(checkout, inventory, original.decode(), args)


def test_storage_preview_write_and_disabled_policy(checkout, monkeypatch, capsys):
    module = load_module("scripts/sync-storage.py", "storage_collector")
    monkeypatch.setattr(sync_inventory, "repository_root", lambda: checkout)
    inventory = checkout / "group_data/workstation.py"
    expected = storage_files(checkout)
    args = ["--storage-unit-dir", str(checkout), "--storage-check", "disk"]
    before = inventory.read_bytes()
    sync_inventory.run_sync(module.collect, argv=args, options=module.options)
    assert inventory.read_bytes() == before
    preview = capsys.readouterr().out
    assert "storage:" in preview and "/dev/disk/by-id/ata-fixture" in preview and "notify.service" in preview
    sync_inventory.run_sync(module.collect, argv=[*args, "--write"], options=module.options)
    saved, _ = sync_inventory.assignment(inventory.read_text(encoding="utf-8"), "storage")
    assert saved == {"enabled": False, "health_checks": {"disk": expected}}
    assert b"other_setting = True" in inventory.read_bytes()
    before = inventory.read_bytes(), inventory.stat().st_mtime_ns
    sync_inventory.run_sync(module.collect, argv=[*args, "--write"], options=module.options)
    assert (inventory.read_bytes(), inventory.stat().st_mtime_ns) == before
    source = "storage = {'enabled': True, 'smartd': True, 'health_checks': {'disk': False}}\n"
    assert module.collect(checkout, inventory, source, Namespace(storage_unit_dir=checkout, storage_check=["disk"], verbose=False)) == source


def test_storage_rejects_modified_missing_and_duplicate_device_policies(checkout):
    module = load_module("scripts/sync-storage.py", "storage_invalid")
    inventory = checkout / "group_data/workstation.py"
    source = inventory.read_text(encoding="utf-8")
    args = Namespace(storage_unit_dir=checkout, storage_check=["disk"], verbose=False)
    with pytest.raises(FileNotFoundError):
        module.collect(checkout, inventory, source, args)
    storage_files(checkout)
    timer = checkout / "pyinfra-storage-health-disk.timer"
    timer.write_text(timer.read_text(encoding="utf-8") + "OnCalendar=daily\n", encoding="utf-8")
    with pytest.raises(ValueError):
        module.collect(checkout, inventory, source, args)
    storage_files(checkout)
    storage_files(checkout, "second")
    args.storage_check.append("second")
    with pytest.raises(ValueError):
        module.collect(checkout, inventory, source, args)
    args.storage_check = ["../unsafe"]
    with pytest.raises(ValueError):
        module.collect(checkout, inventory, source, args)


def test_no_selection_and_unsafe_sources(checkout):
    for name in ("mpd", "storage"):
        module = load_module("scripts/sync-" + name + ".py", name + "_empty")
        inventory = checkout / "group_data/@local.py"
        source = inventory.read_text(encoding="utf-8")
        args = Namespace(mpd_config=None, storage_check=[], verbose=False)
        assert module.collect(checkout, inventory, source, args) == source
    path = checkout / "oversized"
    path.write_bytes(b"x" * 65537)
    link = checkout / "link"
    link.symlink_to(path)
    for selected in (path, link, Path(checkout)):
        with pytest.raises(ValueError):
            sync_inventory.read_selected_text(selected)


def test_duplicate_nested_settings_and_invalid_role_are_refused(checkout):
    module = load_module("scripts/sync-mpd.py", "mpd_duplicate")
    inventory = checkout / "group_data/@local.py"
    args = Namespace(mpd_config=mpd_file(checkout, "system"), verbose=False)
    for source in (
        "mpd = {'server': {'port': 6600, 'port': 6601}}\n",
        "mpd = {'client': {'enabled': 'yes'}}\n",
        "mpd = None\n",
    ):
        with pytest.raises(ValueError):
            module.collect(checkout, inventory, source, args)
    module = load_module("scripts/sync-storage.py", "storage_duplicate")
    inventory = checkout / "group_data/workstation.py"
    storage_files(checkout)
    args = Namespace(storage_check=["disk"], storage_unit_dir=checkout, verbose=False)
    for source in (
        "storage = {'enabled': 'yes'}\n",
        "storage = {'health_checks': {'disk': False, 'disk': False}}\n",
    ):
        with pytest.raises(ValueError):
            module.collect(checkout, inventory, source, args)


def test_new_collectors_share_sensitive_write_boundary(checkout, monkeypatch, capsys):
    module = load_module("scripts/sync-mpd.py", "mpd_secret_boundary")
    monkeypatch.setattr(sync_inventory, "repository_root", lambda: checkout)
    inventory = checkout / "group_data/@local.py"
    path = mpd_file(checkout, "system")
    secret = "ghp_syntheticFixture9234"
    path.write_text(path.read_text(encoding="utf-8").replace("/srv/music", "/srv/" + secret), encoding="utf-8")
    before = inventory.read_bytes()
    with pytest.raises(SystemExit) as exc:
        sync_inventory.run_sync(module.collect, argv=["--mpd-config", str(path), "--write"], options=module.options)
    assert exc.value.code == 1
    assert inventory.read_bytes() == before
    assert secret not in capsys.readouterr().out
    module = load_module("scripts/sync-storage.py", "storage_secret_boundary")
    inventory = checkout / "group_data/workstation.py"
    storage_files(checkout, device="/dev/disk/by-id/" + secret)
    before = inventory.read_bytes()
    with pytest.raises(SystemExit) as exc:
        sync_inventory.run_sync(module.collect, argv=["--storage-unit-dir", str(checkout),
                                                      "--storage-check", "disk", "--write"], options=module.options)
    assert exc.value.code == 1
    assert inventory.read_bytes() == before
    assert secret not in capsys.readouterr().out
