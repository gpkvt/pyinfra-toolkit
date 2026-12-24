"""Regression tests for local documentation content."""

import shutil
from pathlib import Path

from mkdocs.commands.build import build
from mkdocs.config import load_config
from mkdocs.structure.files import Files
import yaml

import mkdocs_changelog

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


def test_changelog_page_is_generated_as_pointer_to_repository_changelog(tmp_path):
    """The built site links to the canonical root changelog, not a copy."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "index.md").write_text("# Home\\n", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(ROOT / "scripts" / "mkdocs_changelog.py",
                    scripts / "mkdocs_changelog.py")
    settings = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
    config_path = tmp_path / "mkdocs.yml"
    config_path.write_text(
        "site_name: Test\\nstrict: true\\n"
        f"use_directory_urls: {str(settings['use_directory_urls']).lower()}\\n"
        "hooks:\\n  - scripts/mkdocs_changelog.py\\n"
        "nav:\\n  - Home: index.md\\n  - Changelog: changelog.md\\n",
        encoding="utf-8",
    )
    build(load_config(config_file=str(config_path)))
    page = (tmp_path / "site" / "changelog.html").read_text(encoding="utf-8")
    assert "canonical project changelog" in page
    assert "CHANGELOG.md on GitHub" in page
    assert "https://github.com/gpkvt/pyinfra-toolkit/blob/main/CHANGELOG.md" in page
    assert not (docs / "changelog.md").exists()
    assert not (tmp_path / "site" / "changelog" / "index.html").exists()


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


def test_changelog_hook_generates_current_content_without_writing_source(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    config_path = tmp_path / "mkdocs.yml"
    config_path.write_text("site_name: Test\n", encoding="utf-8")
    config = load_config(config_file=str(config_path))
    monkeypatch.setattr(mkdocs_changelog, "ROOT", tmp_path)
    source = tmp_path / "CHANGELOG.md"
    original = "# Release\n[Guide](docs/releasing.md#heading)\n[External](https://example.test/docs/a.md)\n"
    source.write_text(original, encoding="utf-8")
    files = Files([])
    config.plugins["test-changelog"] = mkdocs_changelog
    assert config.plugins.on_files(files, config=config) is files
    generated = files.get_file_from_path("changelog.md")
    assert generated.content_string == original.replace("(docs/releasing.md", "(releasing.md")
    assert source.read_text(encoding="utf-8") == original
    assert not (docs / "changelog.md").exists()
