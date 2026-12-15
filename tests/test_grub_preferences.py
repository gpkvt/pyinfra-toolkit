"""Verify limited GRUB policy staging on disposable configuration paths."""

import subprocess

import pytest

from helpers import portable_preferences as prefs


def test_grub_stage_preview_idempotency_and_preservation(tmp_path):
    base = tmp_path / "grub"
    base.write_text('GRUB_CMDLINE_LINUX_DEFAULT="existing quiet"\n', encoding="utf-8")
    directory = tmp_path / "grub.d"
    directory.mkdir()
    path = directory / "90-pyinfra-toolkit.cfg"
    options = {"timeout": 5, "timeout_style": "menu", "kernel_arguments": ["quiet", "splash"]}
    assert prefs.reconcile(path, "grub", options)
    assert not path.exists()
    assert prefs.reconcile(path, "grub", options, apply=True)
    assert prefs.selected_preferences("grub", path.read_text(encoding="utf-8")) == options
    assert not prefs.reconcile(path, "grub", options, apply=True)
    assert base.read_text(encoding="utf-8") == 'GRUB_CMDLINE_LINUX_DEFAULT="existing quiet"\n'
    result = subprocess.run(["/bin/sh", "-c",
                             '. "$1"; . "$2"; . "$2"; printf "%s|%s|%s" "$GRUB_TIMEOUT" "$GRUB_TIMEOUT_STYLE" "$GRUB_CMDLINE_LINUX_DEFAULT"',
                             "test", str(base), str(path)], check=True, capture_output=True, text=True)
    assert result.stdout == "5|menu|existing quiet splash"


@pytest.mark.parametrize("options", [
    {"timeout": 0}, {"timeout": True}, {"timeout_style": "hidden"},
    {"kernel_arguments": ["init=/bin/sh"]}, {"kernel_arguments": ["quiet", "quiet"]},
    {"kernel_arguments": ["quiet;reboot"]}, {"command": "anything"},
])
def test_invalid_grub_policy(options):
    with pytest.raises(ValueError):
        prefs.normalize({"grub": options})


def test_grub_refuses_missing_base_and_unmanaged_fragment(tmp_path):
    directory = tmp_path / "grub.d"
    directory.mkdir()
    path = directory / "90-pyinfra-toolkit.cfg"
    with pytest.raises(ValueError, match="Existing GRUB"):
        prefs.reconcile(path, "grub", {"timeout": 5}, apply=True)
    assert not path.exists()
    (tmp_path / "grub").write_text("# original\n", encoding="utf-8")
    path.write_text("# unmanaged\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unmanaged"):
        prefs.reconcile(path, "grub", {"timeout": 5}, apply=True)
    assert path.read_text(encoding="utf-8") == "# unmanaged\n"


def test_grub_discovery_never_executes_arbitrary_shell():
    content = prefs.render("grub", {"timeout": 5})
    with pytest.raises(ValueError, match="differs"):
        prefs.selected_preferences("grub", content + "echo unsafe\n")
