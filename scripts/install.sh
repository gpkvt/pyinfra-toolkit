#!/bin/sh
# Bootstrap the toolkit; never execute a deployment from this installer.
{

fail() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<'HELP'
Usage: sh install.sh [--dir PATH] [--dev] [--no-apt]

  --dir PATH  Installation directory (default: ~/pyinfra-toolkit)
  --dev       Include development and documentation dependencies
  --no-apt    Require Git and uv to be installed already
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
    [ "$#" -gt 0 ] || return 0
    [ "$allow_apt" = yes ] || fail "Missing prerequisites: $*. Install them using your distribution's packages."
    command -v apt-get >/dev/null 2>&1 && command -v sudo >/dev/null 2>&1 ||
        fail "Install missing prerequisites using your distribution's packages: $*"
    printf 'Installing missing distribution packages: %s\n' "$*"
    sudo apt-get update </dev/null || fail 'APT update failed.'
    sudo apt-get install -y -- "$@" </dev/null ||
        fail 'APT installation failed. If uv is unavailable, install it from a trusted distribution repository and retry.'
    command -v git >/dev/null 2>&1 && command -v uv >/dev/null 2>&1 ||
        fail 'Git or uv is still unavailable on PATH.'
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
    file_present "$config" && return 0
    # Publish a complete private file without replacing a concurrently created one.
    (
        umask 077
        temporary=$(mktemp "$config.tmp.XXXXXXXX") || exit 1
        trap 'rm -f -- "$temporary"' 0
        cat "$example" > "$temporary" && ln -T -- "$temporary" "$config"
    ) || fail "Could not initialize $config; inspect it before retrying."
    printf 'Created %s (review before deployment)\n' "$config"
}

check_example() {
    file_present "$1" || [ -f "$2" ] || fail "Missing configuration example: $2"
}

seed_secrets() {
    # Coordinate with gpg-vault and Manager; never create a second vault source.
    (
        flock -n -x 9 || fail 'Another vault writer is active or the vault cannot be locked.'
        if file_present secrets.json.gpg; then
            if file_present secrets.json; then
                printf '%s\n' 'Warning: both encrypted and plaintext secrets exist; review the plaintext file securely.' >&2
            fi
            exit 0
        fi
        seed_config secrets.json secrets.json.gpg.example
        printf '%s\n' 'secrets.json is a plaintext working file, not an active vault.' \
            'Remove unused entries and replace placeholders privately, then encrypt before deployment:' \
            '  bash files/scripts/gpg-vault encrypt'
    ) 9<. || fail 'Could not initialize secrets; existing files have not been overwritten.'
}

main() {
    set -eu
    destination=
    dev=no
    allow_apt=yes
    repo=https://github.com/gpkvt/pyinfra-toolkit.git
    while [ "$#" -gt 0 ]; do
        case $1 in
            --dir)
                [ "$#" -ge 2 ] && [ -n "$2" ] || fail '--dir requires a path.'
                destination=$2
                shift
                ;;
            --dev) dev=yes ;;
            --no-apt) allow_apt=no ;;
            -h|--help) usage; return 0 ;;
            *) fail "Unknown option: $1 (see --help)." ;;
        esac
        shift
    done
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
    # Reject unrelated directories before performing package installation.
    if [ -e "$destination" ] || [ -L "$destination" ]; then
        [ -d "$destination" ] && [ ! -L "$destination" ] && [ -e "$destination/.git" ] ||
            fail "Destination exists and is not a toolkit checkout: $destination"
    fi
    install_prerequisites
    if [ -e "$destination" ]; then
        cd "$destination"
        checkout=$(git rev-parse --show-toplevel) || fail 'Invalid Git checkout.'
        [ "$checkout" = "$(pwd -P)" ] || fail 'Destination is not the checkout root.'
        origin=$(git config --get remote.origin.url) || fail 'Checkout has no origin.'
        case $origin in
            "$repo"|https://github.com/gpkvt/pyinfra-toolkit|git@github.com:gpkvt/pyinfra-toolkit.git|git@github.com:gpkvt/pyinfra-toolkit|ssh://git@github.com/gpkvt/pyinfra-toolkit.git|ssh://git@github.com/gpkvt/pyinfra-toolkit) ;;
            *) fail 'Destination is not a checkout of gpkvt/pyinfra-toolkit.' ;;
        esac
        printf 'Using existing checkout (no Git updates): %s\n' "$destination"
    else
        git clone -- "$repo" "$destination" || fail 'Clone failed; check network access and GitHub credentials.'
        cd "$destination"
    fi
    [ -f pyproject.toml ] && [ -f deploy.py ] && [ -f inventory.py ] || fail 'Incomplete toolkit checkout.'
    for config in group_data/@local.py group_data/workstation.py group_data/apt-sync-exclude.txt; do
        check_example "$config" "$config.example"
    done
    if ! file_present secrets.json.gpg; then
        check_example secrets.json secrets.json.gpg.example
    fi
    command -v flock >/dev/null 2>&1 || fail 'flock (util-linux) is required to initialize secrets.'
    # Keep optional development packages already installed in an existing venv.
    set -- sync --inexact
    [ "$dev" = no ] || set -- "$@" --extra dev
    uv "$@" || fail 'Python environment setup failed; check uv and Python requirements, then retry.'
    for config in group_data/@local.py group_data/workstation.py group_data/apt-sync-exclude.txt; do
        seed_config "$config" "$config.example"
    done
    seed_secrets
    printf '\nToolkit ready in %s\n' "$(pwd -P)"
    printf '%s\n' 'Review inventory.py, group_data/@local.py and group_data/workstation.py.' \
        'Review APT sync exclusions and configure encrypted secrets if needed. No deployment has been run.' \
        'From the toolkit directory, preview a local deployment only after reviewing configuration:' \
        '  uv run pyinfra inventory.py deploy.py --limit @local --dry --diff'
}

# The outer compound command must be fully parsed before any installation starts.
main "$@"
}
