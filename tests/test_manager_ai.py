"""Regression coverage for structured local inference and model discovery."""
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import textwrap
import time

import pytest

import manager_ai
from manager_description import generate_group
from manager_grounding import setting_context, setting_evidence
import manager_support as support


@pytest.fixture(autouse=True)
def isolate_ai_environment(monkeypatch, tmp_path):
    """Never read a developer's saved model, model directory or description cache."""
    monkeypatch.delenv("PYINFRA_MANAGER_MODEL", raising=False)
    for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))


def test_local_description_disabled(monkeypatch):
    def unexpected(*_args, **_kwargs):
        pytest.fail("Disabled descriptions must not start inference")

    monkeypatch.setattr(support, "request_completion", unexpected)
    assert not support.ai_preferences_path().exists()
    assert support.local_description("x = 1") == {"status": "disabled", "description": ""}


def test_local_description_empty_override_disables_saved_model(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.touch()
    engine = tmp_path / "llama-server"
    engine.touch(mode=0o700)
    monkeypatch.setattr(support.shutil, "which", lambda name: str(engine) if name == "llama-server" else None)
    assert support.save_ai_preferences(str(model))["changed"]
    assert support.model_status() == {"status": "ready"}

    def unexpected(*_args, **_kwargs):
        pytest.fail("Disabled descriptions must not start inference")

    monkeypatch.setattr(support, "request_completion", unexpected)
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", "")
    assert support.local_description("x = 1") == {"status": "disabled", "description": ""}
    monkeypatch.delenv("PYINFRA_MANAGER_MODEL")
    assert support.model_status() == {"status": "ready"}


def test_local_description_caches_without_resending_literals(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.touch()
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(model))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    executable = tmp_path / "llama-server"
    executable.touch()
    monkeypatch.setattr(support.shutil, "which", lambda name: str(executable) if name == "llama-server" else None)
    calls = []

    def complete(_engine, _model, prompt, options):
        calls.append(prompt)
        assert options.tokens == 96
        assert "synthetic-secret-76432" not in prompt
        return "Configure a service."

    monkeypatch.setattr(support, "request_completion", complete)
    assert support.local_description("x = 'synthetic-secret-76432'")["status"] == "generated"
    assert support.local_description("x = 'synthetic-secret-76432'")["status"] == "cached"
    assert len(calls) == 1
    assert support.local_description("y = 1")["status"] == "generated"
    assert len(calls) == 2


def test_local_description_missing_model(monkeypatch, tmp_path):
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(tmp_path / "missing.gguf"))
    assert support.local_description("x = 1")["status"] == "unavailable"


def test_ai_setup_discovers_models_without_enabling_ai(monkeypatch, tmp_path):
    """Reuse local candidates, ignoring partial downloads and invalid headers."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("PYINFRA_MANAGER_MODEL", raising=False)
    directory = support.model_directory()
    assert not support.installed_models()
    assert not directory.exists()
    directory.mkdir(parents=True)
    payload = b"GGUF" + (3).to_bytes(4, "little") + (1).to_bytes(8, "little") + bytes(8) + b"tensor"
    preferred = directory / support.MODEL_FILENAME
    preferred.write_bytes(payload)
    other = directory / "other.gguf"
    other.write_bytes(payload)
    (directory / "partial.gguf.part").write_bytes(payload)
    (directory / "bad.gguf").write_bytes(b"not a model")
    external = tmp_path / "external.gguf"
    external.write_bytes(payload)
    monkeypatch.setattr(support, "model_download_status", lambda: {"download_ready": True})
    status = support.ai_setup_status()
    assert status["model"] == str(preferred)
    assert [item["path"] for item in status["models"]] == [str(preferred), str(other)]
    assert not status["download_ready"]
    assert status["status"] == "disabled"
    assert not support.ai_preferences_path().exists()
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(external))
    status = support.ai_setup_status()
    assert status["model"] == str(external)
    assert status["models"][0]["size"] == len(payload)
    assert status["models"][0]["path"] == str(external)
    assert preferred.read_bytes() == payload


def test_model_discovery_respects_empty_override_and_aliases(monkeypatch, tmp_path):
    """An override remains authoritative; aliases do not hide the recommended file."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", "")
    directory = support.model_directory()
    directory.mkdir(parents=True)
    model = directory / support.MODEL_FILENAME
    model.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + (1).to_bytes(8, "little") + bytes(8) + b"tensor")
    (directory / "alias.gguf").symlink_to(model)
    monkeypatch.setattr(support, "model_download_status", lambda: {"download_ready": True})
    status = support.ai_setup_status()
    assert status["model"] == ""
    assert status["override"]
    assert status["status"] == "disabled"
    assert len(status["models"]) == 1
    assert status["models"][0]["recommended"]
    assert not status["download_ready"]


@pytest.fixture(name="local_engine")
def local_engine_fixture(monkeypatch, tmp_path):
    """A real disposable Unix HTTP server implementing the llama.cpp JSON contract."""
    model = tmp_path / "model.gguf"
    model.touch()
    executable = tmp_path / "llama-server"
    events = tmp_path / "events.jsonl"
    executable.write_text(f"#!{sys.executable}\n" + textwrap.dedent("""
        import http.server
        import json
        import os
        from pathlib import Path
        import socketserver
        import sys
        import time

        def option(name):
            return sys.argv[sys.argv.index(name) + 1]

        model = Path(option("-m"))
        events = model.parent / "events.jsonl"
        path = Path(option("--host"))
        key_path = Path(option("--api-key-file"))
        assert path.suffix == ".sock"
        assert path.parent.stat().st_mode & 0o777 == 0o700
        assert key_path.stat().st_mode & 0o777 == 0o600
        assert "--no-webui" in sys.argv and "--no-slots" in sys.argv
        assert option("--parallel") == "1"
        key = key_path.read_text().strip()

        def event(value):
            with events.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(value) + "\\n")

        event({"start": os.getpid(), "socket": str(path)})

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def reply(self, status, value):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                assert self.path == "/health"
                self.reply(200, {"status": "ok"})

            def do_POST(self):
                assert self.path == "/v1/chat/completions"
                assert self.headers["Authorization"] == "Bearer " + key
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert request["stream"] is False
                prompt = request["messages"][0]["content"]
                event({"request": prompt, "tokens": request["max_tokens"],
                       "structured": "response_format" in request})
                if '"slow_feature"' in prompt:
                    time.sleep(30)
                if prompt == "http-error":
                    self.reply(500, {"error": "synthetic-private-server-error"})
                    return
                if prompt == "malformed":
                    self.reply(200, {"choices": []})
                    return
                answer = "Inference works." if "inference followed by works" in prompt else "Configure the feature."
                if prompt == "long":
                    answer = "x" * 501
                if "numbered configuration setting" in prompt:
                    format_spec = request["response_format"]
                    assert format_spec["type"] == "json_schema"
                    assert format_spec["schema"]["required"] == ["0", "1"]
                    if "schema-rejection" in prompt:
                        self.reply(400, {"error": "Unsupported response schema"})
                        return
                    answer = json.dumps({
                        "0": {"description": "Enable the first application.", "evidence": [0]},
                        "1": {"description": "Enable the second application.", "evidence": [0]},
                    })
                self.reply(200, {"choices": [{"finish_reason": "stop", "message": {
                    "role": "assistant", "content": answer,
                    "reasoning_content": "synthetic-private-reasoning",
                }}], "usage": {"completion_tokens": 4}})

        with socketserver.UnixStreamServer(str(path), Handler) as server:
            server.serve_forever()
        """), encoding="utf-8")
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.defpath)
    monkeypatch.setenv("PYINFRA_MANAGER_MODEL", str(model))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    session = manager_ai.LocalServer()
    monkeypatch.setattr(manager_ai, "SERVER", session)
    try:
        yield model, events, session
    finally:
        session.close()


def read_events(path):
    """Read only synthetic fixture events."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_real_unix_server_reused_and_only_answer_cached(local_engine):
    model, events, session = local_engine
    assert support.model_status()["status"] == "ready"
    assert support.local_description("x = 1", cache_only=True)["status"] == "not-cached"
    assert not events.exists()
    assert support.ai_setup_test(str(model)) == {"status": "generated", "description": ""}
    first = session.process.pid
    assert support.local_description("x = 'synthetic-private-value'") == {
        "status": "generated", "description": "Configure the feature.",
    }
    assert support.local_description("x = 'synthetic-private-value'")["status"] == "cached"
    assert support.local_description("y = 2")["status"] == "generated"
    assert session.process.pid == first
    recorded = read_events(events)
    assert len([item for item in recorded if "start" in item]) == 1
    assert len([item for item in recorded if "request" in item]) == 3
    assert "synthetic-private-value" not in repr(recorded)
    cache = model.parent / "cache" / "pyinfra-manager" / "descriptions"
    assert len(list(cache.glob("*.json"))) == 2
    assert all(json.loads(path.read_text(encoding="utf-8")) == "Configure the feature."
               for path in cache.glob("*.json"))
    socket_path = session.directory
    process = session.process
    session.close()
    assert process.poll() is not None
    assert not socket_path.exists()


def test_server_failure_restarts_and_diagnostics_do_not_leak(local_engine):
    model, _events, session = local_engine
    assert support.local_advice("malformed", support.AdviceOptions(model_name=str(model)))["status"] == "invalid-output"
    first = session.process.pid
    overlong = support.local_advice("long", support.AdviceOptions(model_name=str(model)))
    assert overlong["status"] == "invalid-output" and "501" in overlong["detail"]
    assert session.process.pid == first
    failure = support.local_advice("http-error", support.AdviceOptions(model_name=str(model)))
    assert failure["status"] == "engine-error" and "HTTP 500" in failure["detail"]
    assert "synthetic-private-server-error" not in repr(failure)
    assert session.process is None
    assert support.local_advice("retry", support.AdviceOptions(model_name=str(model)))["status"] == "generated"
    assert session.process.pid != first
    second = session.process
    model.write_bytes(b"modified")
    assert support.local_advice("retry", support.AdviceOptions(model_name=str(model)))["status"] == "generated"
    assert second.poll() is not None
    assert session.process.pid != second.pid


@pytest.mark.parametrize("value", [
    None, {"choices": []},
    {"choices": [{"finish_reason": "tool_calls", "message": {"role": "assistant", "content": "not an answer"}}]},
    {"choices": [{"finish_reason": "stop", "message": {"role": "user", "content": "echo"}}]},
    {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": None}}]},
])
def test_structured_response_rejects_nonassistant_content(value):
    with pytest.raises(manager_ai.ServerError, match="no valid assistant answer"):
        manager_ai.completion_content(value)


@pytest.mark.parametrize("answer", ["", "   ", "invalid\x00answer", "x" * 501])
def test_description_limits_remain_strict(monkeypatch, local_engine, answer):
    model, events, _session = local_engine
    monkeypatch.setattr(support, "request_completion", lambda *_args: answer)
    result = support.local_advice("Describe a task.", support.AdviceOptions(model_name=str(model)))
    assert result["status"] == "invalid-output"
    assert not events.exists()
    assert not list((model.parent / "cache").rglob("*.json"))


def test_smoke_test_requires_expected_answer_and_is_not_cached(monkeypatch, local_engine):
    model, _events, _session = local_engine
    monkeypatch.setattr(support, "request_completion", lambda *_args: "x" * 600 + " Inference works.")
    assert support.ai_setup_test(str(model)) == {"status": "generated", "description": ""}
    assert not list((model.parent / "cache").rglob("*.json"))
    monkeypatch.setattr(support, "request_completion", lambda *_args: "Reply with two words: inference followed by works.")
    assert support.ai_setup_test(str(model))["status"] == "invalid-output"


def worker_exchange(process, root, arguments):
    """Send an explicit request through the same protocol as the Rust frontend."""
    request = {"root": str(root), "entries": ["", ""], "args": arguments}
    process.stdin.write(json.dumps(request) + "\n")
    process.stdin.flush()
    assert select.select([process.stdout], [], [], 10)[0], "worker did not respond"
    return json.loads(process.stdout.readline())["value"]


def test_worker_reuses_model_then_unloads_after_idle_and_eof(monkeypatch, local_engine):
    model, events, _session = local_engine
    monkeypatch.setenv("PYINFRA_MANAGER_AI_IDLE_SECONDS", "1")
    backend = Path(support.__file__).with_name("manager.py")
    with subprocess.Popen(
        [sys.executable, str(backend), "--ai-worker", str(os.getpid())],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    ) as worker:
        try:
            assert worker_exchange(worker, model.parent, ["ai-setup-test", str(model)])["status"] == "generated"
            assert worker_exchange(worker, model.parent, ["ai-setup-test", str(model)])["status"] == "generated"
            starts = [item for item in read_events(events) if "start" in item]
            assert len(starts) == 1
            socket_path = Path(starts[0]["socket"])
            deadline = time.monotonic() + 6
            while socket_path.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert not socket_path.exists()
            assert worker_exchange(worker, model.parent, ["ai-setup-test", str(model)])["status"] == "generated"
            starts = [item for item in read_events(events) if "start" in item]
            assert len(starts) == 2
            worker.stdin.close()
            assert worker.wait(timeout=6) == 0
            assert not Path(starts[1]["socket"]).exists()
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=6)


def _wait_for_slow_ai_request(events):
    """Wait for the local AI worker to record the slow request before cancellation."""
    deadline = time.monotonic() + 10
    recorded = []
    while time.monotonic() < deadline:
        if events.exists():
            recorded = read_events(events)
            if any("slow_feature" in item.get("request", "") for item in recorded):
                break
        time.sleep(0.05)
    assert any("slow_feature" in item.get("request", "") for item in recorded)
    return Path(next(item["socket"] for item in recorded if "start" in item))


def _cancel_local_ai_batch(root, events):
    """Run a local AI worker batch, cancel its live HTTP request and reap its server."""
    backend = Path(support.__file__).with_name("manager.py")
    with subprocess.Popen(
        [sys.executable, str(backend), "--ai-worker", str(os.getpid())],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    ) as worker:
        try:
            request = {"root": str(root), "entries": ["", ""], "args": ["generate-description", "settings"]}
            worker.stdin.write(json.dumps(request) + "\n")
            worker.stdin.flush()
            socket_path = _wait_for_slow_ai_request(events)
            worker.terminate()
            assert worker.wait(timeout=6) == 0
            assert not socket_path.exists()
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=6)


def _assert_cancelled_ai_cache(evidence, target, source):
    """Check completed cache survives, interrupted request is uncached and inventory untouched."""
    for name, status in (("fast_feature", "cached"), ("slow_feature", "not-cached")):
        context = setting_context({"path": name, "kind": "boolean"}, evidence[name])
        assert support.local_description(context, subject="configuration setting",
                                         cache_only=True)["status"] == status
    assert target.read_text(encoding="utf-8") == source


def test_cancel_worker_during_batch_keeps_completed_cache_and_reaps_server(local_engine):
    """Cancel a real in-flight HTTP request, preserving earlier descriptions."""
    model, events, _session = local_engine
    root = model.parent
    data = root / "group_data"
    data.mkdir()
    target = data / "node.py"
    source = "fast_feature = True\nslow_feature = True\n"
    target.write_text(source, encoding="utf-8")
    (root / "deploy.py").write_text("host.data.fast_feature\nhost.data.slow_feature\n", encoding="utf-8")
    evidence = setting_evidence(root, ["deploy.py"], {"fast_feature", "slow_feature"})
    _cancel_local_ai_batch(root, events)
    _assert_cancelled_ai_cache(evidence, target, source)


def test_setting_validation_and_failed_regeneration_preserve_cached_answer(monkeypatch, local_engine):
    model, events, _session = local_engine
    context = {"path": "proton.pass", "kind": "boolean", "uses": [
        {"task": "proton", "use": "if install_pass: install_app()"},
    ]}
    monkeypatch.setattr(support, "request_completion", lambda *_args: "Install Proton Pass.")
    assert support.local_description(context, subject="configuration setting")["status"] == "generated"
    monkeypatch.setattr(support, "request_completion", lambda *_args: "The password for Proton services.")
    result = support.local_description(context, subject="configuration setting", refresh=True)
    assert result["status"] == "invalid-output"
    cached = support.local_description(context, subject="configuration setting", cache_only=True)
    assert cached["description"] == "Install Proton Pass."
    assert cached["last_failure"] == "invalid-output"
    monkeypatch.setattr(support, "request_completion", lambda *_args: "Enable Proton Pass installation.")
    assert support.local_description(context, subject="configuration setting", refresh=True)["status"] == "generated"
    assert "last_failure" not in support.local_description(context, subject="configuration setting", cache_only=True)
    assert not events.exists()
    assert model.is_file()


@pytest.mark.parametrize("reject_schema", [False, True])
def test_grouped_inference_uses_real_json_protocol_and_individual_cache(local_engine, reject_schema):
    """One HTTP request when supported; independent fallback on schema rejection."""
    _model, events, session = local_engine
    task = "schema-rejection" if reject_schema else "app"
    contexts = [{"path": f"app.{name}", "kind": "boolean", "uses": [
        {"task": task, "source": "tasks/app.py", "use": f"if {name}: install_app()"},
    ]} for name in ("one", "two")]
    results = generate_group(contexts, support.local_description)
    assert all(result["status"] == "generated" for result in results)
    requests = [item for item in read_events(events) if "request" in item]
    assert len(requests) == (3 if reject_schema else 1)
    assert requests[0]["structured"]
    assert session.process is not None
    assert len([item for item in read_events(events) if "start" in item]) == 1
    for context, result in zip(contexts, results):
        cached = support.local_description(context, subject="configuration setting", cache_only=True)
        assert cached == {"status": "cached", "description": result["description"]}
    assert len([item for item in read_events(events) if "request" in item]) == len(requests)
