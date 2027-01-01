"""Exercise private notification provisioning and delivery without network access."""

from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import failure_notifications as notify
from helpers.systemd_units import desired_files, normalize

TOKEN = "fixture-only-notification-token"
URL = "https://example.test/fixture-topic"
SETTINGS = {"backup": {"backend": "ntfy"}}
SECRETS = {"backup": {"url": URL, "token": TOKEN}}


def payload(channels=None):
    """Supply actual deployed source and synthetic credentials."""
    return {"channels": notify.configuration(SETTINGS, SECRETS) if channels is None else channels,
            "script": Path(notify.__file__).read_text(encoding="utf-8")}


def test_private_reconciliation(tmp_path):
    """Preview is read-only, writes are private, unchanged state is a no-op."""
    data = payload()
    assert notify.reconcile(tmp_path, data)
    assert not list(tmp_path.iterdir())
    assert notify.reconcile(tmp_path, data, apply=True)
    config = tmp_path / notify.CONFIG
    script = tmp_path / notify.SCRIPT
    assert config.stat().st_mode & 0o777 == 0o600
    assert script.stat().st_mode & 0o777 == 0o644
    assert notify.decode_config(config.read_bytes()) == data["channels"]
    times = (config.stat().st_mtime_ns, script.stat().st_mtime_ns)
    assert not notify.reconcile(tmp_path, data, apply=True)
    assert times == (config.stat().st_mtime_ns, script.stat().st_mtime_ns)
    extra = {"storage": {"backend": "webhook", "url": URL}}
    assert notify.reconcile(tmp_path, payload(extra), apply=True)
    assert set(notify.decode_config(config.read_bytes())) == {"backup", "storage"}
    assert TOKEN not in script.read_text(encoding="utf-8")


@pytest.mark.parametrize("linked", [False, True])
def test_unmanaged_config_refused(tmp_path, linked):
    """Do not overwrite unmanaged files or follow links."""
    config = tmp_path / notify.CONFIG
    original = tmp_path / "original" if linked else config
    original.write_text("unmanaged", encoding="utf-8")
    if linked:
        config.symlink_to(original)
    with pytest.raises(ValueError):
        notify.reconcile(tmp_path, payload(), apply=True)
    assert original.read_text(encoding="utf-8") == "unmanaged"
    assert not (tmp_path / notify.SCRIPT).exists()


@pytest.mark.parametrize("secret", [
    {}, {"url": "http://example.test"}, {"url": "https://user:pass@example.test"},
    {"url": URL + "#fragment"}, {"url": URL, "token": "bad\nheader"},
    {"url": URL, "unexpected": True},
])
def test_invalid_destination(secret):
    """Reject unsupported or insecure configuration before deployment."""
    with pytest.raises(ValueError):
        notify.configuration(SETTINGS, {"backup": secret})


@pytest.mark.parametrize("backend", ["ntfy", "webhook"])
def test_delivery_payload(tmp_path, monkeypatch, backend):
    """Send only generic failure data to the reviewed destination."""
    notify.reconcile(tmp_path, payload({"backup": {"backend": backend, "url": URL, "token": TOKEN}}), apply=True)
    monkeypatch.setattr(notify.socket, "gethostname", lambda: "fixture-host")

    def send(message, timeout):
        assert timeout == 30
        assert message.full_url == URL
        assert message.get_header("Authorization") == "Bearer " + TOKEN
        assert message.get_method() == "POST"
        assert TOKEN.encode() not in message.data
        if backend == "ntfy":
            assert message.data == b"pyinfra-toolkit: backup failure on fixture-host"
        else:
            assert json.loads(message.data) == {"source": "pyinfra-toolkit", "channel": "backup",
                                                "host": "fixture-host", "status": "failed"}
        return nullcontext(SimpleNamespace(status=204))

    notify.deliver(tmp_path, "backup", SimpleNamespace(open=send))


def test_delivery_error_is_private(monkeypatch, capsys):
    """Never include exceptions containing endpoint details in CLI output."""
    def fail(*_args):
        raise OSError(TOKEN)

    monkeypatch.setattr(notify, "deliver", fail)
    monkeypatch.setattr(notify.sys, "argv", ["notify", "notify", "backup"])
    assert notify.main() == 1
    output = capsys.readouterr()
    assert TOKEN not in output.err
    assert TOKEN not in output.out


@pytest.mark.parametrize("changed", [False, True])
def test_system_notification_operations(pyinfra_task_harness, monkeypatch, changed):
    """Use private stdin, and never start or enable the notification template."""
    harness = pyinfra_task_harness
    monkeypatch.setattr(harness.host, "toolkit_secrets", {"notification_secrets": SECRETS}, raising=False)
    path = "/etc/systemd/system/" + notify.UNIT
    unit = desired_files(notify.UNIT, normalize({"system": {notify.UNIT: {"content": notify.UNIT_CONTENT}}})["system"][notify.UNIT])[notify.UNIT]
    answers = {("File", path): None if changed else {"user": "root", "group": "root", "mode": 644},
               ("FileContents", path): unit.splitlines(),
               ("FileContents", "/var/lib/pyinfra-toolkit/system-settings.json"): None}
    harness.host.get_fact = lambda fact, path, **_kwargs: answers[(fact.__name__, path)]

    def run(command, **kwargs):
        assert TOKEN not in command and URL not in command
        assert kwargs["print_input"] is False and kwargs["print_output"] is False
        assert json.loads(kwargs["_stdin"])["channels"]["backup"]["token"] == TOKEN
        return True, SimpleNamespace(stdout="needed" if changed else "current")

    harness.host.run_shell_command = run
    defaults = dict.fromkeys(("hostname", "timezone", "locale", "editor", "visual_editor"))
    defaults.update({"keyboard": {}, "sysctl": {}, "udev": {}, "usbguard": {}, "supplementary_groups": [],
                     "systemd_settings": {}, "mounts": {}, "failure_notifications": SETTINGS})
    harness.load("system.py", defaults)
    assert [(namespace, name) for namespace, name, _ in harness.calls] == (
        [("server", "shell"), ("files", "put"), ("systemd", "daemon_reload")] if changed else [])
