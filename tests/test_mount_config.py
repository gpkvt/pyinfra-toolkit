"""Test persistent mount planning and discovery without mounting filesystems."""

from types import SimpleNamespace

import pytest

from conftest import load_module
from sync_inventory import assignment
from helpers.mount_config import changes, discover, normalize

DESIRED = {"/mnt/archive": {"source": "UUID=example", "fstype": "ext4", "options": ["defaults", "nofail"], "passno": 2}}
LINE = "UUID=example\t/mnt/archive\text4\tdefaults,nofail\t0\t2"
DEFAULTS = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
DEFAULTS.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": [], "systemd_settings": {}})


def test_changes_only_selected_mounts():
    assert changes(["UUID=root / ext4 defaults 0 1"], DESIRED) == {"/mnt/archive": LINE}
    assert not changes([LINE], DESIRED)
    assert changes(["UUID=example /mnt/archive ext4 nofail 0 2 # retained"], DESIRED) == {
        "/mnt/archive": LINE + " # retained",
    }


@pytest.mark.parametrize("line", ["UUID=other /mnt/archive ext4 defaults,nofail 0 2",
                                  "UUID=example /mnt/archive xfs defaults,nofail 0 2"])
def test_source_and_type_changes_refused(line):
    with pytest.raises(ValueError, match="Refusing"):
        changes([line], DESIRED)


def test_duplicate_and_unsupported_records():
    with pytest.raises(ValueError, match="Duplicate"):
        changes([LINE, LINE], DESIRED)
    assert discover([LINE, "UUID=root / ext4 defaults 0 1",
                     "UUID=other /mnt/unsafe ext4 defaults 0 2", "host:/share /mnt/net nfs credentials=hidden,nofail 0 0"]) == normalize(DESIRED)
    assert not discover([LINE, LINE])


@pytest.mark.parametrize("target,entry", [
    ("/", DESIRED["/mnt/archive"]),
    ("/mnt/../etc", DESIRED["/mnt/archive"]),
    ("/mnt/archive", {**DESIRED["/mnt/archive"], "options": ["defaults"]}),
    ("/mnt/archive", {**DESIRED["/mnt/archive"], "options": ["nofail", "password=SYNTHETIC"]}),
])
def test_invalid_mounts(target, entry):
    with pytest.raises(ValueError):
        normalize({target: entry})


@pytest.mark.parametrize("current,changed", [([], True), ([LINE], False)])
def test_deployment_never_mounts(pyinfra_task_harness, current, changed):
    harness = pyinfra_task_harness
    answers = {("File", "/etc/fstab"): {"user": "root"}, ("FileContents", "/etc/fstab"): current,
               ("FileContents", "/var/lib/pyinfra-toolkit/system-settings.json"): None}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]
    harness.load("system.py", {**DEFAULTS, "mounts": DESIRED})
    assert all(namespace == "files" for namespace, _, _ in harness.calls)
    edits = [kw for _, op, kw in harness.calls if op == "line"]
    assert bool(edits) is changed
    if edits:
        assert edits[0]["replace"] == LINE
        assert edits[0]["path"] == "/etc/fstab"


def test_collector_preserves_existing_inventory(tmp_path):
    module = load_module("scripts/sync-mounts.py", "mount_collector")
    fstab = tmp_path / "fstab"
    fstab.write_text(LINE + "\n", encoding="utf-8")
    inventory = tmp_path / "inventory.py"
    args = SimpleNamespace(fstab_file=fstab, verbose=False, diff=True)
    original = "# unrelated\n"
    updated = module.collect(tmp_path, inventory, original, args)
    assert assignment(updated, "mounts")[0] == normalize(DESIRED)
    assert module.collect(tmp_path, inventory, updated, args) == updated
    assert not inventory.exists()
