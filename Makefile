.DEFAULT_GOAL := help

UV ?= uv
PYTHON ?= $(UV) run --extra dev python
PYTEST ?= $(PYTHON) -m pytest
PRE_COMMIT ?= $(UV) run --extra dev pre-commit
PYINFRA ?= $(UV) run pyinfra
MKDOCS ?= $(PYTHON) -m mkdocs

INVENTORY ?= inventory.py
DEPLOY ?= deploy.py
TARGET_ARGS ?= --limit @local
# Set to 0 to install the checkout as it is, without pulling.
UPDATE ?= 1

ifeq ($(INVENTORY),protondrive)
DEPLOY_COMMAND = $(UV) run --no-sync python scripts/config-backup.py run -- pyinfra inventory.py $(DEPLOY)
else
DEPLOY_COMMAND = $(PYINFRA) $(INVENTORY) $(DEPLOY)
endif

.PHONY: help install sync upgrade hooks lint lint-advisory test compile docs docs-web check dry-run deploy manager manager-check

help:
	@echo "Available targets:"
	@echo "  install    Pull, sync dependencies, install and restart Pyinfra Manager (never deploys)"
	@echo "  sync       Install runtime and development dependencies"
	@echo "  upgrade    Resolve and install latest compatible stable dependencies"
	@echo "  hooks      Install pre-commit Git hooks"
	@echo "  lint       Run required pre-commit checks"
	@echo "  lint-advisory  Report advisory Pylint complexity findings"
	@echo "  test       Run pytest with a concise failure report"
	@echo "  docs       Build offline documentation in strict mode"
	@echo "  docs-web   Build documentation for HTTP hosting"
	@echo "  compile    Validate Python and shell syntax"
	@echo "  check      Run required checks and report advisory complexity findings"
	@echo "  dry-run    Preview deployment against selected targets"
	@echo "  deploy     Apply deployment against selected targets"
	@echo "  manager    Build Pyinfra Manager locally"
	@echo "  manager-check  Check the Rust desktop application"

install:
	@if [ -t 1 ]; then clear || true; fi
	@if [ "$(UPDATE)" = 1 ]; then git pull --ff-only; fi
	$(MAKE) sync
	$(MAKE) -C apps/pyinfra-manager install
	@$(MAKE) --no-print-directory -C apps/pyinfra-manager restart

sync:
	$(UV) sync --extra dev

upgrade:
	$(UV) sync --extra dev --upgrade

hooks:
	$(PRE_COMMIT) install

lint:
	$(PRE_COMMIT) run --all-files

lint-advisory:
	git ls-files -z -- '*.py' | xargs -0 -r $(PYTHON) -m pylint \
		--disable=all --enable=R0911,R0912,R0913,R0914,R0915,R0917

test:
	$(PYTEST) tests/ -q -ra --tb=short --junitxml=reports/pytest.xml \
		--cov --cov-report=term-missing --cov-report=xml:reports/coverage.xml

docs:
	$(MKDOCS) build --strict

docs-web:
	$(MKDOCS) build --strict --config-file mkdocs-web.yml

compile:
	$(PYTHON) -m compileall -q tasks helpers scripts files/scripts/translate.py
	sh -n scripts/install.sh
	bash -n files/dehydrated_hook.sh
	find files/scripts -type f ! -name '*.py' ! -path '*/__pycache__/*' -print0 | \
		xargs -0 -r -n1 bash -n

check: lint test compile docs
	@$(MAKE) lint-advisory || printf '%s\n' 'Advisory Pylint findings: review the output above.'

dry-run:
	$(DEPLOY_COMMAND) --dry --diff $(TARGET_ARGS)

deploy:
	$(DEPLOY_COMMAND) --diff $(TARGET_ARGS)

manager:
	$(MAKE) -C apps/pyinfra-manager build

manager-check:
	$(MAKE) -C apps/pyinfra-manager check
