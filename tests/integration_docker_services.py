"""Deploy one Docker service with current images to a disposable GitHub-hosted VM only."""

import base64
import http.client
from http.cookies import SimpleCookie
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.parse import urljoin, urlsplit
import zipfile

import pytest

from conftest import ROOT
from integration_deployment import require_disposable_vm, run
from test_real_deployment import assert_no_changes
from scripts.docker._common import CONFIG, SECRETS, generate_value

START_TIMEOUT = 420
STABLE_SECONDS = 20
VAULT = ROOT / "secrets.json.gpg"


def web(port, path="/", contains="", auth=None, host="localhost"):
    """Require an application page, and follow its redirects like a browser."""
    def check(secrets):
        headers = {"Host": host, "User-Agent": "pyinfra-toolkit-ci"}
        if auth:
            headers["Authorization"] = "Basic " + base64.b64encode(auth(secrets).encode()).decode()
        cookies = SimpleCookie()
        target = path
        for _ in range(6):
            headers["Cookie"] = "; ".join(f"{item.key}={item.coded_value}" for item in cookies.values())
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            try:
                connection.request("GET", target, headers=headers)
                response = connection.getresponse()
                body = response.read().decode("utf-8", "replace")
            finally:
                connection.close()
            for value in response.headers.get_all("Set-Cookie", []):
                cookies.load(value)
            if response.status not in {301, 302, 303, 307, 308}:
                break
            # Applications redirect to their public address, which leads to this port.
            location = urlsplit(urljoin(target, response.headers["Location"]))
            target = location._replace(scheme="", netloc="").geturl() or "/"
        assert response.status == 200, f"port {port} {target} returned HTTP {response.status}"
        assert contains.lower() in body.lower(), f"port {port} {target} does not contain {contains!r}"
    return check


def exchange(port, request, expected, udp=False):
    """Require an exact protocol answer from a service without a web interface."""
    def check(secrets):
        kind = socket.SOCK_DGRAM if udp else socket.SOCK_STREAM
        with socket.socket(socket.AF_INET, kind) as connection:
            connection.settimeout(15)
            connection.connect(("127.0.0.1", port))
            if payload := request(secrets):
                connection.sendall(payload)
            answer = connection.recv(512)
        assert re.match(expected, answer, re.DOTALL), f"port {port} gave an unexpected answer"
    return check


def mqtt_login(secrets):
    """Build an MQTT 3.1.1 CONNECT packet with the configured credentials."""
    fields = ("ci", secrets["username"], secrets["password"])
    payload = b"\x00\x04MQTT\x04\xc2\x00\x3c" + b"".join(
        len(value).to_bytes(2, "big") + value.encode() for value in fields
    )
    assert len(payload) < 128
    return b"\x10" + bytes([len(payload)]) + payload


def dns_question(_secrets):
    """Ask for the address of example.com."""
    return b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"


def office_document_is_imported(_secrets):
    """Require Paperless-ngx, Tika and Gotenberg to import an Office document together."""
    data = Path.home() / ".docker/paperless"
    if not run("sudo", "find", str(data / "media/documents/originals"), "-name", "*.docx").strip():
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as document:
            document.writestr("[Content_Types].xml", (
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                'officedocument.wordprocessingml.document.main+xml"/></Types>'
            ))
            document.writestr("_rels/.rels", (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
            ))
            document.writestr("word/document.xml", (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Synthetic invoice</w:t></w:r></w:p></w:body></w:document>'
            ))
        source = Path("/tmp/ci-invoice.docx")
        source.write_bytes(content.getvalue())
        run("sudo", "install", "-o", "1000", "-g", "1000", "-m", "600", str(source), str(data / "consume/ci-invoice.docx"))
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if run("sudo", "find", str(data / "media/documents/originals"), "-name", "*.docx").strip():
                return
            time.sleep(3)
        raise AssertionError("Paperless-ngx did not import the Office document")


# One or more checks for every module in tasks/docker/.
CHECKS = {
    "adguard_home": [web(3000, "/install.html", "AdGuard")],
    "appflowy": [web(8026, "/api/health"), web(8026, "/gotrue/health", "GoTrue"), web(8026, "/", "AppFlowy")],
    "dnscrypt_proxy": [exchange(5353, dns_question, rb"\x12\x34\x81[\x80\xa0]\x00\x01\x00[^\x00]", udp=True)],
    "firefly-iii": [web(8023, "/login", "Firefly III"), web(8024, "/")],
    "forgejo": [web(8027, "/api/healthz", "pass"), exchange(2222, lambda _secrets: b"", rb"SSH-2\.0-")],
    "grafana": [web(8031, "/api/health", '"ok"'), web(8031, "/api/org", "Main Org", lambda s: f"admin:{s['admin_password']}")],
    "grav": [web(8080, "/", "Grav")],
    "homeassistant": [web(8123, "/manifest.json", "Home Assistant")],
    "homepage": [web(8020, "/", "Homepage", host=CONFIG["homepage"]["domain"]["default"])],
    "huginn": [web(8028, "/users/sign_in", "Huginn")],
    "icinga": [web(8032, "/authentication/login", "Icinga")],
    "linkwarden": [web(8021, "/login", "Linkwarden")],
    "mdmesh": [web(8030, "/", "MDMesh")],
    "miniflux": [web(8081, "/healthcheck", "OK"), web(8081, "/", "Miniflux")],
    "minio": [web(9000, "/minio/health/ready"), web(9001, "/login", "Console")],
    "mosquitto": [exchange(1883, mqtt_login, rb"\x20\x02\x00\x00")],
    "munin": [web(8033, "/", "Munin")],
    "nextcloud": [web(8029, "/status.php", '"installed":true'), web(8090, "/healthcheck", "true")],
    "nocodb": [web(8019, "/api/v1/health")],
    "paperless": [web(8022, "/accounts/login/", "Paperless"), office_document_is_imported],
    "portainer": [web(9002, "/api/status", "Version")],
    "postfix": [exchange(1587, lambda _secrets: b"", rb"220 ")],
    "prometheus": [web(9090, "/-/ready", "Ready"), web(9090, "/api/v1/query?query=up", '"1"')],
    "rabbitmq": [web(15672, "/api/overview", "rabbitmq_version", lambda s: f"{s['username']}:{s['password']}")],
    "redis": [exchange(6379, lambda s: f"AUTH {s['password']}\r\nPING\r\n".encode(), rb"\+OK\r\n")],
    "snipe-it": [web(8025, "/setup", "Snipe-IT", host=CONFIG["snipe-it"]["domain"]["default"])],
    "tasmoadmin": [web(8016, "/login", "TasmoAdmin")],
    "timetagger": [web(8082, "/timetagger/login", "TimeTagger")],
    "vaultwarden": [web(8018, "/alive"), web(8018, "/", "Vaultwarden")],
    "wallabag": [web(8017, "/login", "wallabag")],
    "wg-easy": [web(51821, "/setup/1", "WireGuard")],
}


def service_options(service):
    """Set only the required names; every image and port keeps its deployment default."""
    options = CONFIG.get(service, {})
    return {"domain": options["domain"]["default"]} if "domain" in options else {}


def synthetic_secrets(service):
    """Generate the required credentials exactly as the setup wizard does."""
    result = {}
    for spec in SECRETS.get(service, []):
        if not spec["required"]:
            continue
        if spec["kind"] == "text":
            value = spec["default"]
        elif spec["kind"] == "timetagger":
            value = "ci:$2a$08$0CD1NFiIbancwWsu3se1v.RNR/b7YeZd71yg3cZ/3whGlyU6Iny5i"
        else:
            value = generate_value(spec)
        result[spec["path"][-1]] = value
    return result


def wait_until(check, secrets, timeout):
    """Repeat a check while the application starts, then report the last failure."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return check(secrets)
        except (OSError, AssertionError, http.client.HTTPException):
            if time.monotonic() > deadline:
                raise
            time.sleep(3)


def pulled_new_image(output):
    """Report whether a deployment downloaded a newer image."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", output)
    return bool(re.search(r"^Starting operation: [^\n]* Docker images\s*\n\s*(?:\[?@local\]?) Success", text, re.MULTILINE))


class Service:
    """One deployed Compose project."""

    def __init__(self, name, environment):
        self.name = name
        self.environment = environment
        self.compose = ("docker", "compose", "-f", str(Path.home() / f".docker/{name}/docker-compose.yml"))

    def deploy(self, label):
        """Run deploy.py for this service only."""
        output = subprocess.run(
            [str(Path(sys.executable).parent / "pyinfra"), ".github/ci/docker_inventory.py", "deploy.py",
             "--group-data", ".github/ci/group_data", "--limit", "@local", "--yes"],
            cwd=ROOT, env=self.environment, capture_output=True, text=True, check=False, timeout=1500,
        )
        text = output.stdout + output.stderr
        print(f"::group::{label}\n{text}\n::endgroup::")
        succeeded = output.returncode == 0
        assert succeeded, f"{label} failed"
        return text

    def containers(self, _secrets=None):
        """Require every Compose service to run healthily; return identities and start times."""
        expected = set(run(*self.compose, "config", "--services").split())
        identifiers = run(*self.compose, "ps", "--all", "--quiet").split()
        states = json.loads(run("docker", "inspect", *identifiers)) if identifiers else []
        found = {}
        for state in states:
            name = state["Config"]["Labels"]["com.docker.compose.service"]
            assert state["State"]["Status"] == "running", f"{name} is {state['State']['Status']}"
            health = state["State"].get("Health", {}).get("Status", "healthy")
            assert health == "healthy", f"{name} is {health}"
            found[name] = (state["Id"], state["State"]["StartedAt"])
        assert set(found) == expected, f"missing containers: {sorted(expected - set(found))}"
        return found

    def wait_until_ready(self, secrets):
        """Wait for every container and every check of this application."""
        for check in (self.containers, *CHECKS[self.name]):
            wait_until(check, secrets, START_TIMEOUT)

    def report(self, secrets):
        """Show container states, images and logs without the generated credentials."""
        for command in (("ps", "--all"), ("images",), ("logs", "--no-color", "--tail", "60")):
            result = subprocess.run([*self.compose, *command], capture_output=True, text=True, check=False, timeout=60)
            text = result.stdout + result.stderr
            for value in secrets.values():
                text = text.replace(value, "[redacted]")
            print(f"::group::{self.name}: docker compose {command[0]}\n{text}\n::endgroup::")


@pytest.fixture(name="service")
def deployed_service(tmp_path):
    """Provide the selected service with a throwaway encrypted vault."""
    require_disposable_vm()
    name = os.environ["CI_DOCKER_SERVICE"]
    secrets = synthetic_secrets(name)
    keyring = tmp_path / "gnupg"
    keyring.mkdir(mode=0o700)
    gpg = ("gpg", "--homedir", str(keyring), "--batch", "--quiet")
    run(*gpg, "--passphrase", "", "--quick-generate-key", "ci@example.invalid", "default", "default", "never")
    plaintext = tmp_path / "secrets.json"
    plaintext.write_text(json.dumps({"docker": {name: secrets}}), encoding="utf-8")
    assert not VAULT.exists(), "Refusing to replace an existing vault"
    run(*gpg, "--trust-model", "always", "--recipient", "ci@example.invalid",
        "--output", str(VAULT), "--encrypt", str(plaintext))
    environment = {
        **os.environ, "NO_COLOR": "1", "GNUPGHOME": str(keyring),
        "CI_DOCKER_OPTIONS": json.dumps(service_options(name)),
        "PYINFRA_TOOLKIT_TASKS": f"tasks/docker/{name}.py",
    }
    deployed = Service(name, environment)
    try:
        yield deployed, secrets
    finally:
        VAULT.unlink()
        deployed.report(secrets)


def test_service_starts_restarts_and_stays_unchanged(service):
    deployed, secrets = service
    deployed.deploy("First deployment")
    deployed.wait_until_ready(secrets)
    # A host reboot starts the same containers again on their existing data.
    run(*deployed.compose, "restart", timeout=300)
    deployed.wait_until_ready(secrets)

    before = deployed.containers()
    time.sleep(STABLE_SECONDS)
    assert deployed.containers() == before, "A container restarted after the application was ready"

    output = deployed.deploy("Second deployment")
    if pulled_new_image(output):
        # An image was published during this test; the update itself is correct.
        deployed.wait_until_ready(secrets)
        before = deployed.containers()
        output = deployed.deploy("Deployment after an image update")
    assert_no_changes(output)
    assert deployed.containers() == before, "The second deployment replaced or restarted a container"
