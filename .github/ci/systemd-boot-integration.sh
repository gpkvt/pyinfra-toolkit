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
truncate -s 192M "$image"
test -f "$image"
# Only the newly allocated regular file receives a partition table.
printf 'label: gpt\nstart=2048, size=196608, type=U\nstart=198656, type=bc13c2ff-59e6-4262-a352-b275fd6f7172\n' | sfdisk "$image"
loop=$(losetup --find --show --partscan "$image")
case "$loop" in /dev/loop[0-9]*) ;; *) exit 1 ;; esac
udevadm settle
partition="${loop}p1"
test -b "$partition"
test "$(lsblk -dn -o PKNAME "$partition")" = "$(basename "$loop")"
boot_partition="${loop}p2"
test -b "$boot_partition"
test "$(lsblk -dn -o PKNAME "$boot_partition")" = "$(basename "$loop")"
mkfs.vfat -F 32 "$partition"
mkfs.vfat -F 32 "$boot_partition"
export PYINFRA_FIXTURE_BOOT_PARTITION="$boot_partition"
export PYINFRA_FIXTURE_PARTITION="$partition"
# Both mounts are replaced only in the private namespace, never on the VM host.
unshare --mount --propagation private bash -euo pipefail -c '
    mkdir -p /efi /boot
    mount -o uid=0,gid=0,umask=0077 "$PYINFRA_FIXTURE_BOOT_PARTITION" /boot
    trap "umount /boot" EXIT
    mount -o uid=0,gid=0,umask=0077 "$PYINFRA_FIXTURE_PARTITION" /efi
    trap "umount /efi; umount /boot" EXIT
    test "$(findmnt -rn -o SOURCE --target /efi)" = "$PYINFRA_FIXTURE_PARTITION"
    test "$(findmnt -rn -o SOURCE --target /boot)" = "$PYINFRA_FIXTURE_BOOT_PARTITION"
    mkdir -p /efi/EFI/systemd /efi/loader/entries /boot/loader/entries
    cp /usr/lib/systemd/boot/efi/systemd-bootx64.efi /efi/EFI/systemd/
    printf "%s\n" test-only > /efi/pyinfra-ci-disposable
    printf "%s\n" test-only > /boot/pyinfra-ci-disposable
    printf "default test.conf\ntimeout 5\n" > /efi/loader/loader.conf
    printf "title Linux\nefi /EFI/systemd/systemd-bootx64.efi\n" > /boot/loader/entries/test.conf
    cp /boot/loader/entries/test.conf /efi/loader/entries/other.conf
    "$GITHUB_WORKSPACE/.venv/bin/python" -m pytest -q tests/integration_systemd_boot.py
'
