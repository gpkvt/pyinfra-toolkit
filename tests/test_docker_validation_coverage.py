"""Behavioral tests for strict Docker wizard secret and option validation."""

import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "docker" / "_validation.py"
SPEC = importlib.util.spec_from_file_location("docker_wizard_validation", SCRIPT)
validation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validation)

ARGON = "$argon2id$v=19$m=65540,t=3,p=4$synthetic"
BCRYPT = "$2y$12$synthetic"


@pytest.mark.parametrize("document", ["{synthetic-private", b"\xff\xfe\xfa", ""])
def test_invalid_vault_json_is_reported_without_content(document):
    with pytest.raises(validation.ConfigError, match="not valid JSON") as error:
        validation.parse_secrets(document)
    assert "synthetic-private" not in str(error.value)


@pytest.mark.parametrize("document", ["[]", "null", '"synthetic"', "1"])
def test_vault_root_must_be_an_object(document):
    with pytest.raises(validation.ConfigError, match="root must be a JSON object"):
        validation.parse_secrets(document)


def test_nested_duplicate_vault_keys_are_rejected():
    with pytest.raises(validation.ConfigError, match="duplicate JSON keys"):
        validation.parse_secrets('{"hosts": {"one": {}, "one": {}}}')


@pytest.mark.parametrize(("document", "message"), [
    ({"hosts": {}, "docker": {}}, "mix legacy flat secrets"),
    ({"hosts": []}, "hosts section must be an object"),
    ({"hosts": {"server": "synthetic"}}, "host secret scope must be an object"),
    ({"hosts": {"server": {"docker": []}}}, "docker secret scope must be an object"),
    ({"docker": "synthetic"}, "docker secret scope must be an object"),
])
def test_malformed_vault_scopes_are_rejected_unchanged(document, message):
    original = json.dumps(document)
    with pytest.raises(validation.ConfigError, match=message):
        validation.secret_scope(document, "server")
    assert json.dumps(document) == original


@pytest.mark.parametrize("document", [{}, {"shared": {"docker": {"redis": {}}}}])
def test_modern_scope_is_created_for_the_selected_host_only(document):
    shared = json.dumps(document.get("shared"))
    validation.secret_scope(document, "server")["redis"] = {"password": "synthetic"}
    assert document["hosts"] == {"server": {"docker": {"redis": {"password": "synthetic"}}}}
    assert json.dumps(document.get("shared")) == shared


def test_existing_scopes_are_returned_in_place():
    legacy = {"docker": {"redis": {}}, "other": "kept"}
    assert validation.secret_scope(legacy, "server") is legacy["docker"]
    assert set(legacy) == {"docker", "other"}
    modern = {"hosts": {"server": {"docker": {"redis": {}}}, "peer": {}}}
    assert validation.secret_scope(modern, "server") is modern["hosts"]["server"]["docker"]
    assert modern == {"hosts": {"server": {"docker": {"redis": {}}}, "peer": {}}}


def test_generated_values_follow_their_declared_format():
    assert len(bytes.fromhex(validation.generate_value({"kind": "hex", "size": 24}))) == 24
    validation.validate_secret(
        "redis", ["password"], validation.generate_value({"kind": "urlsafe", "size": 24}))
    prefix, encoded = validation.generate_value({"kind": "laravel"}).split(":")
    assert prefix == "base64"
    assert len(validation.base64.b64decode(encoded, validate=True)) == 32
    with pytest.raises(validation.ConfigError, match="issuing application"):
        validation.generate_value({"kind": "external", "size": 32})


@pytest.mark.parametrize("value", [None, 7, "", "private\nvalue", "private\rvalue", "private\x00value"])
def test_non_text_empty_and_multiline_secrets_are_rejected(value):
    with pytest.raises(validation.ConfigError, match="Invalid value for secrets.docker.nextcloud.db.password") as error:
        validation.validate_secret("nextcloud", ["db", "password"], value)
    assert "private" not in str(error.value)


@pytest.mark.parametrize("value", [
    "private'value", 'private"value', "private\\value", "private\\", "private\\\\value",
])
@pytest.mark.parametrize(("service", "name"), [("nextcloud", "password"), ("timetagger", "credentials")])
def test_characters_refused_by_deployment_are_refused_by_the_wizard(service, name, value):
    """Quotes and even a single backslash cannot be stored in the private env file."""
    with pytest.raises(validation.ConfigError, match="Unsupported characters") as error:
        validation.validate_secret(service, [name], value)
    assert "private" not in str(error.value)


@pytest.mark.parametrize(("service", "name", "valid", "invalid"), [
    ("appflowy", "postgres_password", "p" * 32, ("p" * 31, "p" * 31 + "!")),
    ("appflowy", "minio_access_key", "m" * 20, ("m" * 19, "m" * 21)),
    ("huginn", "app_secret_token", "h" * 32, ("h" * 31, "h" * 31 + "!")),
    ("huginn", "database_password", "h" * 16, ("h" * 15,)),
    ("mdmesh", "hash_secret", "d" * 32, ("d" * 31,)),
    ("miniflux", "postgres_password", "url_safe-1", ("not@safe",)),
    ("linkwarden", "postgres_password", "url_safe-1", ("not/safe",)),
    ("firefly-iii", "cron_token", "c" * 32, ("c" * 31, "c" * 33)),
    ("vaultwarden", "admin_token", ARGON, ("synthetic-plain",)),
    ("grafana", "admin_password", "g" * 16, ("g" * 15,)),
    ("redis", "password", "r" * 16, ("r" * 15, "r" * 16 + "@")),
    ("rabbitmq", "username", "operator1", ("operator-1",)),
    ("rabbitmq", "password", "q" * 16, ("q" * 15,)),
    ("icinga", "database_password", "i" * 16, ("i" * 15,)),
    ("mosquitto", "username", "u" * 64, ("u" * 65, "user name")),
    ("mosquitto", "password", "s" * 20, ("s" * 19,)),
    ("timetagger", "credentials", f"tester:{BCRYPT}",
     ("tester", f":{BCRYPT}", "tester:synthetic-plain")),
])
def test_service_secret_policy_boundaries(service, name, valid, invalid):
    validation.validate_secret(service, [name], valid)
    for value in invalid:
        with pytest.raises(validation.ConfigError) as error:
            validation.validate_secret(service, [name], value)
        assert value not in str(error.value)


@pytest.mark.parametrize(("service", "name"), [
    ("firefly-iii", "database_password"), ("miniflux", "admin_password"),
    ("linkwarden", "nextauth_secret"), ("vaultwarden", "smtp_password"),
    ("grafana", "other"), ("redis", "other"), ("rabbitmq", "other"),
    ("mosquitto", "other"), ("timetagger", "other"), ("nextcloud", "password"),
])
def test_secrets_without_a_specific_policy_keep_general_rules_only(service, name):
    validation.validate_secret(service, [name], "short@value")


@pytest.mark.parametrize(("expected", "valid", "invalid"), [
    (True, False, 1), (1, 2, True), ("text", "other", ""), ("", "", 0),
    ([], ["entry"], {}), ({}, {"entry": 1}, []), (1.5, 2.5, 2),
])
def test_option_types_match_their_declared_default(expected, valid, invalid):
    validation.validate_config_option("option", expected, valid)
    with pytest.raises(validation.ConfigError, match="option has the wrong value type"):
        validation.validate_config_option("option", expected, invalid)


@pytest.mark.parametrize(("key", "expected", "valid", "invalid"), [
    ("port", 80, (1, 65535), (0, 65536)),
    ("amqp_port", 80, (1, 65535), (0, 65536)),
    ("postgres_version", 17, (1, 18), (0, -1)),
    ("uid", 1000, (0, 1000), (-1,)),
    ("gid", 1000, (0, 1000), (-1,)),
    ("fints_bank_sync", "off", ("off", "booked", "effective"), ("always",)),
    ("listen_address", "127.0.0.1", ("127.0.0.1", "127.0.0.2", "::1"),
     ("0.0.0.0", "192.0.2.1", "localhost")),
    ("ignoreip", "127.0.0.1/8", ("127.0.0.1/8 ::1", "192.0.2.5/24"),
     ("127.0.0.1;id", "999.0.0.1", "127.0.0.1/33")),
    ("mynetworks", "127.0.0.0/8", ("127.0.0.0/8,2001:db8::/32",),
     ("127.0.0.0/8 ::1", "127.0.0.0/8,", "invalid")),
])
def test_constrained_option_boundaries(key, expected, valid, invalid):
    for value in valid:
        validation.validate_config_option(key, expected, value)
    for value in invalid:
        with pytest.raises(validation.ConfigError, match=key):
            validation.validate_config_option(key, expected, value)


@pytest.mark.parametrize("value", [
    {"widget": [{"api_key": "synthetic-private"}]}, [{"nested": {"password": "synthetic-private"}}],
])
def test_nested_plaintext_credentials_are_rejected_without_disclosure(value):
    with pytest.raises(validation.ConfigError, match="resembles a credential") as error:
        validation.validate_config_option("services", type(value)(), value)
    assert "synthetic-private" not in str(error.value)


def test_homepage_secret_references_remain_supported():
    validation.validate_config_option(
        "services", [], [{"widget": {"key": "{{HOMEPAGE_VAR_SERVICE_KEY}}", "url": "https://example.com"}}])
