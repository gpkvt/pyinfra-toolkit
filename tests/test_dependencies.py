"""Regression tests for the single Python dependency manifest."""

import os
import shlex
import subprocess
import sys
import tomllib
from importlib.metadata import requires, version
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_declared_dependencies_are_compatible_and_installed():
    """Validate installed versions against the manifest and upstream requirements."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declarations = project["project"]["dependencies"] + project["project"]["optional-dependencies"]["dev"]
    declared = set()
    for declaration in declarations:
        requirement = Requirement(declaration)
        name = canonicalize_name(requirement.name)
        assert name not in declared, name
        declared.add(name)
        assert requirement.specifier.contains(version(name), prereleases=False), declaration

    for declaration in requires("pyinfra") or []:
        requirement = Requirement(declaration)
        if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
            assert requirement.specifier.contains(version(requirement.name)), declaration


def test_pyinfra_allows_future_stable_releases():
    """Exclude the affected APT release without imposing a maximum version."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirement = next(
        Requirement(item) for item in project["project"]["dependencies"]
        if Requirement(item).name == "pyinfra"
    )
    assert not requirement.specifier.contains("3.11.2")
    assert requirement.specifier.contains("3.11.3")
    assert requirement.specifier.contains("4.0.0")
    assert not requirement.specifier.prereleases
    assert not requirement.specifier.contains("4.1.0rc1", prereleases=False)


def test_dependabot_updates_the_python_manifest():
    """Retain dependency updates for the single manifest."""
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    python = next(update for update in config["updates"] if update["package-ecosystem"] == "pip")
    assert python["directory"] == "/"
    assert not any(entry["dependency-name"] == "pyinfra" for entry in python.get("ignore", []))


@pytest.mark.parametrize(("target", "command", "extra"), [
    ("sync", ["sync"], True),
    ("upgrade", ["sync", "--upgrade"], True),
    ("hooks", ["run", "pre-commit"], True),
    ("lint", ["run", "pre-commit"], True),
    ("lint-advisory", ["run", "python", "-m", "pylint"], True),
    ("test", ["run", "python", "-m", "pytest"], True),
    ("docs", ["run", "python", "-m", "mkdocs", "build", "--strict"], True),
    ("docs-web", ["run", "python", "-m", "mkdocs", "build", "--strict", "--config-file", "mkdocs-web.yml"], True),
    ("compile", ["run", "python", "-m", "compileall"], True),
    ("dry-run", ["run", "pyinfra"], False),
    ("deploy", ["run", "pyinfra"], False),
])
def test_make_selects_development_extra_only_for_development_tools(target, command, extra, monkeypatch):
    """Expand Makefile recipes without running installs or deployments."""
    for variable in ("PYTHON", "PYTEST", "PRE_COMMIT", "MKDOCS", "PYINFRA", "MAKEFLAGS", "MFLAGS"):
        monkeypatch.delenv(variable, raising=False)
    result = subprocess.run(
        ["make", "-n", "-f", str(ROOT / "Makefile"), "UV=uv-test", target],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    invocations = []
    for line in result.stdout.splitlines():
        if "uv-test" not in line:
            continue
        tokens = shlex.split(line.removesuffix("\\"))
        args = tokens[tokens.index("uv-test") + 1:]
        if extra:
            assert args[1:3] == ["--extra", "dev"], args
            args = args[:1] + args[3:]
        else:
            assert "--extra" not in args, args
        invocations.append(args)
    assert any(args[:len(command)] == command for args in invocations)
    if target != "upgrade":
        assert all("--upgrade" not in args for args in invocations)


@pytest.mark.parametrize(("target", "arguments"), [
    ("docs", ["build", "--strict"]),
    ("docs-web", ["build", "--strict", "--config-file", "mkdocs-web.yml"]),
])
def test_docs_ignores_stale_mkdocs_executable(tmp_path, monkeypatch, target, arguments):
    """Both docs targets use the project Python module, not a stale launcher on PATH."""
    for variable in ("UV", "PYTHON", "MKDOCS", "MAKEFLAGS", "MFLAGS", "PYTHONPATH", "PYTHONSAFEPATH"):
        monkeypatch.delenv(variable, raising=False)
    uv = tmp_path / "uv-test"
    uv.write_text(
        '#!/bin/sh\n'
        '[ "$1 $2 $3" = "run --extra dev" ] || exit 98\n'
        'shift 3\n'
        'exec "$@"\n', encoding="utf-8",
    )
    uv.chmod(0o755)
    launcher = tmp_path / "mkdocs"
    launcher.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
    launcher.chmod(0o755)
    (tmp_path / "python").symlink_to(sys.executable)
    (tmp_path / "mkdocs.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "Path('module-args.txt').write_text(repr(sys.argv[1:]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    subprocess.run(
        ["make", "-f", str(ROOT / "Makefile"), f"UV={uv}", target],
        cwd=tmp_path, capture_output=True, text=True, timeout=10, check=True,
    )
    assert (tmp_path / "module-args.txt").read_text(encoding="utf-8") == repr(arguments)
