"""Private, reusable llama.cpp server sessions and bounded JSON inference."""
import atexit
from dataclasses import dataclass
from contextlib import ExitStack, closing
import ctypes
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time


class ServerError(Exception):
    """Only fixed, non-sensitive failure descriptions cross the backend boundary."""

    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def parent_death(parent):
    """Linux: do not leave a child running if its owning process disappears."""
    if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0) != 0:
        raise OSError("Unable to configure process lifetime")
    if os.getppid() != parent:
        raise SystemExit(1)


# An exec wrapper avoids unsafe preexec_fn use and preserves multicall argv[0].
SERVER_EXEC = (
    "import ctypes, os, signal, sys; "
    "parent = int(sys.argv[1]); "
    "ok = ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0) == 0; "
    "sys.exit(1) if not ok or os.getppid() != parent else None; "
    "os.execv(sys.argv[2], sys.argv[2:])"
)


class UnixConnection(http.client.HTTPConnection):
    """HTTP over a private Unix socket, never TCP, DNS, a proxy or a redirect."""

    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class LocalServer:
    """Own one server process; reuse it only for the identical model and engine."""

    def __init__(self):
        self.process = None
        self.directory = None
        self.identity = None
        self.key = None
        self.resources = ExitStack()

    def close(self):
        """Terminate and reap our process before removing its private socket."""
        process, self.process = self.process, None
        self.directory = None
        self.identity = self.key = None
        try:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        finally:
            self.resources.close()

    def start(self, executable, model, identity):
        """Start the installed server with no inherited proxy or server options."""
        self.close()
        # A short private path avoids the Linux Unix-domain socket length limit.
        folder = Path(self.resources.enter_context(
            tempfile.TemporaryDirectory(prefix="pyinfra-ai-", dir="/tmp")))
        self.directory = folder
        self.key = secrets.token_urlsafe(32)
        key_file = folder / "key"
        with os.fdopen(os.open(key_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(self.key + "\n")
        command = [
            sys.executable, "-I", "-c", SERVER_EXEC, str(os.getpid()),
            *executable, "-m", str(model), "-c", "8192", "--parallel", "1",
            "--host", str(folder / "inference.sock"), "--api-key-file", str(key_file),
            "--no-webui", "--no-slots",
        ]
        try:
            # The worker owns this process across requests; close() terminates and reaps it.
            self.process = self.resources.enter_context(subprocess.Popen(
                command, cwd=folder, env={"PATH": os.defpath, "HOME": str(folder)},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ))
        except OSError:
            self.close()
            raise ServerError("unavailable", "Unable to start the installed llama.cpp server.") from None
        self.identity = identity

    def check_process(self):
        """Report exit codes, not arbitrary server logs or filesystem paths."""
        code = self.process.poll()
        if code is not None:
            raise ServerError("engine-error", f"llama.cpp server exited with code {code}. "
                              "Check model compatibility, memory and Unix socket support.")

    def request(self, method, route, payload, timeout):
        """Read a bounded JSON response with no ambient HTTP configuration."""
        with closing(UnixConnection(self.directory / "inference.sock", timeout)) as connection:
            connection.request(method, route, body=None if payload is None else json.dumps(payload),
                               headers={"Authorization": "Bearer " + self.key,
                                        "Content-Type": "application/json"})
            response = connection.getresponse()
            body = response.read(262145)
            if len(body) > 262144:
                raise ServerError("invalid-output", "Server response exceeds the permitted size.")
            try:
                value = json.loads(body)
            except (ValueError, UnicodeError):
                value = None
            return response.status, value

    def ready(self, deadline):
        """Wait for model loading without sending a project prompt."""
        while time.monotonic() < deadline:
            self.check_process()
            try:
                status, value = self.request("GET", "/health", None, max(0.001, min(1, deadline - time.monotonic())))
            except (OSError, http.client.HTTPException):
                pass
            else:
                if status == 200 and isinstance(value, dict) and value.get("status") == "ok":
                    return
                if status not in (200, 503):
                    raise ServerError("engine-error", f"Server health check returned HTTP {status}.")
            time.sleep(0.1)
        raise ServerError("timeout", "The local model did not become ready within 90 seconds.")

    def complete(self, executable, model, prompt, options):
        """Return assistant content only, with one bounded startup/inference deadline."""
        deadline = time.monotonic() + 90
        try:
            if self.identity != options.identity or self.process is None or self.process.poll() is not None:
                self.start(executable, model, options.identity)
                self.ready(deadline)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ServerError("timeout", "Local model startup exceeded the inference deadline.")
            payload = {"messages": [{"role": "user", "content": prompt}],
                       "max_tokens": options.tokens, "stream": False, "temperature": 0.2}
            if options.response_schema is not None:
                payload["response_format"] = {"type": "json_schema", "schema": options.response_schema}
            status, value = self.request("POST", "/v1/chat/completions", payload, remaining)
            if status == 400 and options.response_schema is not None:
                raise ServerError("invalid-output", "Server rejected structured description format.")
            if status != 200:
                raise ServerError("engine-error", f"Local inference returned HTTP {status}. "
                                  "Check the selected model and llama.cpp server compatibility.")
            return completion_content(value)
        except TimeoutError:
            self.close()
            raise ServerError("timeout", "Local inference exceeded 90 seconds.") from None
        except (OSError, http.client.HTTPException):
            self.close()
            raise ServerError("engine-error", "Local server connection failed.") from None
        except ServerError as error:
            if error.status != "invalid-output":
                self.close()
            raise


def completion_content(value):
    """Accept only the structured assistant response, never reasoning or server metadata."""
    try:
        choices = value["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError
        choice = choices[0]
        message = choice["message"]
        if (choice["finish_reason"] not in ("stop", "length")
                or message["role"] != "assistant" or message.get("tool_calls")
                or not isinstance(message["content"], str)):
            raise ValueError
        return message["content"]
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ServerError("invalid-output", "Server returned no valid assistant answer.") from None


SERVER = LocalServer()
atexit.register(SERVER.close)


@dataclass(frozen=True)
class CompletionOptions:
    """Token budget, server identity and optional constrained response schema."""

    tokens: int
    identity: tuple
    response_schema: dict | None = None


def request_completion(executable, model, prompt, options):
    """Reuse the operation-owned or desktop-worker-owned local server."""
    return SERVER.complete(executable, model, prompt, options)


def stop_server(unless_model=None):
    """Unload the current model, except when saving the already tested model."""
    if unless_model is None or SERVER.identity is None or SERVER.identity[0] != unless_model:
        SERVER.close()


def ai_worker(parent, handler):
    """Keep the model loaded between requests; unload after inactivity or exit."""
    def terminate(_signal, _frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, terminate)
    parent_death(parent)
    try:
        try:
            idle = min(3600, max(1, int(os.environ.get("PYINFRA_MANAGER_AI_IDLE_SECONDS", "120"))))
        except ValueError:
            idle = 120
        while True:
            if not select.select([sys.stdin], [], [], idle)[0]:
                stop_server()
                continue
            line = sys.stdin.readline()
            if not line:
                break
            try:
                response = handler(json.loads(line))
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                response = {"error": "Local AI worker request failed"}
            print(json.dumps(response), flush=True)
    finally:
        stop_server()


def valid_setting_answer(value, kind):
    """Reject clear type contradictions and non-description output before caching."""
    if value.strip().rstrip(".").upper() == "UNKNOWN":
        return True
    if re.search(r"https?://|\x60|[<>{}]|(?:^|\s)(?:sudo|curl|wget)\s", value, re.IGNORECASE):
        return False
    if kind == "boolean" and re.search(
            r"\b(?:is|stores?|contains?|specifies?|sets?)\s+(?:(?:the|a|an|your|user's)\s+)?"
            r"(?:password|passphrase|credential|api key|access token)\b|\bpassword for\b",
            value, re.IGNORECASE):
        return False
    return True


def write_private_json(path, value):
    """Atomically replace a cache file with a private JSON value."""
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def cached_failure(path):
    """Read only fixed diagnostic statuses, never raw model output."""
    if path.is_file() and not path.is_symlink():
        try:
            status = json.loads(path.read_text(encoding="utf-8"))
            if status in ("invalid-output", "timeout", "engine-error", "unavailable"):
                return {"last_failure": status}
        except (OSError, ValueError):
            pass
    return {}


def record_description_failure(path, status):
    """Record a safe reason without changing a previously validated answer."""
    if status in ("invalid-output", "timeout", "engine-error", "unavailable"):
        write_private_json(path, status)
