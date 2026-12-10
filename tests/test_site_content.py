"""Regression tests for local documentation content."""

import shutil
from pathlib import Path

from mkdocs.commands.build import build
from mkdocs.config import load_config
import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_homepage_uses_plain_markdown_for_technical_content():
    """The homepage has no custom landing-page or dated promotional sections."""
    homepage = (ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")

    assert "# gpkvt/pyinfra-toolkit" in homepage
    assert "repo_url: https://github.com/gpkvt/pyinfra-toolkit\n" in config
    assert "## Repository contents" in homepage
    assert "## Deployment" in homepage
    assert '<div class="site-hero"' not in homepage
    assert '<section class="changelog-section"' not in homepage
    assert "Changelog: changelog.md" in config


def test_changelog_page_is_generated_from_repository_changelog(tmp_path):
    """Build twice through the real MkDocs lifecycle using one source."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "releasing.md").write_text("# Releasing\n", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(ROOT / "scripts" / "mkdocs_changelog.py",
                    scripts / "mkdocs_changelog.py")
    (docs / "index.md").write_text("# Home\n[Release guide](releasing.md#releasing)\n", encoding="utf-8")
    settings = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
    config_path = tmp_path / "mkdocs.yml"
    config_path.write_text(
        "site_name: Test\nstrict: true\n"
        f"use_directory_urls: {str(settings['use_directory_urls']).lower()}\n"
        "hooks:\n  - scripts/mkdocs_changelog.py\n"
        "nav:\n  - Home: index.md\n  - Changelog: changelog.md\n  - Releasing: releasing.md\n",
        encoding="utf-8",
    )
    source = tmp_path / "CHANGELOG.md"
    for heading in ("First entry", "Updated entry"):
        source.write_text(
            f"# {heading}\n[Releasing](docs/releasing.md)\n"
            "[Release heading](docs/releasing.md#releasing)\n",
            encoding="utf-8",
        )
        build(load_config(config_file=str(config_path)))
        site = tmp_path / "site"
        home = (site / "index.html").read_text(encoding="utf-8")
        page = (site / "changelog.html").read_text(encoding="utf-8")
        assert (site / "releasing.html").is_file()
        assert 'href="releasing.html#releasing"' in home
        assert 'href="changelog.html"' in home
        assert 'href="index.html"' in page
        assert not (site / "changelog" / "index.html").exists()
        assert heading in page
        assert 'href="releasing.html"' in page
        assert 'href="releasing.html#releasing"' in page
        assert 'href="docs/releasing.md"' not in page
        assert not (docs / "changelog.md").exists()
    assert "First entry" not in page
    assert not (ROOT / "docs" / "changelog.md").exists()
    assert "Changelog: changelog.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "scripts/mkdocs_changelog.py" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")


def test_documentation_build_modes_keep_same_search(tmp_path):
    """Load both real configs without downloading assets or building the site."""
    offline = load_config(config_file=str(ROOT / "mkdocs.yml"), site_dir=str(tmp_path / "offline"))
    web = load_config(config_file=str(ROOT / "mkdocs-web.yml"), site_dir=str(tmp_path / "web"))
    assert offline.plugins["material/search"].config == web.plugins["material/search"].config
    assert offline.plugins["material/offline"].config.enabled
    assert offline.plugins["material/privacy"].config.enabled
    assert "material/offline" not in web.plugins
    assert "material/privacy" not in web.plugins
    assert not offline.use_directory_urls and not web.use_directory_urls
