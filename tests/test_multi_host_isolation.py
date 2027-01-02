"""Hosts prepared concurrently must never see each other's secrets or home directory."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from conftest import ROOT
import common


HOSTS = {"alpha": "SYNTHETIC-ALPHA-PASSPHRASE", "beta": "SYNTHETIC-BETA-PASSPHRASE"}
VAULT = {"hosts": {name: {"ssh": {"default_passphrase": secret}} for name, secret in HOSTS.items()}}

# Runs in its own process: importing pyinfra_cli monkey-patches the interpreter with gevent.
DRIVER = """
import json, sys
from types import SimpleNamespace
from pyinfra_cli.util import load_deploy_file
import gevent, pyinfra
from pyinfra import host, operations
from pyinfra.api import Config, Inventory, State
from pyinfra.api.host import Host
from pyinfra.context import ctx_state
import common

vault = sys.stdin.read()
names = list(json.loads(vault)["hosts"])
commands = {name: [] for name in names}

def get_fact(_host, *_args, **_kwargs):
    gevent.sleep(0)  # A real fact waits for the target and lets another host continue.

def record(**kwargs):
    commands[host.name].extend(kwargs.get("commands", []))
    gevent.sleep(0)

common.subprocess = SimpleNamespace(run=lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=vault))
Host.get_fact = get_fact
operations.server.shell = operations.files.directory = operations.files.file = record
pyinfra.is_cli = True  # Enables local.include().
inventory = Inventory(([
    (name, {"homedir": f"/home/{name}", "ssh_keys": [{"name": "example"}]}) for name in names
], {}))
state = State(inventory, Config())
for target in inventory:
    state.activate_host(target)
with ctx_state.use(state):
    load_deploy_file(state, "deploy.py")
print(json.dumps(commands))
"""


@pytest.mark.parametrize("initialize_first", [True, False], ids=["deploy", "standalone"])
def test_concurrent_hosts_use_their_own_secrets_and_home(tmp_path, initialize_first):
    """Prepare the SSH key task for two hosts with pyinfra's own concurrent loader."""
    (tmp_path / "secrets.json.gpg").write_bytes(b"synthetic ciphertext")
    (tmp_path / "deploy.py").write_text(
        "from pyinfra import host, local\nfrom common import initialize\n"
        + ("initialize(host)\nhost.get_fact(None)\n" if initialize_first else "")
        + f"local.include({str(ROOT / 'tasks/ssh_keys.py')!r})\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-c", DRIVER], input=json.dumps(VAULT), cwd=tmp_path, capture_output=True,
        text=True, check=False, timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    assert result.returncode == 0, result.stderr
    commands = json.loads(result.stdout.splitlines()[-1])

    for name, secret in HOSTS.items():
        other = next(item for item in HOSTS if item != name)
        text = "\n".join(commands[name])
        assert secret in text and f"/home/{name}/.ssh/example" in text
        assert HOSTS[other] not in text and f"/home/{other}/" not in text


@pytest.mark.parametrize(("name", "data", "expected"), [
    ("remote", {}, {}),
    ("remote", {"hostname": "controller"}, {"value": "controller"}),
    ("@local", {}, {"value": "controller"}),
], ids=["remote-alias", "explicit-hostname", "local"])
def test_controller_hostname_selects_secrets_only_for_the_local_target(monkeypatch, tmp_path, name, data, expected):
    (tmp_path / "secrets.json.gpg").write_bytes(b"synthetic ciphertext")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(common.socket, "gethostname", lambda: "controller")
    vault = {"hosts": {"controller": {"value": "controller"}}}
    monkeypatch.setattr(common.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=json.dumps(vault)))
    assert common.host_secrets(SimpleNamespace(name=name, data=data)) == expected


def test_secrets_are_decrypted_once_per_host(monkeypatch, tmp_path):
    (tmp_path / "secrets.json.gpg").write_bytes(b"synthetic ciphertext")
    monkeypatch.chdir(tmp_path)
    calls = []

    def decrypt(*_args, **_kwargs):
        calls.append(1)
        return SimpleNamespace(returncode=0, stdout="{}")

    monkeypatch.setattr(common.subprocess, "run", decrypt)
    target = SimpleNamespace(name="alpha", data={})
    assert common.host_secrets(target) == {} == common.host_secrets(target)
    assert len(calls) == 1
