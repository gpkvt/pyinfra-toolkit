# Temporary task ledger: server role

Scope: add an opt-in server role, parallel to the workstation role, focused on UFW firewall policy, WireGuard server interfaces, OpenSSH server hardening and Nginx site configuration.

| ID | Acceptance criteria | Status |
| --- | --- | --- |
| SRV-01 | Inspect existing role dispatch, task selection, preflight, shared UFW/WireGuard/sshd helpers, installer, tests, CI coverage and open PRs; reuse established implementations rather than duplicate them. | Implemented |
| SRV-02 | Add ignored `group_data/server.py` with a tracked, documented example; master and each service default disabled, with inline comments for every option. | Implemented |
| SRV-03 | Integrate the role after mandatory preflight; validate nested mappings and active service settings before operation preparation; preserve partial task selection without unrelated service side effects or duplicate UFW/WireGuard includes. | Implemented; awaiting CI |
| SRV-04 | Firewall: reuse UFW, deny unsolicited incoming traffic, allow outgoing traffic and SSH by default; add HTTP(S) for enabled Nginx and configured WireGuard UDP listener ports; preserve custom rules and fail on ambiguous legacy configuration. | Implemented; awaiting CI |
| SRV-05 | VPN: reuse validated WireGuard configuration and encrypted secrets; enable configured `wg-quick@` services; do not activate workstation client VPN logic for server role. | Implemented; awaiting CI |
| SRV-06 | SSH: install/enable OpenSSH; apply the existing validated hardened sshd preference schema; validate sshd syntax and restart only when the managed policy changes; reject competing sshd preference ownership. | Implemented; awaiting CI |
| SRV-07 | Nginx: install/enable service; manage namespaced site files and symlinks; validate configuration before start/reload; reload only after managed file/link changes; preserve unrelated/default and removed site files. | Implemented; awaiting CI |
| SRV-08 | Update installer, ignore rules, inventory examples, task selection/coverage, documentation and relevant regression tests. | Implemented; awaiting CI |
| SRV-09 | Review complete diff; run focused tests and `make check` where possible; verify latest-head pre-commit and pytest CI; fix failures and repeat. | In progress |
| SRV-10 | Remove this temporary ledger only after implementation, documentation, tests and final CI verification are complete; leave the unmerged PR open unless merge is explicitly authorized. | Pending |
