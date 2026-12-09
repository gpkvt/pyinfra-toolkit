.DEFAULT_GOAL := help

CARGO ?= cargo
CARGO_TARGET_DIR ?= target
export CARGO_TARGET_DIR
PREFIX ?= $(HOME)/.local
DESTDIR ?=

BINARY := $(CARGO_TARGET_DIR)/release/pyinfra-manager
BINDIR := $(DESTDIR)$(PREFIX)/bin
APPLICATIONSDIR := $(DESTDIR)$(PREFIX)/share/applications
METAINFODIR := $(DESTDIR)$(PREFIX)/share/metainfo
ICONDIR := $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps

.PHONY: help build debug run fmt fmt-check type-check lint test check install uninstall clean upgrade

help:
	@echo "Available targets:"
	@echo "  build      Build release executable"
	@echo "  debug      Build debug executable"
	@echo "  run        Build and launch debug executable"
	@echo "  fmt        Format Rust sources"
	@echo "  type-check Check Rust types without building an executable"
	@echo "  lint       Run Clippy"
	@echo "  test       Run Rust tests"
	@echo "  check      Check formatting, lint and tests"
	@echo "  install    Install executable and metadata (default: ~/.local)"
	@echo "  uninstall  Remove installed executable and metadata"
	@echo "  clean      Remove Cargo build artifacts"
	@echo "  upgrade    Update Cargo dependencies"

build:
	$(CARGO) build --locked --release

debug:
	$(CARGO) build --locked

run:
	$(CARGO) run --locked

fmt:
	$(CARGO) fmt --all

fmt-check:
	$(CARGO) fmt --all -- --check

type-check:
	$(CARGO) check --locked --all-targets

lint:
	$(CARGO) clippy --locked --all-targets -- -D warnings

test:
	$(CARGO) test --locked

check: fmt-check lint test

install: build
	install -CDm755 "$(BINARY)" "$(BINDIR)/pyinfra-manager"
	install -CDm644 resources/org.pyinfra.Manager.desktop "$(APPLICATIONSDIR)/org.pyinfra.Manager.desktop"
	install -CDm644 resources/org.pyinfra.Manager.metainfo.xml "$(METAINFODIR)/org.pyinfra.Manager.metainfo.xml"
	install -CDm644 resources/org.pyinfra.Manager.svg "$(ICONDIR)/org.pyinfra.Manager.svg"

uninstall:
	rm -f -- "$(BINDIR)/pyinfra-manager" "$(APPLICATIONSDIR)/org.pyinfra.Manager.desktop" "$(METAINFODIR)/org.pyinfra.Manager.metainfo.xml" "$(ICONDIR)/org.pyinfra.Manager.svg"

clean:
	$(CARGO) clean

upgrade:
	$(CARGO) update
