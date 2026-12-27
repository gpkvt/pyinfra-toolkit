"""Exercise static deployment task discovery without importing deploy-time config."""

import ast
from pathlib import Path

import pytest

from helpers.task_selection import _is_include, _literal_includes, _unconditional_includes, _workstation_task_paths, selectable_tasks


def test_is_include_recognizes_supported_name_and_attribute_calls():
    assert not _is_include(ast.parse("include('tasks/server/a.py')").body[0].value)
    assert _is_include(ast.parse("deploy.include('tasks/server/a.py')").body[0].value)
    assert not _is_include(ast.parse("include_tasks('tasks/server/a.py')").body[0].value)
    assert not _is_include(ast.parse("deploy.run('tasks/server/a.py')").body[0].value)


def test_literal_include_discovery_ignores_dynamic_and_missing_arguments():
    tree = ast.parse("""
deploy.include('tasks/server/static.py')
include_selected('tasks/server/selected.py')
include(task_path)
include()
other('tasks/server/not-a-task.py')
""")
    assert _literal_includes(tree) == {"tasks/server/static.py", "tasks/server/selected.py"}


def test_unconditional_includes_only_reads_direct_top_level_calls():
    tree = ast.parse("""
deploy.deploy.include('tasks/server/direct.py')
if enabled:
    include_selected('tasks/server/conditional.py')
def later():
    include_selected('tasks/server/function.py')
include_selected('tasks/server/selected.py')
""")
    assert _unconditional_includes(tree) == {"tasks/server/direct.py", "tasks/server/selected.py"}


def test_workstation_task_paths_reads_literal_tuple_map_and_ignores_dynamic_entries():
    tree = ast.parse("""
for feature, task in (('cosmic', 'cosmic.py'), ('kde', 'kde.py'), (dynamic, 'unknown.py')):
    include_selected(task)
""")
    assert _workstation_task_paths(tree) == {"tasks/workstation/cosmic.py", "tasks/workstation/kde.py"}


def test_selectable_tasks_uses_ast_and_filters_non_task_or_non_python_paths(tmp_path):
    (tmp_path / "deploy.py").write_text("""
deploy.include('tasks/server/base.py')
include('docs/readme.md')
for feature, task in (('cosmic', 'cosmic.py'), ('kde', 'kde.py')):
    pass
""", encoding="utf-8")
    (tmp_path / "tasks/docker_container.py").parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "tasks/docker_container.py").write_text("""
deploy.include('tasks/docker/homepage.py')
include_selected(dynamic_task)
""", encoding="utf-8")
    (tmp_path / "tasks/workstation/cosmic/deploy.py").parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "tasks/workstation/cosmic/deploy.py").write_text("""
deploy.include('tasks/workstation/cosmic/display.py')
""", encoding="utf-8")
    (tmp_path / "tasks/server").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tasks/server/firewall.py").write_text("deploy.include('tasks/server/firewall_rules.py')\n", encoding="utf-8")
    (tmp_path / "tasks/server/vpn.py").write_text("deploy.include('tasks/server/wireguard.py')\n", encoding="utf-8")
    result = selectable_tasks(tmp_path)
    assert result == {
        "tasks/server/base.py", "tasks/workstation/cosmic.py", "tasks/workstation/kde.py",
        "tasks/docker/homepage.py", "tasks/workstation/cosmic/display.py",
        "tasks/server/firewall_rules.py", "tasks/server/wireguard.py",
    }


def test_selectable_tasks_reports_missing_or_invalid_deploy_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        selectable_tasks(tmp_path)
    (tmp_path / "deploy.py").write_text("not valid python !!!", encoding="utf-8")
    with pytest.raises(SyntaxError):
        selectable_tasks(tmp_path)
