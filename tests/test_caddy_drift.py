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
    assert caddy_drift.current("docker_sablier", data, home, config_drift.UNKNOWN) is None
    assert caddy_drift.current("dehydrated_zones", data, home, config_drift.UNKNOWN) is None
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
