#!/bin/bash
# Called only on a disposable CI VM. Never install a loader or write EFI vars.
set -euo pipefail
test -d /sys/firmware/efi
fixture=$(mktemp -d "$RUNNER_TEMP/esp.XXXXXXXX")
loop=''
cleanup() {
    if [ -n "$loop" ]; then
        losetup --detach "$loop"
    fi
    rm -f -- "$fixture/esp.img"
    rmdir "$fixture"
}
trap cleanup EXIT
image="$fixture/esp.img"
truncate -s 96M "$image"
test -f "$image"
# Only the newly allocated regular file receives a partition table.
printf 'label: gpt\nstart=2048, type=U\n' | sfdisk "$image"
loop=$(losetup --find --show --partscan "$image")
case "$loop" in /dev/loop[0-9]*) ;; *) exit 1 ;; esac
udevadm settle
partition="${loop}p1"
test -b "$partition"
test "$(lsblk -dn -o PKNAME "$partition")" = "$(basename "$loop")"
mkfs.vfat -F 32 "$partition"
export PYINFRA_FIXTURE_PARTITION="$partition"
# /efi is replaced only in the private namespace, never the VM's real ESP.
unshare --mount --propagation private bash -euo pipefail -c '
    mkdir -p /efi
    mount -o uid=0,gid=0,umask=0077 "$PYINFRA_FIXTURE_PARTITION" /efi
    trap "umount /efi" EXIT
    test "$(findmnt -rn -o SOURCE --target /efi)" = "$PYINFRA_FIXTURE_PARTITION"
    mkdir -p /efi/EFI/systemd /efi/loader/entries
    cp /usr/lib/systemd/boot/efi/systemd-bootx64.efi /efi/EFI/systemd/
    printf "%s\n" test-only > /efi/pyinfra-ci-disposable
    printf "default test.conf\ntimeout 5\n" > /efi/loader/loader.conf
    printf "title Linux\nefi /EFI/systemd/systemd-bootx64.efi\n" > /efi/loader/entries/test.conf
    cp /efi/loader/entries/test.conf /efi/loader/entries/other.conf
    "$GITHUB_WORKSPACE/.venv/bin/python" -m pytest -q tests/integration_systemd_boot.py
'
