"""Generate the website changelog from the canonical repository file."""

from pathlib import Path

from mkdocs.structure.files import File


ROOT = Path(__file__).resolve().parents[1]


def on_files(files, config):
    """Expose the changelog to MkDocs without writing a duplicate source file."""
    content = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    files.append(File.generated(
        config, "changelog.md",
        content=content.replace("(docs/releasing.md)", "(releasing.md)"),
    ))
    return files
