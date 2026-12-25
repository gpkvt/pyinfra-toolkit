# TODO: Docker MQTT, DNS, SSH and intrusion prevention

## Scope and acceptance

- [x] Read current repository AGENTS.md and inspect Docker task/helper/dispatcher patterns, tests, examples and documentation.
- [x] Add opt-in Docker service modules for Mosquitto MQTT, DNSCrypt Proxy, Dropbear SSH and Fail2ban; retain standard shared service lifecycle and direct partial task selection.
- [x] Use host bind mounts under `~/.docker/<service>/`, never named volumes; no automated deletion of persistent data.
- [x] Default to least exposure: Mosquitto authentication enabled and localhost-bound; DNSCrypt localhost-bound with TCP/UDP; Dropbear localhost-bound, public-key-only access, no password secrets; Fail2ban host networking with narrowly scoped NET_ADMIN/NET_RAW, read-only host log mounts and persistent jail config.
- [x] Keep all non-secret config validated against injection / unsafe Compose values; store any credentials in encrypted host secrets and private env only.
- [x] Add helper tests for defaults, overrides, validation and secret handling, plus dispatcher coverage.
- [x] Add commented host-data examples, encrypted vault example if needed, individual operator docs, Docker catalog/nav/endpoint/task reference and changelog.
- [ ] Review complete changes and run focused tests, syntax, pre-commit, pytest and documentation build where possible; verify CI against latest PR head (local clone unavailable; GitHub pytest/pre-commit currently running).
- [x] Update PR #764 with scope and risk notes. Final check results to be updated after CI. No merge authorized.

## Implementation notes

- Mosquitto uses official `eclipse-mosquitto` image and explicit persistent config/data/log directories. Its config defaults to loopback listener and password-file auth; do not enable anonymous access.
- DNSCrypt Proxy uses `klutchell/dnscrypt-proxy` (multiarch project image) with service listening on container 5053; host ports default to loopback 5353 TCP/UDP to avoid taking over host port 53. DNS server must be configured manually as resolver.
- Dropbear uses `tozd/dropbear:alpine-322`, persistent host keys and SSH authorized-key config; host port loopback 2222, container 22. Require explicit public key and no default account/password.
- Fail2ban uses `ghcr.io/crazy-max/fail2ban:latest`, host networking and NET_ADMIN/NET_RAW because jail actions alter host firewall; mounts host /var/log read-only, enables no jail by default, operator adds reviewed jail configs in persistent data. Strong explicit security warning; not silently active/ban-capable by default.
