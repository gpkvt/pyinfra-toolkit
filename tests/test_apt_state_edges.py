"""Cover APT simulation fact parsing and fail-closed change detection."""

import pytest

from helpers import apt_state


class Host:
    def __init__(self, output):
        self.output = output
        self.calls = []

    def get_fact(self, fact, command, **kwargs):
        self.calls.append((fact, command, kwargs))
        return self.output


@pytest.mark.parametrize("output,expected", [
    ("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", False),
    ("1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", True),
    ("0 upgraded, 1 newly installed, 0 to remove and 0 not upgraded.\n", True),
    ("0 upgraded, 0 newly installed, 1 to remove and 0 not upgraded.\n", True),
    ("Inst package (1.0 repo)\n0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", True),
    ("Conf package (1.0 repo)\n0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", True),
    ("Remv package [1.0]\n0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", True),
    ("Purg package [1.0]\n0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", True),
])
def test_apt_change_needed_uses_simulation_summary_and_package_actions(output, expected):
    host = Host(output)
    assert apt_state.apt_change_needed(host, ["package"], present=True) is expected
    assert len(host.calls) == 1
    assert "apt-get -s" in host.calls[0][1]


@pytest.mark.parametrize("present,action", [(True, "install"), (False, "remove")])
def test_apt_change_needed_selects_operation_and_quotes_package_names(present, action):
    host = Host("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n")
    assert not apt_state.apt_change_needed(host, ["package with space", "two"], present=present)
    command = host.calls[0][1]
    assert f"{action} -- 'package with space' two" in command
    assert "Dir::Cache::pkgcache= " in command and "Dir::Cache::srcpkgcache= " in command


@pytest.mark.parametrize("output", [
    "", "simulation failed", "0 upgraded, 0 installed, 0 removed.",
    "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\nUnexpected error",
])
def test_apt_change_needed_fails_closed_on_unrecognized_simulation(output):
    with pytest.raises(RuntimeError, match="Unable to verify APT"):
        apt_state.apt_change_needed(Host(output), ["package"])


def test_apt_change_needed_preserves_fact_kwargs():
    host = Host("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n")
    assert not apt_state.apt_change_needed(host, ["package"], present=False, sudo=True, timeout=30)
    assert host.calls[0][2] == {"sudo": True, "timeout": 30}
