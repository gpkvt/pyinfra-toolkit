"""Regression tests: inventory edits must use the parser's own line and byte positions."""

import ast

import pytest

from conftest import load_module

wizard = load_module("scripts/docker/_common.py", "offset_docker_wizard")
linkwarden = load_module("scripts/sync-linkwarden.py", "offset_linkwarden")
mullvad = load_module("scripts/sync-mullvad-browser.py", "offset_mullvad")
usbguard = load_module("scripts/sync-usbguard.py", "offset_usbguard")
vscodium = load_module("scripts/sync-vscodium.py", "offset_vscodium")

# str.splitlines() breaks at these characters; the Python parser does not.
NON_BREAKING = ["\x0b", "\x0c", "\x1c", "\x85", "\u2028", "\u2029"]


def literal(source, name):
    """Parse edited source and return one top-level literal."""
    return next(ast.literal_eval(node.value) for node in ast.parse(source).body
                if isinstance(node, ast.Assign) and node.targets[0].id == name)


@pytest.mark.parametrize("character", NON_BREAKING)
@pytest.mark.parametrize(("service", "config"), [
    ("adguard_home", {"web_port": 3001}), ("redis", {"port": 6380}),
])
def test_docker_wizard_ignores_characters_python_keeps_on_one_line(character, service, config):
    before, after = f"# note{character}more\n", "timezone = 'Etc/UTC'  # kept\n"
    source = before + "docker = {\n    'redis': {'port': 6379},\n}\n" + after
    updated = wizard.update_config_source(source, service, config)
    assert literal(updated, "docker") == {"redis": {"port": 6379}, service: config}
    assert updated.startswith(before) and updated.endswith(after)
    assert wizard.update_config_source(updated, service, config) == updated


@pytest.mark.parametrize("entry", [
    "'redis': ({'port': 6379})", "'redis': ({'port': 6379}),", "'redis': {'port': 6379}\n    ,",
    "'redis': {'port': 6379}  # one, two", "'redis': {'port': 6379}\n    # one, two",
    "'redis': {'port': 6379},  # note", "'redis': {'port': 6379}",
])
def test_docker_wizard_appends_after_any_valid_last_entry(entry):
    source = f"docker = {{\n    {entry}\n}}\ntimezone = 'Etc/UTC'\n"
    updated = wizard.update_config_source(source, "adguard_home", {"web_port": 3001})
    assert literal(updated, "docker") == {"redis": {"port": 6379}, "adguard_home": {"web_port": 3001}}
    assert literal(updated, "timezone") == "Etc/UTC"


@pytest.mark.parametrize("rendered", ["{'web_port': 1}", "{"])
def test_docker_wizard_refuses_an_edit_that_does_not_match_the_request(monkeypatch, rendered):
    monkeypatch.setattr(wizard, "render_service", lambda *_args: rendered)
    with pytest.raises(wizard.ConfigError, match="could not be edited safely"):
        wizard.update_config_source(
            "docker = {'adguard_home': {'web_port': 3000}}\n", "adguard_home", {"web_port": 3001})


@pytest.mark.parametrize("entry", [
    "{'B\u00fcro': {'icon': 'old.png', 'href': 'https://example.com'}}",
    "{'B\u00fcro': {'href': 'https://example.com'}}",
])
def test_linkwarden_icons_support_non_ascii_names_on_the_same_line(tmp_path, entry):
    config = tmp_path / "host.py"
    config.write_text(
        "# note\u2028more\ndocker = {'homepage': {'services': [{'Caf\u00e9': [" + entry + "]}]}}\n",
        encoding="utf-8")
    assert linkwarden.update_service_icon_references(config, {"B\u00fcro": "new.png"}) is True
    services = literal(config.read_text(encoding="utf-8"), "docker")["homepage"]["services"]
    assert services == [{"Caf\u00e9": [{"B\u00fcro": {"icon": "new.png", "href": "https://example.com"}}]}]
    updated = config.read_bytes()
    assert linkwarden.update_service_icon_references(config, {"B\u00fcro": "new.png"}) is False
    assert config.read_bytes() == updated


@pytest.mark.parametrize("character", NON_BREAKING)
def test_sync_editors_replace_only_their_own_assignment(character):
    before, after = f"# note{character}more\nusername = 'fixture'\n", "timezone = 'Etc/UTC'\n"
    edits = [
        ("mullvad_preferences", "{'a': 1}",
         lambda source: mullvad.replace_assignments(source, {"mullvad_preferences": {"a": 2}})),
        ("usbguard", "{'enabled': False}",
         lambda source: usbguard.update_inventory(source, {"rules": []})),
        ("vscodium", "{'extensions': []}",
         lambda source: vscodium.update_inventory(source, ["publisher.extension"], {})),
    ]
    for name, value, edit in edits:
        source = f"{before}{name} = {value}\n{after}"
        updated = edit(source)
        assert updated != source
        assert updated.startswith(before) and updated.endswith(after)
        assert literal(updated, name) != ast.literal_eval(value)
