"""Behavioral coverage for package preparation and unavailable upstreams."""
import types

import pytest


@pytest.mark.parametrize("key, message", [
    ({"path": None}, "must end in"),
    ({"path": "/tmp/key.gpg", "public_data": "0102"}, "Invalid imported"),
    ({"path": "/etc/apt/keyrings/key.gpg", "public_data": "01", "url": "https://example.test/key"}, "Invalid imported"),
    ({"path": "/etc/apt/keyrings/key.gpg", "public_data": ""}, "public key size"),
    ({"path": "/etc/apt/keyrings/key.gpg", "public_data": "01" * (1024 * 1024 + 1)}, "public key size"),
], ids=["suffix", "outside-keyrings", "mixed-sources", "empty-key", "oversize-key"])
def test_invalid_signing_key_does_not_schedule_install(pyinfra_task_harness, key, message):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("apt.py")
    before = len(harness.calls)
    with pytest.raises(ValueError, match=message):
        module.install_signing_key("example", key)
    assert len(harness.calls) == before
    assert not harness.fact_requests


def test_signing_keys_are_deduplicated_and_conflicting_keys_refused(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("apt.py")
    path = "/etc/apt/keyrings/example.gpg"
    key = {"path": path, "public_data": "0102"}
    operations, installed = [], {}
    selector = "A" * 40 + "!"
    repo = {"keys": [key], "signed_by_fingerprints": [selector]}
    assert module.signing_options("first", repo, operations, installed) == [f"signed-by={path},{selector}"]
    assert module.signing_options("second", repo, operations, installed) == [f"signed-by={path},{selector}"]
    assert len(operations) == 1
    before = len(harness.calls)
    with pytest.raises(ValueError, match="Conflicting"):
        module.signing_options("conflict", {"keys": [{**key, "public_data": "0304"}]}, operations, installed)
    assert len(harness.calls) == before
    assert installed == {path: key}


@pytest.mark.parametrize("selector", [None, "not-a-list", ["short"], [42]])
def test_invalid_fingerprint_selector_refuses_key_install(pyinfra_task_harness, selector):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("apt.py")
    before = len(harness.calls)
    with pytest.raises(ValueError, match="fingerprint"):
        module.signing_options("example", {"key": {"path": "/etc/apt/keyrings/example.gpg",
                                                   "public_data": "0102"},
                                            "signed_by_fingerprints": selector}, [], {})
    assert len(harness.calls) == before


@pytest.mark.parametrize("options", [
    None, {"Trusted": "yes"}, {"Check-Valid-Until": "no"}, {"Signed-By": "other"},
    {"bad field": "yes"}, {"Check-Date": 1}, {"Check-Date": "yes\nTrusted: yes"},
], ids=["not-mapping", "trust-bypass", "expired-index", "reserved", "field-name", "value-type", "injection"])
def test_deb822_rejects_unsafe_options(pyinfra_task_harness, options):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("apt.py")
    before = len(harness.calls)
    with pytest.raises(ValueError, match="options?"):
        module.deb822_repository("example", {"repository": {"url": "https://example.test/debian",
                                                            "distribution": "stable", "options": options}},
                                 signed_by="/etc/apt/keyrings/example.gpg")
    assert len(harness.calls) == before


@pytest.mark.parametrize("armor", [42, "", "-----BEGIN PGP PUBLIC KEY BLOCK-----\ninvalid"])
def test_invalid_inline_key_refused(pyinfra_task_harness, armor):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("apt.py")
    before = len(harness.calls)
    with pytest.raises(ValueError, match="Invalid inline"):
        module.deb822_repository("example", {"repository": {"url": "https://example.test/debian",
                                                            "distribution": "stable"}, "inline_key": armor})
    assert len(harness.calls) == before


def test_apt_preserves_architecture_and_flat_repository_options(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    key = {"path": "/etc/apt/keyrings/example.gpg", "url": "https://example.test/key"}
    harness.load("apt.py", {"apt_sources": {
        "disabled": {"enabled": False},
        "flat": {"key": key, "repository": {"url": "https://example.test/flat", "distribution": "./",
                                            "architectures": ["amd64"]}},
        "deb822": {"key": key, "repository": {"url": "https://example.test/debian", "distribution": "stable",
                                              "architectures": ["amd64", "arm64"], "components": ["main"],
                                              "options": {"Languages": ["en", "de"], "Check-Date": "yes"}}},
    }})
    keys = [kwargs for namespace, name, kwargs in harness.calls if (namespace, name) == ("apt", "key")]
    assert len(keys) == 1
    assert keys[0]["dest"] == key["path"]
    source = next(kwargs for namespace, name, kwargs in harness.calls
                  if (namespace, name) == ("files", "template") and kwargs["dest"].endswith("/flat.list"))
    assert source["repo_lines"] == [f"deb [signed-by={key['path']} arch=amd64] https://example.test/flat ./"]
    source = next(kwargs for namespace, name, kwargs in harness.calls
                  if (namespace, name) == ("files", "put") and kwargs["dest"].endswith("/deb822.sources"))
    assert "Architectures: amd64 arm64\n" in source["src"].getvalue()
    assert "Languages: en de\n" in source["src"].getvalue()
    assert f"Signed-By: {key['path']}\n" in source["src"].getvalue()
    assert not any("disabled" in str(entry[2]) for entry in harness.calls)
    assert not harness.fact_requests


@pytest.mark.parametrize("repo", [[], {}, {"repository": {}, "inline_key": "example", "keys": []}])
def test_malformed_repository_never_schedules_apt_mutations(pyinfra_task_harness, repo):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError):
        harness.load("apt.py", {"apt_sources": {"invalid": repo}})
    assert not any(namespace == "apt" or name in {"put", "template"} for namespace, name, _ in harness.calls)


def test_proton_bridge_and_vpn_selection(pyinfra_task_harness):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("proton.py", {"proton": {"mail": False, "bridge": True, "vpn": True, "pass": False,
                                                   "flatpak": True, "drive_cli": False}})
    assert module.InstalledFlatpakApps().process(["me.proton.Mail", "me.proton.Mail"]) == {"me.proton.Mail"}
    vpn = next(kwargs for namespace, name, kwargs in harness.calls
               if (namespace, name) == ("apt", "packages") and kwargs["name"] == "Install Proton VPN")
    assert vpn["packages"] == ["proton-vpn-cli", "proton-vpn-gnome-desktop"]
    bridge = next(kwargs for namespace, name, kwargs in harness.calls
                  if (namespace, name) == ("operation", "install_proton_flatpaks"))
    assert bridge["applications"] == ["ch.protonmail.protonmail-bridge"]
    assert not harness.fact_requests


@pytest.mark.parametrize("version", [None, "", "  "])
def test_proton_invalid_drive_version_refused(pyinfra_task_harness, version):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    with pytest.raises(ValueError, match="non-empty string"):
        harness.load("proton.py", {"proton": {"mail": False, "bridge": False, "vpn": False, "pass": False,
                                             "drive_cli": True, "drive_cli_version": version}})
    assert not harness.calls
    assert not harness.fact_requests


@pytest.mark.parametrize("installed", ["", "0.9.1"])
def test_proton_unavailable_latest_release_preserves_installation(pyinfra_task_harness, installed):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    marker = "test -x /usr/local/bin/proton-drive && cat /usr/local/share/pyinfra/proton-drive-version 2>/dev/null || true"
    query = ("curl -fsSL --max-time 15 https://proton.me/download/drive/cli/index.html"
             " | grep -oE '/drive/cli/[0-9]+[.][0-9]+[.][0-9]+/linux-x64/proton-drive' "
             "| sort -u | cut -d/ -f4")
    harness.explicit_facts.update({("Command", marker): installed, ("Command", query): ""})
    harness.load("proton.py", {"proton": {"mail": False, "bridge": False, "vpn": False, "pass": False,
                                         "drive_cli": True, "drive_cli_version": "latest"}})
    assert harness.fact_requests == [("Command", marker), ("Command", query)]
    assert not any(namespace == "server" and name == "shell" for namespace, name, _ in harness.calls)


def test_flatpak_unrecognized_result_does_not_report_removal(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("flatpak.py", {"flatpak_packages": []})
    monkeypatch.setattr(module.state, "is_executing", True)
    result = types.SimpleNamespace(stdout=1, stderr="unexpected")
    warnings = []
    monkeypatch.setattr(harness.host, "run_shell_command", lambda *_args, **_kwargs: result)
    monkeypatch.setattr(module.logger, "warning", lambda *args: warnings.append(args))
    assert not list(module.uninstall_unused_packages.__wrapped__())
    assert warnings and warnings[-1][-1] == "unexpected"
    assert not list(harness.fact_requests)


def test_flatpak_output_fallback_for_nonstandard_result(pyinfra_task_harness, monkeypatch):
    harness = pyinfra_task_harness
    harness.enable_strict_facts()
    module = harness.load("flatpak.py", {"flatpak_packages": []})
    monkeypatch.setattr(module.state, "is_executing", True)
    result = 123
    warnings = []
    monkeypatch.setattr(harness.host, "run_shell_command", lambda *_args, **_kwargs: result)
    monkeypatch.setattr(module.logger, "warning", lambda *args: warnings.append(args))
    assert not list(module.uninstall_unused_packages.__wrapped__())
    assert warnings and warnings[-1][-1] == "123"


def test_flatpak_failed_cleanup_does_not_report_success(pyinfra_task_harness, monkeypatch):
    module = pyinfra_task_harness.load("flatpak.py", {"flatpak_packages": []})
    monkeypatch.setattr(module.state, "is_executing", True)
    monkeypatch.setattr(
        module.host, "run_shell_command",
        lambda *_args, **_kwargs: (False, types.SimpleNamespace(stdout="REMOVED")),
    )
    with pytest.raises(RuntimeError, match="cleanup failed"):
        list(module.uninstall_unused_packages.__wrapped__())
