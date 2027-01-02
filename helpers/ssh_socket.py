"""Keep a systemd-activated SSH port in step with the sshd configuration."""

import shlex

# Ubuntu derives the addresses of ssh.socket from the sshd configuration, but
# only when systemd reloads its units. Restarting ssh.service keeps the old port.
# An active ssh.socket without the generator has a fixed port and is left alone.
SCRIPT = r"""
set -eu
generator=/usr/lib/systemd/system-generators/sshd-socket-generator

ports() {
    # Every port that sshd is configured to use.
    config=$(sshd -T)
    printf '%s\n' "$config" | sed -n 's/^listenaddress [^ ]*:\([0-9][0-9]*\).*/\1/p' | sort -u
}

listeners() { ss -Hltnp "sport = :$1"; }

leftovers() {
    # Listeners that an earlier start of ssh.service left behind keep the old port
    # open. Sessions are separate processes with another title and never match.
    main=$(systemctl show ssh.service --property=MainPID --value)
    group=$(systemctl show ssh.service --property=ControlGroup --value)
    for pid in $(cat "/sys/fs/cgroup${group:-/system.slice/ssh.service}/cgroup.procs" 2>/dev/null); do
        [ "$pid" != "$main" ] || continue
        title=$(tr '\0' ' ' 2>/dev/null <"/proc/$pid/cmdline") || continue
        case $title in "sshd: "*"[listener]"*) echo "$pid" ;; esac
    done
}

current() {
    [ -z "$(leftovers)" ] || return 1
    configured=$(systemctl show ssh.socket --property=Listen)
    for port in $wanted; do
        case $configured in *":$port (Stream)"*) ;; *) return 1 ;; esac
        # systemd (PID 1) owns the listeners of an active socket unit.
        case $(listeners "$port") in *pid=1,*) ;; *) return 1 ;; esac
    done
}

if [ ! -x "$generator" ] || ! systemctl is-active --quiet ssh.socket; then
    echo current
    exit 0
fi
wanted=$(ports)
[ -n "$wanted" ] || { echo "Cannot determine the configured SSH port" >&2; exit 1; }
if current; then
    echo current
    exit 0
fi
if [ "$1" = status ]; then
    echo needed
    exit 0
fi
# A failed restart would leave the host without SSH, so check the ports first.
# The restart releases a port that ssh.service has opened itself.
service=$(systemctl show ssh.service --property=MainPID --value)
for port in $wanted; do
    used=$(listeners "$port")
    case $used in
        ''|*pid=1,*|*"pid=$service,"*) ;;
        *) echo "Port $port is used by another program; ssh.socket was not changed:" >&2
           printf '%s\n' "$used" >&2
           exit 1 ;;
    esac
done
systemctl daemon-reload
# Restart both, so that the service keeps running for the next deployment.
systemctl restart ssh.socket ssh.service
for pid in $(leftovers); do
    kill "$pid" 2>/dev/null || true
done
for _ in 1 2 3 4 5 6 7 8 9 10; do
    [ -n "$(leftovers)" ] || break
    sleep 0.5
done
current || {
    echo "ssh.socket does not listen on the configured port, or an old sshd still runs;" \
         "check /etc/systemd/system/ssh.socket.d and systemctl status ssh.service" >&2
    exit 1
}
"""


def socket_command(action):
    """Return the command that inspects (status) or updates (apply) ssh.socket."""
    return shlex.join(["/bin/sh", "-c", SCRIPT, "sh", action])


def socket_needs_update(host):
    """Report whether ssh.socket misses a configured port; a failed check counts as needed."""
    success, output = host.run_shell_command(
        socket_command("status"), _sudo=True, print_input=False, print_output=False,
    )
    return not success or output.stdout.strip() != "current"
