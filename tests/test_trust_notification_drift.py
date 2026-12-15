"""Privacy-safe signing key and notification comparisons with isolated fixtures."""

import json
from pathlib import Path

from helpers import failure_notifications, flatpak_config, service_drift, systemd_units


def write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_flatpak_saved_key_fingerprints(tmp_path, monkeypatch):
    home = tmp_path / "home"
    key = write(tmp_path, "etc/example.gpg", "fixture")
    installed = write(home, ".local/share/flatpak/repo/example.trustedkeys.gpg", "fixture")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    desired = {"example": {"url": "https://example.test/repo", "gpg_key_file": "/etc/example.gpg"}}
    def records(value):
        return "pub:::::::::\n" + "fpr:::::::::" + value * 40 + ":\n"
    replies = {
        ("flatpak", "remotes", "--user", "--columns=name,url,options"): "example https://example.test/repo user",
        (*flatpak_config.KEY_QUERY, str(key)): records("A"),
        (*flatpak_config.KEY_QUERY, str(installed)): records("A"),
    }
    def query(*args):
        return replies[args]
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is None
    replies[(*flatpak_config.KEY_QUERY, str(installed))] = records("B")
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is False
    replies[("flatpak", "remotes", "--user", "--columns=name,url,options")] += ",no-gpg-verify"
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is False


def test_notification_vault_opt_in(tmp_path, monkeypatch):
    repository = Path(__file__).resolve().parents[1]
    settings = {"backup": {"backend": "ntfy"}}
    secrets = {"backup": {"url": "https://example.test/fixture", "token": "SYNTHETIC_NOTIFICATION_TOKEN"}}
    config = write(tmp_path, "etc/" + failure_notifications.CONFIG, json.dumps({
        "managed_by": failure_notifications.MARKER,
        "channels": failure_notifications.configuration(settings, secrets),
    }))
    script = write(tmp_path, "etc/" + failure_notifications.SCRIPT,
                   (repository / "helpers/failure_notifications.py").read_text(encoding="utf-8"))
    unit = write(tmp_path, "etc/systemd/system/" + failure_notifications.UNIT,
                 systemd_units.MARKER + "\n" + failure_notifications.UNIT_CONTENT)
    monkeypatch.setattr(service_drift, "root_file", lambda path, mode: path in {config, script, unit})
    original = service_drift.regular_bytes
    def read(path):
        assert path != config
        return original(path)
    monkeypatch.setattr(service_drift, "regular_bytes", read)
    assert service_drift.notifications_current(settings, tmp_path, repository, None) is None
    monkeypatch.setattr(service_drift, "regular_bytes", original)
    assert service_drift.notifications_current(settings, tmp_path, repository, secrets) is True
    assert service_drift.notifications_current(settings, tmp_path, repository, {"backup": {"url": "https://example.test/other"}}) is False


def test_flatpak_effective_trust_precedence(tmp_path, monkeypatch):
    home = tmp_path / "home"
    key = write(tmp_path, "etc/example.gpg", "fixture")
    config = write(home, ".local/share/flatpak/repo/config",
                   '[core]\nmode=bare-user\n[remote "example"]\ngpg-verify=true\n')
    global_key = write(tmp_path, "usr/share/ostree/trusted.gpg.d/global.gpg", "fixture")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("OSTREE_GPG_HOME", raising=False)
    desired = {"example": {"url": "https://example.test/repo", "gpg_key_file": "/etc/example.gpg"}}
    def records(value):
        return "pub:::::::::\n" + "fpr:::::::::" + value * 40 + ":\n"
    replies = {
        ("flatpak", "remotes", "--user", "--columns=name,url,options"): "example https://example.test/repo user",
        (*flatpak_config.KEY_QUERY, str(key)): records("A"),
        (*flatpak_config.KEY_QUERY, str(global_key)): records("A"),
    }
    def query(*args):
        return replies[args]
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is True
    replies[(*flatpak_config.KEY_QUERY, str(global_key))] = records("B")
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is False
    installed = write(home, ".local/share/flatpak/repo/example.trustedkeys.gpg", "fixture")
    replies[(*flatpak_config.KEY_QUERY, str(installed))] = records("A")
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is True
    extra = write(tmp_path, "etc/ostree/extra.asc", "fixture")
    replies[(*flatpak_config.KEY_QUERY, str(extra))] = records("B")
    config.write_text(config.read_text(encoding="utf-8") + "gpgkeypath=/etc/ostree/extra.asc\n", encoding="utf-8")
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is False
    config.write_text('[core]\nparent=/other/repo\n[remote "example"]\ngpg-verify=true\n', encoding="utf-8")
    assert flatpak_config.remotes_current(desired, home, tmp_path, query) is None
