"""Regression tests for the shared documentation page layout."""

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

INTRO_PAGES = (
    "architecture.md",
    "deployment.md",
    "development.md",
    "docker.md",
    "feature-reference.md",
    "index.md",
    "pyinfra-manager.md",
    "secrets.md",
    "system.md",
    "samba.md",
    "tasks.md",
    "tasks-overview.md",
    "templates.md",
    "upstream.md",
)


def test_technical_pages_have_consistent_introductions():
    """Technical guides start with a plain Markdown introduction."""
    for page in INTRO_PAGES:
        content = (DOCS / page).read_text(encoding="utf-8")
        sections = content.split("\n\n")
        assert sections[0].startswith("# "), page
        assert sections[1].strip() and not sections[1].startswith("#"), page
        assert len(sections[2].splitlines()) >= 3, page
        assert all(line.startswith("- **") for line in sections[2].splitlines()), page


def test_documentation_has_no_inline_html():
    """Permit code examples but reject HTML elements in ordinary Markdown."""
    pattern = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^>]*|)>|<!--")
    paths = [*DOCS.rglob("*.md"), *ROOT.glob("*.md")]
    paths.extend((ROOT / "apps").rglob("README.md"))
    for path in paths:
        relative = path.relative_to(ROOT)
        if any(part.startswith(".") or part in {"site", "target", "node_modules"}
               for part in relative.parts):
            continue
        fenced = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced:
                continue
            prose = re.sub(r"`[^`]*`", "", line)
            assert not pattern.search(prose), f"Raw HTML in {relative}: {line}"


def test_configuration_landing_page_introduces_its_topic_links():
    """The configuration overview introduces the focused subpages."""
    content = (DOCS / "configuration.md").read_text(encoding="utf-8")
    sections = content.split("\\n\\n")

    assert sections[0].startswith("# Host configuration")
    assert sections[1].strip() and not sections[1].startswith("#")
    assert sections[2].strip() == "## Start here"
    assert all(line.startswith("- [") for line in sections[3].splitlines())
    for page in (
        "configuration/workstation.md",
        "configuration/system.md",
        "configuration/services.md",
        "configuration/preferences.md",
    ):
        assert page in sections[3]
