#!/bin/sh
# Bootstrap the toolkit; never execute a deployment from this installer.
{

init_ui() {
    accent= green= yellow= red= reset=
    if [ "$color" = auto ] && [ -t 1 ] && [ -t 2 ] &&
        [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR:-}" ]; then
        accent=$(printf '\033[1;36m')
        green=$(printf '\033[32m')
        yellow=$(printf '\033[33m')
        red=$(printf '\033[31m')
        reset=$(printf '\033[0m')
    fi
}

stage() {
    printf '\n%s[%s/5] %s%s\n' "$accent" "$1" "$2" "$reset"
}

status() {
    case $1 in
        OK|NEW) tone=$green ;;
        WARN) tone=$yellow ;;
        *) tone=$accent ;;
    esac
    printf '  %s%-8s%s %s\n' "$tone" "$1" "$reset" "$2"
}

fail() {
    printf '  %sERROR%s    %s\n' "$red" "$reset" "$*" >&2
    exit 1
}

# Paths are ordinary user input; do not allow them to inject terminal controls.
display_path() {
    printf '%s' "$1" | LC_ALL=C tr '\000-\037\177' '?'
}

usage() {
    cat <<'HELP'
Usage: sh install.sh [--dir PATH] [--dev] [--no-apt] [--no-color] [--proton-inventory PATH] [--remote-only]

  --dir PATH  Installation directory (default: ~/pyinfra-toolkit)
  --dev       Include development and documentation dependencies
  --no-apt    Require Git and uv to be installed already
  --no-color  Disable installer colors (also honors NO_COLOR)
  --proton-inventory PATH  Restore configuration from Proton Drive using private settings
  --remote-only  Use Proton Drive directly; do not retain inventory or vault in checkout
  --help      Show this help and exit

Missing configuration and a plaintext placeholder secrets template are initialized.
Existing toolkit checkouts, configuration and vaults are preserved. No deployment runs.
HELP
}

install_prerequisites() {
    # The only possible system changes are installation of missing prerequisites.
    set --
    command -v git >/dev/null 2>&1 || set -- "$@" git
    command -v uv >/dev/null 2>&1 || set -- "$@" uv
    if [ "$#" -eq 0 ]; then
        status OK 'Git and uv are available.'
        return 0
    fi
    [ "$allow_apt" = yes ] || fail "Missing prerequisites: $*. Install them using your distribution's packages."
    command -v apt-get >/dev/null 2>&1 && command -v sudo >/dev/null 2>&1 ||
        fail "Install missing prerequisites using your distribution's packages: $*"
    status RUN "Installing missing distribution packages: $*"
    sudo apt-get update </dev/null || fail 'APT update failed.'
    sudo apt-get install -y -- "$@" </dev/null ||
        fail 'APT installation failed. If uv is unavailable, install it from a trusted distribution repository and retry.'
    command -v git >/dev/null 2>&1 && command -v uv >/dev/null 2>&1 ||
        fail 'Git or uv is still unavailable on PATH.'
    status OK 'Git and uv are available.'
}

file_present() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        [ -f "$1" ] || fail "Not a regular file: $1"
        return 0
    fi
    return 1
}

seed_config() {
    config=$1
    example=$2
    if file_present "$config"; then
        status KEEP "$config"
        return 0
    fi
    # Publish a complete private file without replacing a concurrently created one.
    (
        umask 077
        temporary=$(mktemp "$config.tmp.XXXXXXXX") || exit 1
        trap 'rm -f -- "$temporary"' 0
        cat "$example" > "$temporary" && ln -T -- "$temporary" "$config"
    ) || fail "Could not initialize $config; inspect it before retrying."
    status NEW "$config"
}

check_example() {
    file_present "$1" || [ -f "$2" ] || fail "Missing configuration example: $2"
}

seed_secrets() {
    # Coordinate with gpg-vault and Manager; never create a second vault source.
    (
        flock -n -x 9 || fail 'Another vault writer is active or the vault cannot be locked.'
        if file_present secrets.json.gpg; then
            status KEEP 'secrets.json.gpg (encrypted vault)'
            if file_present secrets.json; then
                status WARN 'Both encrypted and plaintext secrets exist; review the plaintext file securely.' >&2
            fi
            exit 0
        fi
        seed_config secrets.json secrets.json.gpg.example
        status WARN 'Plaintext template only; not an active vault.'
    ) 9<. || fail 'Could not initialize secrets; existing files have not been overwritten.'
}

summary() {
    printf '\n%sInstallation complete%s\n' "$accent" "$reset"
    status OK "Location: $(display_path "$(pwd -P)")"
    status OK 'Python environment and configuration are ready for review.'
    status OK 'No deployment has been run.'
    printf '\n%sNext steps%s\n' "$accent" "$reset"
    if [ "$remote_only" = yes ]; then
        printf '%s\n' '  Review remote inventory before deployment:' \
            '     uv run --no-sync python scripts/config-backup.py run -- sh' \
            '  Preview: make dry-run INVENTORY=protondrive' \
            '  Edit and publish: uv run --no-sync python scripts/config-backup.py run --publish -- sh'
        return
    fi
    printf '%s\n' '  From the installation directory:' \
        '  1. Review inventory.py and group_data/@local.py, workstation.py, server.py and apt-sync-exclude.txt.'
    if [ -f secrets.json.gpg ]; then
        printf '%s\n' '  2. Review the existing encrypted vault if needed.'
        if [ -f secrets.json ]; then
            printf '%s\n' '     Resolve the existing plaintext file securely before editing the vault.'
        else
            printf '%s\n' '     bash files/scripts/gpg-vault edit'
        fi
    else
        printf '%s\n' '  2. Remove unused entries and replace placeholders in secrets.json privately.' \
            '     Encrypt the file if secrets are needed:' \
            '     bash files/scripts/gpg-vault encrypt'
    fi
    printf '%s\n' '  3. Preview a local deployment only after reviewing configuration:' \
        '     uv run pyinfra inventory.py deploy.py --limit @local --dry --diff'
}

main() {
    set -eu
    destination=
    dev=no
    proton_settings=
    remote_only=no
    allow_apt=yes
    color=never
    init_ui
    color=auto
    repo=https://github.com/gpkvt/pyinfra-toolkit.git
    while [ "$#" -gt 0 ]; do
        case $1 in
            --dir)
                [ "$#" -ge 2 ] && [ -n "$2" ] || fail '--dir requires a path.'
                destination=$2
                shift
                ;;
            --proton-inventory)
                [ "$#" -ge 2 ] && [ -n "$2" ] || fail '--proton-inventory requires a settings path.'
                proton_settings=$2
                shift
                ;;
            --remote-only) remote_only=yes ;;
            --dev) dev=yes ;;
            --no-apt) allow_apt=no ;;
            --no-color) color=never ;;
            -h|--help) usage; return 0 ;;
            *) fail "Unknown option: $(display_path "$1") (see --help)." ;;
        esac
        shift
    done
    init_ui
    if [ "$remote_only" = yes ] && [ -z "$proton_settings" ]; then
        fail '--remote-only requires --proton-inventory PATH.'
    fi
    if [ -n "$proton_settings" ]; then
        case $proton_settings in
            /*) ;;
            *) proton_settings=$(pwd -P)/$proton_settings ;;
        esac
    fi
    uid=$(id -u)
    [ "$uid" != 0 ] || fail 'Run as your normal user, not root or sudo.'
    if [ -z "$destination" ]; then
        [ -n "${HOME:-}" ] || fail 'HOME is unset; specify --dir.'
        destination=$HOME/pyinfra-toolkit
    fi
    case $destination in
        /*) ;;
        *) destination=$(pwd -P)/$destination ;;
    esac
    shown_destination=$(display_path "$destination")
    printf '%spyinfra-toolkit%s  /  Installer\n' "$accent" "$reset"
    status INFO "Location: $shown_destination"
    if [ "$dev" = yes ]; then
        status INFO 'Profile: runtime + development'
    else
        status INFO 'Profile: runtime'
    fi
    # Reject unrelated directories before performing package installation.
    if [ -e "$destination" ] || [ -L "$destination" ]; then
        [ -d "$destination" ] && [ ! -L "$destination" ] && [ -e "$destination/.git" ] ||
            fail "Destination exists and is not a toolkit checkout: $shown_destination"
    fi
    stage 1 'System prerequisites'
    install_prerequisites
    stage 2 'Toolkit checkout'
    if [ -e "$destination" ]; then
        cd "$destination"
        checkout=$(git rev-parse --show-toplevel) || fail 'Invalid Git checkout.'
        [ "$checkout" = "$(pwd -P)" ] || fail 'Destination is not the checkout root.'
        origin=$(git config --get remote.origin.url) || fail 'Checkout has no origin.'
        case $origin in
            "$repo"|https://github.com/gpkvt/pyinfra-toolkit|git@github.com:gpkvt/pyinfra-toolkit.git|git@github.com:gpkvt/pyinfra-toolkit|ssh://git@github.com/gpkvt/pyinfra-toolkit.git|ssh://git@github.com/gpkvt/pyinfra-toolkit|git@github.com-gpkvt.pyinfra-toolkit:gpkvt/pyinfra-toolkit.git) ;;
            *) fail 'Destination is not a checkout of gpkvt/pyinfra-toolkit.' ;;
        esac
        status KEEP 'Existing checkout (no Git updates).'
    else
        status RUN 'Cloning repository...'
        git clone -- "$repo" "$destination" || fail 'Clone failed; check network access and GitHub credentials.'
        cd "$destination"
        status NEW 'Repository cloned.'
    fi
    [ -f pyproject.toml ] && [ -f deploy.py ] && [ -f inventory.py ] || fail 'Incomplete toolkit checkout.'
    if [ -e .pyinfra-remote-inventory ] || [ -L .pyinfra-remote-inventory ]; then
        if [ -z "$proton_settings" ]; then
            remote_only=yes
        fi
    fi
    if [ -z "$proton_settings" ] && [ "$remote_only" = no ]; then
        for config in group_data/@local.py group_data/workstation.py group_data/server.py group_data/apt-sync-exclude.txt; do
            check_example "$config" "$config.example"
        done
        if ! file_present secrets.json.gpg; then
            check_example secrets.json secrets.json.gpg.example
        fi
        command -v flock >/dev/null 2>&1 || fail 'flock (util-linux) is required to initialize secrets.'
    fi
    stage 3 'Python environment'
    status RUN 'Synchronizing dependencies with uv...'
    # Keep optional development packages already installed in an existing venv.
    set -- sync --inexact
    [ "$dev" = no ] || set -- "$@" --extra dev
    uv "$@" || fail 'Python environment setup failed; check uv and Python requirements, then retry.'
    status OK 'Dependency synchronization complete.'
    stage 4 'Configuration'
    if [ -n "$proton_settings" ] || [ "$remote_only" = yes ]; then
        action=restore
        [ "$remote_only" = no ] || action=remote-only
        set -- run --no-sync python scripts/config-backup.py
        if [ -n "$proton_settings" ]; then
            set -- "$@" --settings "$proton_settings"
        fi
        uv "$@" "$action" || fail 'Proton Drive configuration recovery failed; no placeholders were initialized.'
        status OK 'Proton Drive configuration verified.'
        stage 5 'Secrets'
        if [ "$remote_only" = yes ]; then
            status KEEP 'Encrypted vault remains in Proton Drive.'
        else
            status KEEP 'Recovered encrypted vault.'
        fi
    else
        for config in group_data/@local.py group_data/workstation.py group_data/server.py group_data/apt-sync-exclude.txt; do
            seed_config "$config" "$config.example"
        done
        stage 5 'Secrets'
        seed_secrets
    fi
    summary
}

# The outer compound command must be fully parsed before any installation starts.
main "$@"
}
