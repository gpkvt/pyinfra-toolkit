"""Compare real Caddy template output on disposable paths without live services."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from helpers import caddy_config, caddy_drift, config_drift, docker_config


def test_caddy_saved_policy(tmp_path):
    home = tmp_path / "home"
    directory = home / ".docker/caddy/config-files"
    directory.mkdir(parents=True)
    data = {"docker": {"forgejo": {"domain": "forgejo.example.test"}},
            "docker_sablier": {"enabled": True}, "dehydrated_zones": ["example.test"]}
    _, _, sites, cert_hosts, owners = docker_config.resolve_docker_config(data)
    routes = caddy_config.build_sablier_caddy_config(sites, data["docker"], data["docker_sablier"], owners)
    environment = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"))
    caddyfile = directory / "Caddyfile"
    caddyfile.write_text(environment.get_template("Caddyfile.j2").render(caddy_conf=routes), encoding="utf-8")
    domains = directory / "domains.txt"
    domains.write_text("\n".join(caddy_config.build_domains_file(
        caddy_config.build_dehydrated_certificates(cert_hosts, data["dehydrated_zones"]))), encoding="utf-8")
    before = caddyfile.read_bytes(), domains.read_bytes()
    for field in (caddy_drift.ROUTE_FIELDS - {"docker_hostname_ip"}) | caddy_drift.CERT_FIELDS:
        assert caddy_drift.current(field, data, home, config_drift.UNKNOWN) is True
    assert (caddyfile.read_bytes(), domains.read_bytes()) == before
    caddyfile.write_text("changed", encoding="utf-8")
    assert caddy_drift.current("docker_sablier", data, home, config_drift.UNKNOWN) is False
    domains.write_text("other.example.test", encoding="utf-8")
    assert caddy_drift.current("dehydrated_zones", data, home, config_drift.UNKNOWN) is False
    assert caddy_drift.current("docker_sablier", {**data, "docker": config_drift.UNKNOWN},
                               home, config_drift.UNKNOWN) is None


def test_pinned_caddy_versions(tmp_path):
    path = tmp_path / ".docker/caddy/build/Dockerfile"
    path.parent.mkdir(parents=True)
    path.write_text("FROM caddy:2.11.2-builder AS builder\n"
                    "RUN xcaddy build v2.11.2 --with github.com/sablierapp/sablier-caddy-plugin@v1.0.2\n",
                    encoding="utf-8")
    assert caddy_drift.versions_current({"version": "2.11.2", "sablier_plugin": "v1.0.2"}, tmp_path) is None
    assert caddy_drift.versions_current({"version": "2.11.3"}, tmp_path) is False


def test_generated_hostname_address_is_independent_of_caddy(tmp_path):
    path = tmp_path / "etc/hosts"
    path.parent.mkdir()
    data = {"docker": {"forgejo": {"domain": "forgejo.example.test"}},
            "docker_hostname_ip": "192.0.2.5", "caddy_enabled": False}
    block = "# BEGIN PYINFRA DOCKER HOSTS\n192.0.2.5\tforgejo.example.test\n# END PYINFRA DOCKER HOSTS\n"
    path.write_text("127.0.0.1 localhost\n" + block, encoding="utf-8")

    def current(config=None):
        return caddy_drift.current("docker_hostname_ip", data if config is None else config, tmp_path, config_drift.UNKNOWN, tmp_path)

    before = path.read_bytes()
    assert current() is True
    assert path.read_bytes() == before
    assert current({**data, "docker_hostname_ip": "192.0.2.6"}) is False
    path.write_text(before.decode() + block, encoding="utf-8")
    assert current() is False
    merged = {**data, "hostnames": {"192.0.2.5": ["other.example.test"]}}
    path.write_text("192.0.2.5 other.example.test forgejo.example.test\n", encoding="utf-8")
    assert current(merged) is True
    path.write_text("192.0.2.5 other.example.test\n", encoding="utf-8")
    assert current(merged) is False
