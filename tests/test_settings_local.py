"""Tests of the file .env.local of kb/settings.py and of a catalog of knowledge bases outside the repository
(kb/mcp_catalog.py open_catalog): a value of .env.local wins over .env, and an alias of a missing database file gives
an error for that alias only."""
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import mcp_catalog  # noqa: E402
import settings  # noqa: E402


class EnvLocalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.env, self.local = self.tmp / '.env', self.tmp / '.env.local'
        for name, path in (('ENV_FILE', self.env), ('ENV_LOCAL_FILE', self.local)):
            patch = mock.patch.object(settings, name, path)
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_value_of_env_local_wins_over_env(self):
        self.env.write_text('# generic values\nMCP_CATALOG=kb/other.json\nSKILL=skills/x.md\n')
        self.assertEqual(settings.value('MCP_CATALOG', ''), 'kb/other.json')
        self.local.write_text('MCP_CATALOG=_local/mcp-catalog.json\n')
        self.assertEqual(settings.read_env(), {'MCP_CATALOG': '_local/mcp-catalog.json', 'SKILL': 'skills/x.md'})
        self.assertEqual(settings.value('MCP_CATALOG', ''), '_local/mcp-catalog.json')
        self.assertEqual(settings.path('MCP_CATALOG', 'x'), (settings.ROOT / '_local/mcp-catalog.json').resolve())
        self.assertEqual(settings.value('SKILL', 'default'), 'skills/x.md')
        self.assertEqual(settings.read_env(self.env)['MCP_CATALOG'], 'kb/other.json')

    def test_env_local_alone_and_no_file(self):
        self.assertEqual(settings.read_env(), {})
        self.assertEqual(settings.value('MCP_CATALOG', 'default'), 'default')
        self.local.write_text('APPLY_CHANGES=true\n')
        self.assertTrue(settings.flag(settings.APPLY_CHANGES))
        self.local.write_text('no pair\n')
        with self.assertRaisesRegex(ValueError, 'no pair'):
            settings.read_env()

    @unittest.skipIf(os.geteuid() == 0, 'the superuser reads each file')
    def test_an_unreadable_env_local_gives_a_warning_beside_the_values_of_env(self):
        self.env.write_text('SKILL=skills/x.md\n')
        self.local.write_text('SKILL=skills/y.md\n')
        self.local.chmod(0)
        with self.assertWarnsRegex(UserWarning, r'the values of \.env\.local do not count'):
            self.assertEqual(settings.value('SKILL', 'default'), 'skills/x.md')

    def test_launch_paths_takes_the_catalog_of_env_local(self):
        self.env.write_text('SKILL=skills/x.md\n')
        self.local.write_text('MCP_CATALOG=_local/mcp-catalog.json\n')
        with mock.patch.dict('os.environ', {}, clear=False) as environ:
            environ.pop('ENGINEERING_SKILLS_BINDING', None)
            config, root = mcp_catalog.launch_paths(None, None)
        self.assertEqual((config, root), ((settings.ROOT / '_local/mcp-catalog.json').resolve(), settings.ROOT))


class OutsideCatalogTest(unittest.TestCase):
    def test_a_missing_database_gives_an_error_for_its_alias_only(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            present = folder / 'present.sqlite3'
            with closing(sqlite3.connect(present)) as db:
                db.executescript((ROOT / 'kb' / 'schema.sql').read_text())
                db.commit()
            config = folder / 'mcp-catalog.json'
            config.write_text(json.dumps({'medical': str(folder / 'absent' / 'medical.sqlite3'),
                                          'present': str(present)}))
            canonical = json.loads((ROOT / 'kb' / 'mcp-catalog.json').read_text())
            with ExitStack() as stack:
                catalog, connections = mcp_catalog.open_catalog(config, stack, settings.ROOT)
                # A query on each package knowledge base answers next to the missing alias. A checkout can lack a database file of
                # the package: Git ignores the largest one, and a copy of a commit holds none.
                held = [alias for alias, path in canonical.items() if (ROOT / path).is_file()]
                for alias in [*held, 'present']:
                    tables = connections[alias].execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'")
                    self.assertGreater(tables.fetchone()[0], 0, alias)
            self.assertEqual(catalog['medical']['error'], 'missing file or not a regular file')
            self.assertEqual(catalog['medical']['tools'], [])
            self.assertNotIn('medical', connections)
            self.assertNotIn('error', catalog['present'])
            self.assertIn('statements', catalog['present']['tools'])
            for alias in canonical:
                self.assertEqual(catalog[alias].get('error'), None if alias in held else 'missing file or not a regular file', alias)
                self.assertEqual(alias in connections, alias in held, alias)


if __name__ == '__main__':
    unittest.main()
