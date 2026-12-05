"""Isolated tests for private configuration backup creation."""
import os
from pathlib import Path
import shutil

import pytest

import manager


@pytest.fixture(name="configuration")
def configuration_fixture(monkeypatch, tmp_path):
    """Provide one disposable configuration and a private state root."""
    monkeypatch.setattr(manager, "ROOT", tmp_path)
    monkeypatch.delenv("PYINFRA_MANAGER_INVENTORY", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    data = tmp_path / "group_data"
    data.mkdir()
    target = data / "node.py"
    target.write_text("feature = True\n", encoding="utf-8")
    target.chmod(0o644)
    return target, tmp_path / "state/pyinfra-manager/backups"


def test_backup_is_private_before_first_write(monkeypatch, configuration):
    """Do not inherit public source permissions, even during the copy."""
    target, directory = configuration
    copy = shutil.copyfileobj
    observed = []

    def inspect(source, destination):
        observed.append(os.fstat(destination.fileno()).st_mode & 0o777)
        copy(source, destination)

    monkeypatch.setattr(manager.shutil, "copyfileobj", inspect)
    backup = Path(manager.backup_config("group_data/node.py"))
    assert observed == [0o600]
    assert backup.parent == directory
    assert backup.read_bytes() == target.read_bytes()
    assert backup.stat().st_mode & 0o777 == 0o600
    assert directory.stat().st_mode & 0o777 == 0o700
    assert target.stat().st_mode & 0o777 == 0o644


def test_failed_backup_does_not_replace_configuration_or_previous_backup(monkeypatch, configuration):
    """An incomplete backup must not permit a configuration write."""
    target, directory = configuration
    previous = Path(manager.backup_config("group_data/node.py"))

    def fail(_source, destination):
        destination.write(b"incomplete")
        raise OSError("synthetic write failure")

    monkeypatch.setattr(manager.shutil, "copyfileobj", fail)
    with pytest.raises(OSError, match="synthetic write failure"):
        manager.save_config("group_data/node.py", "feature = False\n")
    assert target.read_text(encoding="utf-8") == "feature = True\n"
    assert previous.read_bytes() == target.read_bytes()
    assert list(directory.iterdir()) == [previous]


@pytest.mark.parametrize("redirect_parent", [True, False])
def test_backup_refuses_redirected_directory(configuration, tmp_path, redirect_parent):
    """Never copy configuration into a directory chosen through a symlink."""
    target, directory = configuration
    outside = tmp_path / "outside"
    outside.mkdir()
    redirect = directory.parent if redirect_parent else directory
    redirect.parent.mkdir(parents=True)
    redirect.symlink_to(outside, target_is_directory=True)
    with pytest.raises(manager.ManagerError, match="symlinked"):
        manager.backup_config("group_data/node.py")
    assert not list(outside.iterdir())
    assert target.read_text(encoding="utf-8") == "feature = True\n"


def test_backup_directory_migrates_legacy_permissions(configuration):
    """Tighten only the owned backup directory, preserving old backups."""
    target, directory = configuration
    directory.mkdir(parents=True)
    directory.chmod(0o755)
    previous = directory / "old.bak"
    previous.write_bytes(b"previous")
    previous.chmod(0o600)
    assert not manager.save_config("group_data/node.py", target.read_text(encoding="utf-8"))
    assert directory.stat().st_mode & 0o777 == 0o755
    assert list(directory.iterdir()) == [previous]
    backup = Path(manager.backup_config("group_data/node.py"))
    assert directory.stat().st_mode & 0o777 == 0o700
    assert previous.read_bytes() == b"previous"
    assert backup.read_bytes() == target.read_bytes()


@pytest.mark.parametrize("mode", [0o755, 0o775, 0o777])
def test_backup_tightens_owned_legacy_parent_and_child(configuration, mode):
    """Repair legacy umask permissions without modifying existing data."""
    target, directory = configuration
    directory.mkdir(parents=True)
    directory.parent.chmod(mode)
    directory.chmod(mode)
    previous = directory / "old.bak"
    previous.write_bytes(b"previous")
    previous.chmod(0o600)
    state_mode = directory.parent.parent.stat().st_mode
    backup = Path(manager.backup_config("group_data/node.py"))
    assert directory.parent.stat().st_mode & 0o777 == 0o700
    assert directory.stat().st_mode & 0o777 == 0o700
    assert directory.parent.parent.stat().st_mode == state_mode
    assert previous.read_bytes() == b"previous"
    assert previous.stat().st_mode & 0o777 == 0o600
    assert backup.read_bytes() == target.read_bytes()
    assert backup.stat().st_mode & 0o777 == 0o600


def test_backup_refuses_foreign_owned_directory(monkeypatch, configuration):
    """Do not change permissions or write backups in a foreign directory."""
    target, directory = configuration
    directory.mkdir(parents=True)
    directory.parent.chmod(0o755)
    monkeypatch.setattr(manager.os, "getuid", lambda: directory.parent.stat().st_uid + 1)
    with pytest.raises(manager.ManagerError, match="not owned"):
        manager.backup_config("group_data/node.py")
    assert directory.parent.stat().st_mode & 0o777 == 0o755
    assert not list(directory.iterdir())
    assert target.read_text(encoding="utf-8") == "feature = True\n"
