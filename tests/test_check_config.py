"""Verify Nagios status, privacy and subprocess behavior without probing the host."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


def load_plugin():
    path = Path(__file__).resolve().parents[1] / 'scripts/check-config.py'
    spec = importlib.util.spec_from_file_location('check_config', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('statuses,expected', [
    (['current', 'not-declared', 'not-managed'], (0, 'OK')),
    (['current', 'unknown'], (1, 'WARNING')),
    (['current', 'unknown', 'drift'], (2, 'CRITICAL')),
    (['drift'], (2, 'CRITICAL')),
    (['unknown', 'not-managed'], (3, 'UNKNOWN')),
    (['not-declared', 'not-managed'], (3, 'UNKNOWN')),
])
def test_status_and_perfdata(statuses, expected):
    plugin = load_plugin()
    rows = [{'setting': f'field_{index}', 'status': status} for index, status in enumerate(statuses)]
    code, output = plugin.summarize(rows)
    assert (code, output.split(' ', 1)[0]) == expected
    assert '\n' not in output
    metrics = output.split(' | ')[1].split()
    assert set(metrics) == {f"{status.replace('-', '_')}={statuses.count(status)};;;;" for status in plugin.STATUSES}
    for row in rows:
        if row['status'] in {'drift', 'unknown'}:
            assert row['setting'] in output


@pytest.mark.parametrize('rows', [None, [], {}, ['invalid'], [{'setting': 'hostname', 'status': 'invalid'}],
    [{'setting': 'hostname', 'status': 'current', 'value': 'synthetic-secret-716'}],
    [{'setting': 'unsafe\nlabel', 'status': 'current'}],
    [{'setting': 'hostname', 'status': 'current'}] * 2])
def test_invalid_reports(rows):
    with pytest.raises(ValueError):
        load_plugin().summarize(rows)


def test_bounded_details():
    rows = [{'setting': f'field_{index}', 'status': 'drift'} for index in range(12)]
    _, output = load_plugin().summarize(rows)
    assert 'field_9' in output and 'field_10' not in output and '(+2 more)' in output
    assert 'drift=12;;;;' in output


def test_actual_child_process(tmp_path, monkeypatch, capsys):
    plugin = load_plugin()
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    audit = scripts / 'audit-config.py'
    inventory = tmp_path / 'inventory.py'
    inventory.write_text('synthetic-secret-716', encoding='utf-8')
    audit.write_text('import sys, json\nfrom pathlib import Path\n'
                     f'assert sys.argv[1:] == { ["--drift", "--json", "--inventory", str(inventory), "--deep"]!r}\n'
                     'assert Path.cwd() == Path(__file__).resolve().parents[1]\n'
                     'assert sys.stdin.read() == ""\n'
                     'print("synthetic-secret-716", file=sys.stderr)\n'
                     'print(json.dumps([{"setting": "hostname", "status": "drift"}]))\n', encoding='utf-8')
    monkeypatch.setattr(plugin, 'ROOT', tmp_path)
    monkeypatch.chdir(tmp_path)
    assert plugin.main(['--inventory', 'inventory.py', '--deep']) == 2
    captured = capsys.readouterr()
    assert captured.out.startswith('CRITICAL -') and 'hostname' in captured.out
    assert 'synthetic-secret-716' not in captured.out + captured.err
    assert inventory.read_text(encoding='utf-8') == 'synthetic-secret-716'


@pytest.mark.parametrize('failure', ['timeout', 'exit', 'invalid', 'os'])
def test_failures_are_unknown_and_private(monkeypatch, capsys, failure):
    plugin = load_plugin()
    def run(command, **kwargs):
        assert command[0] == sys.executable and kwargs['timeout'] == 7
        assert kwargs['stdin'] == subprocess.DEVNULL and kwargs['check']
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(command, 7, output='synthetic-secret-716')
        if failure == 'exit':
            raise subprocess.CalledProcessError(1, command, stderr='synthetic-secret-716')
        if failure == 'os':
            raise OSError('synthetic-secret-716')
        return subprocess.CompletedProcess(command, 0, 'synthetic-secret-716')
    monkeypatch.setattr(plugin.subprocess, 'run', run)
    assert plugin.main(['--timeout', '7']) == 3
    captured = capsys.readouterr()
    assert captured.out.startswith('UNKNOWN -') and not captured.err
    assert 'synthetic-secret-716' not in captured.out


@pytest.mark.parametrize('args', [['--timeout', '0'], ['--timeout', '86401'], ['--timeout', 'invalid'], ['--unsupported']])
def test_invalid_args(args, capsys):
    with pytest.raises(SystemExit) as error:
        load_plugin().main(args)
    assert error.value.code == 3
    captured = capsys.readouterr()
    assert captured.out.startswith('UNKNOWN -') and not captured.err


def test_verbose_lists_all_problem_rows_and_preserves_summary(monkeypatch, capsys):
    plugin = load_plugin()
    rows = [{'setting': f'field_{index}', 'status': 'unknown', 'reason': 'permission-denied'}
            for index in range(12)]
    rows.append({'setting': 'hostname', 'status': 'drift'})

    def run(command, **kwargs):
        assert command[-1] == '--explain'
        assert kwargs['stdin'] == subprocess.DEVNULL
        return subprocess.CompletedProcess(command, 0, json.dumps(rows))

    monkeypatch.setattr(plugin.subprocess, 'run', run)
    assert plugin.main(['--verbose']) == 2
    captured = capsys.readouterr()
    summary, *details = captured.out.splitlines()
    plain = [{key: value for key, value in row.items() if key != 'reason'} for row in rows]
    assert summary == plugin.summarize(plain)[1]
    assert len(details) == 13
    assert 'field_11: unknown (permission-denied)' in details
    assert 'hostname: drift' in details
    assert not captured.err


@pytest.mark.parametrize('reason', ['synthetic-secret-452', 'permission-denied\nfake', None, []])
def test_verbose_rejects_untrusted_reasons(reason):
    plugin = load_plugin()
    with pytest.raises(ValueError):
        plugin.summarize([{'setting': 'hostname', 'status': 'unknown', 'reason': reason}], verbose=True)


@pytest.mark.parametrize("failure", [False, True])
def test_privileged_retry_is_explicit_and_only_replaces_permission_failures(monkeypatch, capsys, failure):
    plugin = load_plugin()
    monkeypatch.setattr(plugin.os, "geteuid", lambda: 1234)
    initial = [
        {"setting": "sudoers_rules", "status": "unknown", "reason": "permission-denied"},
        {"setting": "cosmic", "status": "unknown", "reason": "incomplete-evidence"},
        {"setting": "tmux", "status": "unknown", "reason": "permission-denied"},
        {"setting": "hostname", "status": "current"},
    ]
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["check"]
        if command[0] == sys.executable:
            assert command[-1] == "--explain"
            return subprocess.CompletedProcess(command, 0, json.dumps(initial))
        assert command[:7] == ["/usr/bin/sudo", "-n", "--", "/usr/bin/python3", "-E", "-s", "-B"]
        assert command[-2:] == ["--privileged-field", "sudoers_rules"]
        if failure:
            raise subprocess.CalledProcessError(1, command, stderr="synthetic-private-output")
        return subprocess.CompletedProcess(command, 0, '[{"setting": "sudoers_rules", "status": "current"}]')

    monkeypatch.setattr(plugin.subprocess, "run", run)
    assert plugin.main(["--verbose"]) == 1
    assert len(calls) == 1
    capsys.readouterr()
    assert plugin.main(["--privileged", "--verbose"]) == 1
    assert len(calls) == 3
    output = capsys.readouterr().out
    assert "tmux: unknown (permission-denied)" in output
    assert "cosmic: unknown (incomplete-evidence)" in output
    assert "synthetic-private-output" not in output
    assert ("sudoers_rules: unknown (privileged-pass-failed)" in output) is failure
    assert ("2 current" in output) is not failure
