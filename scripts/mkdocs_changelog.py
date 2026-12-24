"""Expose a short pointer to the canonical repository changelog in MkDocs."""

from mkdocs.structure.files import File


CHANGELOG_URL = "https://github.com/gpkvt/pyinfra-toolkit/blob/main/CHANGELOG.md"


def on_files(files, config):
    """Generate a documentation page linking to the root changelog."""
    content = (
        "# Changelog\n\n"
        "The canonical project changelog is maintained in the repository root. "
        f"[Read CHANGELOG.md on GitHub]({CHANGELOG_URL}).\n"
    )
    files.append(File.generated(config, "changelog.md", content=content))
    return files
