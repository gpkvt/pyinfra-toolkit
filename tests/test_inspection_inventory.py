"""Literal-only operational report inventory parsing; never execute inventory."""

import pytest

from helpers import inspection_inventory as inspection


@pytest.mark.parametrize("expression", ["'/home/tester'", "'/home/' + username", "f'/home/{username}'"])
def test_account_references(tmp_path, expression):
    path = tmp_path / "inventory.py"
    path.write_text(
        f"username = 'tester'\nhomedir = {expression}\n"
        "backup = {'enabled': True, 'sources': [homedir, f'{homedir}/documents']}\n"
        "raise RuntimeError('must never execute')\n", encoding="utf-8"
    )
    before = path.read_bytes(), path.stat().st_mtime_ns
    result = inspection.declarations([path])
    assert result["homedir"] == "/home/tester"
    assert result["backup"]["sources"] == ["/home/tester", "/home/tester/documents"]
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("source", [
    "username = 'tester'\nhomedir = get_home()\n",
    "username = 'tester'\nhomedir = '/home/tester'\nhomedir = '/other'\n",
    "homedir = '/home/' + username\nusername = 'tester'\n",
    "username = 'tester'\nhomedir = f'/home/{username!r}'\n",
    "username = 'tester'\nhomedir = f'/home/{username:>20}'\n",
    "username = 'tester'\nhomedir = '/home/tester'\ndel homedir\n",
    "username = 'tester'\nhomedir = ['not', 'a', 'string']\n",
])
def test_unresolved_identity_does_not_guess(tmp_path, source):
    path = tmp_path / "inventory.py"
    path.write_text(source + "backup = {'sources': [homedir]}\n", encoding="utf-8")
    result = inspection.declarations([path])
    assert result["homedir"] is inspection.UNKNOWN
    assert result["backup"] is inspection.UNKNOWN


def test_references_do_not_cross_files_or_hide_duplicates(tmp_path):
    first, second = tmp_path / "first.py", tmp_path / "second.py"
    first.write_text("username = 'tester'\nhomedir = '/home/tester'\n", encoding="utf-8")
    second.write_text("backup = {'sources': [homedir]}\n", encoding="utf-8")
    result = inspection.declarations([first, second])
    assert result["homedir"] == "/home/tester"
    assert result["backup"] is inspection.UNKNOWN
    first.write_text("username = 'tester'\nhomedir = '/home/tester'\nbackup = {'sources': [homedir]}\n", encoding="utf-8")
    second.write_text("homedir = '/another/home'\n", encoding="utf-8")
    result = inspection.declarations([first, second])
    assert result["homedir"] is result["backup"] is inspection.UNKNOWN


def test_resolved_dictionary_keys_remain_unambiguous(tmp_path):
    path = tmp_path / "inventory.py"
    path.write_text("username = 'tester'\nhomedir = '/home/tester'\n"
                    "backup = {homedir: 1, '/home/tester': 2}\n", encoding="utf-8")
    assert inspection.declarations([path])["backup"] is inspection.UNKNOWN


def test_operational_fields_and_unrelated_values(tmp_path):
    path = tmp_path / "inventory.py"
    path.write_text("docker_sablier = {'enabled': True}\ncaddy_config = {'fixture': {}}\n"
                    "storage = {'enabled': False}\nsecret = 'synthetic-private-unused'\n", encoding="utf-8")
    result = inspection.declarations([path])
    assert result == {"docker_sablier": {"enabled": True}, "caddy_config": {"fixture": {}}, "storage": {"enabled": False}}
