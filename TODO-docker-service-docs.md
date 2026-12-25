# Docker service documentation — completion record

All requirements in this ledger were reconciled against the current dispatcher, service task modules, host-data example, encrypted vault example, per-service operator pages, Docker overview and MkDocs navigation.

- [x] DOC-01 Inspect current AGENTS.md, Docker service catalog, dispatcher, configuration example, secret schema, shared option helpers and existing Docker guide.
- [x] DOC-02 Document every configured Docker service with purpose, enablement, supported `@local.py` options/defaults, required/optional vault secrets, integrations and persistent storage. Evidence: `docs/docker/<service>.md` pages; coverage verifies each task page, configuration example, inline option comments, navigation entry and wizard link.
- [x] DOC-03 Document shared maintenance, upgrade, backup/restore, security and retirement behavior without implying data deletion. Evidence: consolidated lifecycle section in `docs/docker-services.md`; retained-data and no-volume-removal guarantees.
- [x] DOC-04 Link the service guide from MkDocs navigation and the existing Docker overview; keep existing detailed integration notes reachable. Evidence: `mkdocs.yml`, `docs/docker.md`, `docs/tasks-overview.md` and `docs/docker-services.md`.
- [x] DOC-05 Add regression coverage that every dispatched service has a documentation section and navigation links resolve. Evidence: `tests/test_website_content.py` verifies task pages and compares the dispatcher service set with the catalog links.
- [ ] DOC-06 Review the full diff and run focused documentation tests/build and repository quality checks where available; open a focused PR and verify CI.

## Verification notes

- Existing per-service coverage checks each task module's page, required headings, Python host-data example, inline option comments, MkDocs navigation entry and wizard link.
- Added a behavioral regression assertion that the documented catalog links exactly match `local.include()` service entries in `tasks/docker_container.py`.
- Removed a duplicated shared lifecycle section; shared guidance now appears once.
- Local checkout and local `make check` availability are not established in this GitHub-only session. CI on the PR head is the required final verification.
