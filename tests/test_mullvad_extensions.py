"""Behavioral tests for Mullvad Browser extension reconciliation."""

import hashlib
import subprocess
import shlex

import pytest


def test_mullvad_extension_downloads_when_source_marker_is_missing(
    pyinfra_task_harness,
):
    url = "https://addons.example.invalid/example.xpi"
    pyinfra_task_harness.load("mullvad_extensions.py", {
        "mullvad_browser_prefs": None,
        "mullvad_browser_dir": "/opt/mullvad",
        "username": "tester",
        "mullvad_extensions": {
            "Example": {"id": "example@example.invalid", "url": url},
        },
    })

    download = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "download"
        and kwargs.get("name") == "Download Example"
    )
    preferences = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "put"
        and kwargs.get("name") == "Manage Mullvad Browser preferences"
    )

    assert download["src"] == url
    assert download["dest"].endswith(".xpi.download")
    assert download["mode"] == "0600"
    assert download["_retries"] == 3
    assert download["_timeout"] == 300
    assert download["_ignore_errors"] is True
    assert download["_sudo"] is True
    promotion = next(
        item for item in pyinfra_task_harness.operation_results
        if item[2].get("name") == "Promote Mullvad extension Example"
    )
    result = next(
        item[3] for item in pyinfra_task_harness.operation_results
        if item[2].get("name") == "Download Example"
    )
    assert not promotion[2]["_if"]()
    result.changed = True
    assert promotion[2]["_if"]()
    command = promotion[2]["commands"][0]
    assert "test -s " in command
    assert "mv " in command
    assert hashlib.sha256(url.encode("utf-8")).hexdigest() in command
    assert preferences["dest"] == "/opt/mullvad/user.js"


def test_mullvad_extension_skips_download_when_source_is_unchanged(
    pyinfra_task_harness,
):
    """A batched distribution check identifies an already-current XPI."""
    url = "https://addons.example.invalid/example.xpi"
    source_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    queries = []

    def get_fact(fact, command="", **kwargs):
        queries.append((fact.__name__, command, kwargs))
        if fact.__name__ == "Command":
            return "CURRENT:example@example.invalid" if "CURRENT:" in command else ""
        return None

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("mullvad_extensions.py", {
        "mullvad_browser_prefs": None,
        "mullvad_browser_dir": "/opt/mullvad",
        "username": "tester",
        "mullvad_extensions": {
            "Example": {"id": "example@example.invalid", "url": url},
        },
    })

    distribution = [query for query in queries if "CURRENT:" in query[1]]
    profiles = [query for query in queries if "installed_sets" in query[1]]
    # One fact per scope is the batching performance contract.
    assert len(distribution) == len(profiles) == 1
    assert distribution[0][0] == "Command"
    assert distribution[0][2] == {"_sudo": True}
    assert profiles[0][2] == {"_sudo": True, "_sudo_user": "tester"}
    assert "test -s /opt/mullvad/extensions/example@example.invalid.xpi" in distribution[0][1]
    assert source_hash in distribution[0][1]
    assert not any(
        namespace == "files" and name == "download"
        and kwargs.get("name") == "Download Example"
        for namespace, name, kwargs in pyinfra_task_harness.calls
    )


def test_mullvad_checks_multiple_extensions_with_batched_remote_facts(
    pyinfra_task_harness,
):
    """Unchanged XPIs skip downloads while missing ones are still installed."""
    urls = {
        "First": "https://addons.example.invalid/first.xpi",
        "Second": "https://addons.example.invalid/second.xpi",
        "Third": "https://addons.example.invalid/third.xpi",
    }
    queries = []

    def get_fact(fact, command="", **kwargs):
        queries.append((fact.__name__, command, kwargs))
        return "CURRENT:first@example.invalid\nCURRENT:third@example.invalid" if "CURRENT:" in command else ""

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("mullvad_extensions.py", {
        "mullvad_browser_prefs": None,
        "mullvad_browser_dir": "/opt/mullvad",
        "username": "tester",
        "mullvad_extensions": {
            name: {"id": f"{name.lower()}@example.invalid", "url": url}
            for name, url in urls.items()
        },
    })

    distribution = [query for query in queries if "CURRENT:" in query[1]]
    profiles = [query for query in queries if "installed_sets" in query[1]]
    assert len(distribution) == len(profiles) == 1
    assert distribution[0][2] == {"_sudo": True}
    assert profiles[0][2] == {"_sudo": True, "_sudo_user": "tester"}
    for url in urls.values():
        assert hashlib.sha256(url.encode("utf-8")).hexdigest() in distribution[0][1]
    profile_args = shlex.split(profiles[0][1])
    assert set(profile_args[-3:]) == {f"{name.lower()}@example.invalid" for name in urls}
    downloads = [
        kwargs["name"] for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "download"
        and kwargs.get("name", "").startswith("Download ")
    ]
    assert downloads == ["Download Second"]


def test_mullvad_batch_query_executes_against_real_local_files(
    pyinfra_task_harness, tmp_path,
):
    """The generated shell command recognizes current and stale XPIs."""
    profile = tmp_path / "profile"
    extension_dir = profile / "extensions"
    extension_dir.mkdir(parents=True)
    current_url = "https://addons.example.invalid/current.xpi"
    stale_url = "https://addons.example.invalid/stale.xpi"
    current_xpi = extension_dir / "current@example.invalid.xpi"
    current_xpi.write_bytes(b"valid xpi contents")
    (extension_dir / "current@example.invalid.xpi.source-sha256").write_text(
        hashlib.sha256(current_url.encode("utf-8")).hexdigest() + "\n",
        encoding="utf-8",
    )
    stale_xpi = extension_dir / "stale@example.invalid.xpi"
    stale_xpi.write_bytes(b"old xpi contents")
    (extension_dir / "stale@example.invalid.xpi.source-sha256").write_text(
        "outdated hash\n", encoding="utf-8"
    )

    calls = []

    def get_fact(fact, command="", **kwargs):
        assert fact.__name__ == "Command"
        assert kwargs == ({"_sudo": True} if "CURRENT:" in command else {
            "_sudo": True, "_sudo_user": "tester",
        })
        calls.append(command)
        return subprocess.run(
            ["sh", "-c", command], check=True, capture_output=True, text=True,
        ).stdout

    pyinfra_task_harness.host.get_fact = get_fact
    pyinfra_task_harness.load("mullvad_extensions.py", {
        "mullvad_browser_prefs": None,
        "mullvad_browser_dir": str(profile),
        "mullvad_profile_root": str(tmp_path / "empty-profiles"),
        "username": "tester",
        "mullvad_extensions": {
            "Current": {"id": "current@example.invalid", "url": current_url},
            "Stale": {"id": "stale@example.invalid", "url": stale_url},
        },
    })
    assert sum("CURRENT:" in command for command in calls) == 1
    assert sum("installed_sets" in command for command in calls) == 1
    downloads = [
        kwargs["name"] for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "download"
        and kwargs.get("name", "").startswith("Download ")
    ]
    assert downloads == ["Download Stale"]


def test_mullvad_skips_remote_check_without_extensions(pyinfra_task_harness):
    """Do not query the host when no Mullvad XPIs are configured."""
    queries = []
    def record_fact(_fact, command="", **_kwargs):
        queries.append(command)
        return ""

    pyinfra_task_harness.host.get_fact = record_fact
    pyinfra_task_harness.load("mullvad_extensions.py", {"mullvad_extensions": {}, "mullvad_browser_prefs": None})
    assert not any("CURRENT:" in command or "installed_sets" in command for command in queries)
    assert not any(namespace == "files" and name == "download"
                   and kwargs.get("name", "").startswith("Download ")
                   for namespace, name, kwargs in pyinfra_task_harness.calls)


@pytest.mark.parametrize(
    "extension",
    [
        {"id": "../escape", "url": "https://addons.example.invalid/example.xpi"},
        {"id": "example@example.invalid", "url": "http://addons.example.invalid/example.xpi"},
        {
            "id": "example@example.invalid",
            "url": "https://user:pass@addons.example.invalid/example.xpi",
        },
    ],
)
def test_mullvad_extension_rejects_invalid_id_or_url(
    pyinfra_task_harness, extension,
):
    with pytest.raises(ValueError):
        pyinfra_task_harness.load("mullvad_extensions.py", {
            "mullvad_browser_prefs": None,
            "mullvad_extensions": {"Example": extension},
        })


def test_mullvad_rejects_duplicate_extension_ids(pyinfra_task_harness):
    """Two configured extensions cannot overwrite the same XPI/marker."""
    with pytest.raises(ValueError, match="Duplicate Mullvad extension ID"):
        pyinfra_task_harness.load("mullvad_extensions.py", {
            "mullvad_browser_prefs": None,
            "mullvad_extensions": {
                "First": {
                    "id": "shared@example.invalid",
                    "url": "https://addons.example.invalid/first.xpi",
                },
                "Second": {
                    "id": "shared@example.invalid",
                    "url": "https://addons.example.invalid/second.xpi",
                },
            },
        })


def test_mullvad_extensions_rejects_non_dictionary_configuration(
    pyinfra_task_harness,
):
    with pytest.raises(ValueError, match="must be a dictionary"):
        pyinfra_task_harness.load("mullvad_extensions.py", {
            "mullvad_browser_prefs": None,
            "mullvad_extensions": ["not-a-dictionary"],
        })

def test_mullvad_preferences_render_as_stable_user_js(pyinfra_task_harness):
    """Managed settings are serialized and retain distribution add-on support."""
    pyinfra_task_harness.load("mullvad_extensions.py", {
        "mullvad_extensions": {},
        "mullvad_browser_prefs": {
            "privacy.resistFingerprinting": True,
            "browser.tabs.warnOnClose": False,
            "browser.tabs.minWidth": 100,
        },
    })
    preferences = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "files" and name == "put"
        and kwargs.get("name") == "Manage Mullvad Browser preferences"
    )
    text = preferences["src"].getvalue()
    assert 'user_pref("extensions.installDistroAddons", true);' in text
    assert 'user_pref("privacy.resistFingerprinting", true);' in text
    assert 'user_pref("browser.tabs.warnOnClose", false);' in text
    assert 'user_pref("browser.tabs.minWidth", 100);' in text
    assert preferences["mode"] == "600"


@pytest.mark.parametrize("config", [
    ["not-a-mapping"],
    {"invalid key!": True},
    {"privacy.setting": None},
    {"privacy.setting": float("nan")},
])
def test_mullvad_rejects_invalid_preferences(pyinfra_task_harness, config):
    """Refuse malformed settings rather than write an invalid user.js."""
    with pytest.raises(ValueError):
        pyinfra_task_harness.load("mullvad_extensions.py", {
                    "mullvad_extensions": {},
            "mullvad_browser_prefs": config,
        })


def test_profile_preferences_preserve_unmanaged_content_and_are_idempotent(
    pyinfra_task_harness, tmp_path,
):
    """Run the actual generated profile reconciliation commands."""
    root = tmp_path / "profiles"
    profile = root / "example.default"
    profile.mkdir(parents=True)
    (root / "profiles.ini").write_text("[InstallA]\nDefault=example.default\n", encoding="utf-8")
    target = profile / "user.js"
    original = '// local preference\nuser_pref("local.custom", true);\n'
    target.write_text(original, encoding="utf-8")
    saved = profile / "prefs.js"
    saved.write_text("// browser state\n", encoding="utf-8")

    def get_fact(_fact, command="", **_kwargs):
        return subprocess.run(
            ["sh", "-c", command], check=True, capture_output=True, text=True,
        ).stdout

    pyinfra_task_harness.host.get_fact = get_fact
    config = {
        "mullvad_extensions": {},
        "mullvad_browser_prefs": {"browser.tabs.minWidth": 110},
        "mullvad_profile_root": str(root),
    }
    pyinfra_task_harness.load("mullvad_extensions.py", config)
    operation = next(
        kwargs for namespace, name, kwargs in pyinfra_task_harness.calls
        if namespace == "server" and name == "shell"
        and kwargs["name"] == "Reconcile managed Mullvad Browser profile preferences"
    )
    subprocess.run(["sh", "-c", operation["commands"][0]], check=True)
    content = target.read_text(encoding="utf-8")
    assert content.startswith(original)
    assert 'user_pref("browser.tabs.minWidth", 110);' in content
    assert saved.read_text(encoding="utf-8") == "// browser state\n"
    pyinfra_task_harness.calls.clear()
    pyinfra_task_harness.load("mullvad_extensions.py", config)
    assert not any(name == "shell" for _, name, _ in pyinfra_task_harness.calls)
    assert target.read_text(encoding="utf-8") == content
    pyinfra_task_harness.calls.clear()
    config["mullvad_browser_prefs"] = {}
    pyinfra_task_harness.load("mullvad_extensions.py", config)
    operation = next(kwargs for _, name, kwargs in pyinfra_task_harness.calls if name == "shell")
    subprocess.run(["sh", "-c", operation["commands"][0]], check=True)
    assert target.read_text(encoding="utf-8") == original
