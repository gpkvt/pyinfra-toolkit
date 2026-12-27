"""Cover APT periodic configuration parsing and conservative policy rendering."""

import pytest

from helpers import apt_periodic


def test_interval_accepts_supported_day_values_and_always():
    assert apt_periodic.interval(0) == 0
    assert apt_periodic.interval(1) == 1
    assert apt_periodic.interval(3650) == 3650
    assert apt_periodic.interval("always") == "always"


@pytest.mark.parametrize("value", [-1, 3651, True, False, 1.5, "1", "never", None])
def test_interval_rejects_ambiguous_values(value):
    with pytest.raises(ValueError):
        apt_periodic.interval(value)


def test_render_preserves_defaults_and_disables_automatic_reboot():
    assert apt_periodic.render({}) == (
        'APT::Periodic::Update-Package-Lists "1";\n'
        'APT::Periodic::Unattended-Upgrade "1";\n'
        'Unattended-Upgrade::Automatic-Reboot "false";\n')
    assert apt_periodic.render({"update_package_lists_interval": 0,
                                "unattended_upgrade_interval": "always"}) == (
        'APT::Periodic::Update-Package-Lists "0";\n'
        'APT::Periodic::Unattended-Upgrade "always";\n'
        'Unattended-Upgrade::Automatic-Reboot "false";\n')


def test_parse_accepts_only_requested_shell_values_without_evaluation():
    assert apt_periodic.parse("UPDATE='0'\nUPGRADE='always'\n") == {
        "update_package_lists_interval": 0, "unattended_upgrade_interval": "always"}
    assert apt_periodic.QUERY[:2] == ("apt-config", "shell")


@pytest.mark.parametrize("output", [
    "", "UPDATE='1'", "UPDATE='1'\nUPDATE='2'\nUPGRADE='1'",
    "UPDATE='1'\nUPGRADE='1'\nEXTRA='value'", "UPDATE=$(touch /tmp/not-run)",
    "UPDATE='3651'\nUPGRADE='1'", "UPDATE='01'\nUPGRADE='1'",
    "UPDATE='1'\nUPGRADE='1'\n\n", "UPDATE='always'\nUPGRADE='-1'",
])
def test_parse_rejects_missing_duplicate_extra_or_shell_syntax(output):
    with pytest.raises(ValueError):
        apt_periodic.parse(output)
