"""Run read-only device validation against the disposable CI LUKS image."""

import os
from pathlib import Path

import pytest

from helpers import crypttab_config as crypt


def test_disposable_luks_mapping(tmp_path):
    uuid = os.environ["PYINFRA_TEST_LUKS_UUID"]
    loop = os.environ["PYINFRA_TEST_LUKS_LOOP"]
    assert loop.startswith("/dev/loop")
    path = tmp_path / "crypttab"
    settings = {"pyinfra-ci-archive": {"uuid": uuid}}
    nodes = crypt.device_nodes(uuid)
    assert nodes[0]["fstype"] == "crypto_LUKS"
    assert crypt.block_identity(loop) == crypt.block_identity("/dev/disk/by-uuid/" + uuid)
    assert crypt.reconcile(path, settings, {})
    assert not path.exists()
    assert crypt.reconcile(path, settings, {}, apply=True)
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert not crypt.reconcile(path, settings, {}, apply=True)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert crypt.discover(path.read_text(encoding="utf-8"), list(settings), crypt.discover_nodes) == crypt.normalize(settings)
    assert not Path("/dev/mapper/pyinfra-ci-archive").exists()
    path.write_text(f"other {loop} none luks,noauto,nofail\n", encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="different crypttab mapping"):
        crypt.reconcile(path, settings, {}, apply=True)
    assert path.read_bytes() == before
