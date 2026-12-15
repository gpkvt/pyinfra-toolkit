"""Stage systemd-boot policy on an isolated mounted EFI fixture only."""

from pathlib import Path

from helpers import systemd_boot as boot


def test_disposable_efi_partition():
    esp, xboot = boot.boot_paths()
    # Do not stage anything until real bootctl discovery identifies our fixture.
    assert (esp, xboot) == (Path("/efi"), Path("/boot"))
    for partition in (esp, xboot):
        marker = partition / "pyinfra-ci-disposable"
        assert marker.read_text(encoding="utf-8") == "test-only\n"
    loader = esp / "loader/loader.conf"
    entry = xboot / "loader/entries/test.conf"
    unrelated = esp / "loader/entries/other.conf"
    binary = esp / "EFI/systemd/systemd-bootx64.efi"
    protected = {path: path.read_bytes() for path in (unrelated, binary)}
    desired = {"loader": {"timeout": 12, "editor": False}, "entries": {"test.conf": {"title": "Reviewed Linux"}}}
    before = loader.read_bytes(), entry.read_bytes()
    assert boot.reconcile(desired)
    assert (loader.read_bytes(), entry.read_bytes()) == before
    assert boot.reconcile(desired, apply=True)
    assert boot.discover_loader(loader.read_text(encoding="utf-8")) == {"timeout": 12, "editor": False}
    assert entry.read_text(encoding="utf-8") == "title Reviewed Linux\nefi /EFI/systemd/systemd-bootx64.efi\n"
    assert "default test.conf" in loader.read_text(encoding="utf-8")
    before = loader.read_bytes(), entry.read_bytes()
    assert not boot.reconcile(desired, apply=True)
    assert (loader.read_bytes(), entry.read_bytes()) == before
    assert {path: path.read_bytes() for path in protected} == protected
