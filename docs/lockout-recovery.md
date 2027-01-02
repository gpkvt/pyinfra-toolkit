# Lockout recovery

Use this guide if a deployment of the SSH, firewall, Fail2ban, sudo or USBGuard configuration has cut off your access. Read [Before a risky deployment](#before-a-risky-deployment) before you need the rest.

**Correct the inventory before the next deployment.** The commands below repair the target only. The next deployment applies the same configuration again until the host or group data is changed.

## Find the cause

Keep any SSH session that still works. Do not log out to test; open a second connection instead.

| Symptom | Likely cause | Continue with |
| --- | --- | --- |
| SSH times out | UFW drops the connection, or the host or network is down | [Firewall](#firewall) |
| SSH reports `Connection refused` | sshd is stopped or uses another port, or Fail2ban has banned your address | [SSH](#ssh), [Fail2ban](#fail2ban) |
| SSH works from another address only | Fail2ban ban or a source-specific firewall rule | [Fail2ban](#fail2ban), [Firewall](#firewall) |
| SSH reports `Permission denied (publickey)` | Key missing, or root or password login disabled | [SSH](#ssh) |
| Login works, but `sudo` is refused | Changed or removed sudoers rules | [sudo](#sudo) |
| Keyboard, mouse or USB network adapter stopped working | USBGuard blocks the device | [USBGuard](#usbguard) |

## Get a shell

Use the first option that works:

1. An SSH session that is still open, or a connection from another address.
2. The optional [Dropbear](dropbear.md) endpoint, if it was configured and its port is open in the firewall.
3. The local console, or the provider's serial, VNC or KVM console. SSH and firewall policy do not affect console logins, but the account needs a password.
4. A one-time boot parameter that skips the blocking service. See below.
5. A live or rescue system. See below.

### Skip a service for one boot

This helps if USBGuard blocks the keyboard. The boot menu normally still accepts it, because USBGuard is not running yet.

1. Restart the machine and open the boot menu. For GRUB, hold Shift (BIOS) or press Esc (UEFI) during startup.
2. Select the normal entry and press `e`.
3. Append the parameter for the affected service to the line starting with `linux`. In systemd-boot, append it to the options line:

    ```text
    systemd.mask=usbguard.service
    ```

    Use `systemd.mask=ufw.service` for the firewall. Both parameters can be combined.

4. Boot with Ctrl+X or F10 in GRUB, or Enter in systemd-boot.

The parameter applies to this boot only. Repair the configuration before restarting. Editing is unavailable if the boot loader is password-protected or if `editor` is disabled in the [systemd-boot settings](system.md#systemd-boot-policy); use a live system instead.

### Use a live or rescue system

Boot the live or rescue system, unlock encrypted volumes if necessary, and mount the installed root file system at `/mnt`. Then change only what is needed:

```bash
# Firewall: do not enable UFW at boot
sudo sed -i 's/^ENABLED=.*/ENABLED=no/' /mnt/etc/ufw/ufw.conf
```

```bash
# USBGuard: do not start the daemon at boot
sudo systemctl --root=/mnt disable usbguard.service
```

```bash
# SSH: set the managed policy aside
sudo mv /mnt/etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf{,.disabled}
```

Unmount the file system and restart into the installed system.

## SSH

The server role writes its policy to `/etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf`. It disables password and root login by default.

Check the effective policy, the listening port and the log:

```bash
sudo sshd -T | grep -E '^(port|permitrootlogin|passwordauthentication|pubkeyauthentication) '
```

```bash
sudo ss -tlnp
```

```bash
sudo journalctl -u ssh -n 50
```

### Restore a missing key

`ssh_authorized_keys` **removes every key that is not listed** for a configured user. Dropbear replaces `/root/.ssh/authorized_keys` completely. Run this as the affected user, with your own public key:

```bash
install -d -m 700 ~/.ssh
echo 'ssh-ed25519 AAAA... admin@host' >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

Then add the key to `ssh_authorized_keys`, or to `dropbear["authorized_keys"]` for root if Dropbear is enabled.

### Set the managed policy aside

If the policy itself is the problem, for example because you can only log in as root or with a password:

```bash
sudo mv /etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf{,.disabled}
sudo sshd -t && sudo systemctl restart ssh
```

If the policy changed the port, also follow [the port steps](#the-port-does-not-change).

The distribution's settings and any other drop-ins apply again. They may allow password login, so treat this as temporary. Files not ending in `.conf` are ignored.

In the inventory, create a user with a working key and `sudo` access and set it as `ssh_user`. For key-based root login, set `PermitRootLogin` to `prohibit-password` in `server["ssh"]["options"]`. The toolkit does not support enabling password login; set `server["ssh"]["enabled"]` to `False` if you depend on it.

### The port does not change

On systems where systemd opens the SSH port, such as Ubuntu 24.04, restarting `ssh` is not enough to apply a changed `Port`. The server role also updates `ssh.socket`. After a manual change, or if a deployment stopped early, do it yourself. This command prints `enabled` on those systems:

```bash
systemctl is-enabled ssh.socket
```

If so, apply the new port with:

```bash
sudo systemctl daemon-reload
sudo systemctl restart ssh.socket
```

If the port still does not change, look for local overrides in `/etc/systemd/system/ssh.socket.d/`. Keep the old port open in the firewall until a login on the new port works.

## Firewall

Turn off UFW to regain access. This removes its protection until it is enabled again:

```bash
sudo ufw disable
```

Review the configured rules. `ufw show added` also works while UFW is disabled:

```bash
sudo ufw show added
```

Common causes:

- **SSH is not allowed.** The server role adds an SSH rule automatically. A top-level `ufw` mapping does not; it needs `"ssh": "Allow"`.
- **SSH uses another port.** The server role opens the port set in `server["ssh"]["options"]`, unless another rule mentions it. An explicit `"ssh": "Allow"` opens port 22 only. Use `"ssh": {"action": "Allow", "rule": "2222/tcp"}` for port 2222.
- **An old rule still applies.** Removing a rule from the inventory does not remove it from the target, and the first matching rule wins. Delete it manually.

Allow the port that sshd really uses, remove conflicting rules and enable UFW again:

```bash
sudo ufw allow 22/tcp
```

```bash
sudo ufw delete deny from 192.0.2.10
```

```bash
sudo ufw enable
```

Replace the port and the example address. Open a second SSH connection to verify access before closing the current session.

## Fail2ban

A ban ends by itself after `bantime`, one hour by default. Restarting the service does not reliably lift it, because bans are stored. Connect from another address or use the console:

```bash
sudo fail2ban-client status sshd
```

```bash
sudo fail2ban-client unban 192.0.2.10
```

Replace the example with your address as seen by the server. Add trusted administrator addresses to `fail2ban["ignoreip"]`, and remove failing logins such as old keys in an SSH agent. See [Fail2ban](fail2ban.md).

## sudo

The toolkit writes `sudoers_rules` to `/etc/sudoers.d/99-local`. An empty list removes the managed file and its rules. The syntax is checked before installation, but a valid rule can still remove access you need.

Use a root shell, for example from the console, root SSH or a live system, and edit the file safely:

```bash
visudo -f /etc/sudoers.d/99-local
```

If the account lost its group membership, add it again and log in anew:

```bash
usermod -aG sudo USERNAME
```

Update `sudoers_rules` in the inventory to match.

## USBGuard

USBGuard decides which USB devices may be used. Built-in laptop keyboards are often not USB devices and keep working. Otherwise connect through SSH or [skip the service for one boot](#skip-a-service-for-one-boot).

### If you have a shell

List blocked devices, then allow the right one by its number:

```bash
sudo usbguard list-devices -b
```

```bash
sudo usbguard allow-device NUMBER
```

This lasts until the device is reconnected or the daemon restarts. A device with the target `reject` is removed from the system and must be reconnected first.

**Stopping USBGuard does not release blocked devices.** The USB controllers keep blocking new devices after the daemon stops. To remove the restriction, disable the service and restart the machine:

```bash
sudo systemctl disable usbguard
sudo systemctl reboot
```

### Create a working policy

Connect only devices you trust. Write the policy to a separate file first, because the command can fail and would otherwise leave an empty policy:

```bash
sudo sh -c 'umask 077; usbguard generate-policy > /root/usbguard-rules.new' && sudo cat /root/usbguard-rules.new
```

Check that the keyboard, hubs, USB controllers and any USB network adapter are listed with `allow`. Then install the policy:

```bash
sudo install -m 600 /root/usbguard-rules.new /etc/usbguard/rules.conf
```

Restart the machine if you skipped USBGuard for this boot, or restart only the service:

```bash
sudo systemctl restart usbguard
```

Copy the same rules to `usbguard["rules"]`. Otherwise the next deployment restores the blocking policy.

## After recovery

1. Correct the host or group data.
2. Preview the result for this host only:

    ```bash
    pyinfra inventory.py deploy.py --limit HOSTNAME --dry --diff
    ```

3. Follow the steps in the next section and deploy.
4. Verify a new login, `sudo` and USB devices before closing the working session.
5. Delete temporary files such as `00-pyinfra-toolkit.conf.disabled`.

## Before a risky deployment

- Test console or out-of-band access, including the password of the console account.
- Keep an SSH session open during the deployment.
- Verify key-based login and `sudo` for the deployment user. The server role disables root login by default, so **do not enable it while `ssh_user` is `root`**, unless `PermitRootLogin` is overridden.
- Ensure your key is installed before the server role disables passwords. During a deployment, the SSH policy is applied before `ssh_authorized_keys`.
- Add your administration addresses to `fail2ban["ignoreip"]`.
- Generate the USBGuard policy on the target with all required devices connected.
- Change SSH, firewall and USBGuard settings in separate deployments.

### Schedule an automatic rollback

A timer on the target can undo the change if you lose access. Start it just before deploying, and allow enough time for the deployment and your test.

For the firewall:

```bash
sudo systemd-run --unit=ufw-rollback --on-active=15min /usr/sbin/ufw disable
```

For the SSH policy:

```bash
sudo systemd-run --unit=ssh-rollback --on-active=15min /bin/sh -c 'mv /etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf /etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf.disabled; systemctl daemon-reload; systemctl try-restart ssh.socket; systemctl restart ssh'
```

Cancel the timer once a new login works:

```bash
sudo systemctl stop ufw-rollback.timer
```

```bash
sudo systemctl stop ssh-rollback.timer
```

The timer does not survive a restart. After a rollback, the firewall is off or the hardened SSH policy is inactive until you deploy a corrected configuration. The SSH rollback does not restore deleted keys.
