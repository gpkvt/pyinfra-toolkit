"""Opt-in Linux file descriptor diagnostics for the test runner."""

import os
import resource

import pytest


def descriptor_count():
    """Count open descriptors, excluding the directory opened by listdir itself."""
    try:
        return len(os.listdir("/proc/self/fd")) - 1
    except OSError:
        return None


def pytest_addoption(parser):
    parser.addoption("--trace-fds", action="store_true", help="Trace test-runner file descriptor counts")


def pytest_configure(config):
    if config.getoption("--trace-fds"):
        config.pluginmanager.register(DescriptorTrace(config), "toolkit-fd-trace")


class DescriptorTrace:
    """Report net descriptor changes without filenames, targets or parameter values."""

    def __init__(self, config):
        self.config = config

    def report(self, message):
        terminal = self.config.pluginmanager.getplugin("terminalreporter")
        if terminal is not None:
            terminal.write_line(f"fd-trace: {message}")

    def snapshot(self, phase):
        count = descriptor_count()
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.report(f"{phase}: open={count if count is not None else 'unavailable'} soft={soft} hard={hard}")

    @pytest.hookimpl(trylast=True)
    def pytest_sessionstart(self):
        self.snapshot("session start")

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item):
        before = descriptor_count()
        try:
            return (yield)
        finally:
            after = descriptor_count()
            if before is not None and after is not None and after != before:
                filename, _, name = item.location
                name = name.split("[", 1)[0]
                self.report(f"{filename}::{name}: {before} -> {after} ({after - before:+d})")

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_sessionfinish(self):
        self.snapshot("before session cleanup")
        try:
            return (yield)
        finally:
            self.snapshot("after session cleanup")
