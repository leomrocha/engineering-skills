"""Exercise project discovery, physical aliases and private source revocation."""
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kb'))
from checks import collected_warnings
from mcp_catalog import catalog_dispatch, catalog_metadata, open_catalog
from project_catalog import add_path, paths_under, project_targets
from resource_private import SCHEMA
from resources import query


class DiscoveryTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve()
        self.local = self.project/'kb/nested'
        self.local.mkdir(parents=True)
        self.private = self.local/'private.sqlite3'
        with closing(sqlite3.connect(self.private)) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO private_record(record_id,revision,access_scope,kind,content) "
                       "VALUES('note',1,'PROJECT','decision','fixture private')")
            db.commit()
        self.private.chmod(0o600)

    def test_discover_content_hardlinks_and_bad_files_by_location(self):
        file = self.local/' extensionless'
        with closing(sqlite3.connect(file)) as db:
            db.executescript((ROOT/'kb/schema.sql').read_text())
        hard = self.local/'hard.db'
        os.link(file,hard)
        (self.local/'corrupt.sqlite').write_bytes(b'not a database')
        (self.local/'cycle').symlink_to(self.project/'kb')
        before = {p:p.read_bytes() for p in (file,hard,self.private)}
        with ExitStack() as stack:
            access = {}
            catalog, connections = open_catalog(None,stack,project=self.project,access=access)
            public, = [info for info in catalog.values() if info.get('layers')==['statements']]
            self.assertEqual(set(public['locations']),{str(p.relative_to(self.project)) for p in (file,hard)})
            error, = [info for info in catalog.values() if 'kb/nested/corrupt.sqlite' in info.get('locations',[])]
            self.assertIn('file is not a database',error['error'])
            private, = access
            dispatch = catalog_dispatch(catalog,query,access)
            row, = dispatch(connections,'private_records',{'kb':private,'term':'fixture'})['result']
            self.assertEqual(row['record_id'],'note')
            self.private.chmod(0o640)
            with self.assertRaisesRegex(ValueError,'access has changed'):
                dispatch(connections,'private_records',{'kb':private})
        self.assertEqual({p:p.read_bytes() for p in before},before)

    def test_a_selection_by_name_looks_at_the_files_with_a_database_name_only(self):
        for name in ('page.md', 'graph.ttl', 'UPPER.SQLITE3', 'two.sqlite3.txt', '.sqlite3'):
            (self.local/name).write_bytes(b'text')
        (self.local/'link.db').symlink_to(self.private)
        looked = []
        with patch.object(Path, 'is_symlink', autospec=True, side_effect=lambda path: looked.append(path.name) or os.path.islink(path)):
            for group, expected in (('local', ['UPPER.SQLITE3', 'private.sqlite3']), ('downloaded', ['UPPER.SQLITE3', 'graph.ttl', 'private.sqlite3'])):
                with self.subTest(group=group):
                    self.assertEqual([path.name for path, _ in paths_under(self.local, group, inspect_headers=False)], expected)
        self.assertEqual({'page.md', 'two.sqlite3.txt'} & set(looked), set())

    def test_a_wrong_alias_and_an_unknown_field_warn_and_the_other_entries_stay(self):
        control, config = self.project/'.engineering-skills/data.json', self.project/'catalogue.json'
        control.parent.mkdir()
        control.write_text(json.dumps(dict(catalog='catalogue.json',inputs=['references'],colour=7)))
        visible = dict(shade=dict(type='string',visible=True))
        config.write_text(json.dumps({'Engineering':'a.sqlite3','engineering':dict(path='b.sqlite3',annotation_extensions=visible)}))
        with self.assertRaisesRegex(ValueError,'differ only in case'):
            catalog_metadata(config,project=self.project)
        config.write_text(json.dumps({'engineering':dict(path='own.sqlite3',annotation_extensions=visible),'mosses':'mosses.sqlite3'}))
        with collected_warnings() as warnings, patch('sys.stderr'):
            canonical, paths, extensions, _, data = catalog_metadata(config,project=self.project)
        self.assertEqual((paths['mosses'],paths['engineering']),(self.project/'mosses.sqlite3',None))
        self.assertIn('engineering',canonical)
        self.assertEqual(extensions,{})         # the extension of the project changes no knowledge base of the package
        self.assertEqual(data['inputs'],['references'])
        alias, field = sorted(warnings)
        self.assertIn("the catalogue file catalogue.json: the package owns the names ['engineering']",alias)
        self.assertIn("project data.json: no program reads the fields ['colour']",field)
        self.assertNotIn(str(self.project),alias+field)
        with patch('sys.stderr'):
            reply = project_targets(self.project)
        names = [row['name'] for row in reply['left_out']]
        self.assertEqual(('mosses' in names,'engineering' in names,reply['kbs']),(True,False,[]))

    def test_command_registers_root_once_and_cross_project_private_query_fails(self):
        external = self.project/'references'
        external.mkdir()
        for expected in (True,False):
            run = subprocess.run([sys.executable,'-B',str(ROOT/'kb/resources.py'),'add-source',str(external)],
                                 cwd=self.project,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(run.stdout),dict(path='references',added=expected))
        with TemporaryDirectory() as other:
            other_project = Path(other)
            self.assertTrue(add_path(other_project,self.private)['added'])
            with ExitStack() as stack:
                access = {}
                catalog,_ = open_catalog(None,stack,project=other_project,access=access)
                errors = [r.get('error','') for r in catalog.values()]
                self.assertTrue(any('private database requires current project authorization' in e for e in errors))
                self.assertEqual(access, {})

    def test_mcp_listing_refreshes_discovered_files_in_same_session(self):
        command = [sys.executable,'-B',str(ROOT/'kb/resources.py'),'mcp','--data-root',str(self.project)]
        with subprocess.Popen(command,cwd=self.project,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as server:
            def send(message):
                print(json.dumps({'jsonrpc':'2.0',**message}),file=server.stdin,flush=True)
                if 'id' in message:
                    return json.loads(server.stdout.readline())['result']
            send(dict(id=1,method='initialize',params=dict(protocolVersion='2025-06-18')))
            send(dict(method='notifications/initialized'))
            def listing(ident):
                return send(dict(id=ident,method='tools/call',params=dict(name='list_kbs',arguments={})))['structuredContent']['result']
            self.assertFalse(any('late' in str(r.get('locations','')) for r in listing(2)))
            with closing(sqlite3.connect(self.local/'late')) as db:
                db.executescript((ROOT/'kb/schema.sql').read_text())
            self.assertTrue(any(r.get('locations')==['kb/nested/late'] and not r.get('error') for r in listing(3)))
            server.stdin.close()
            self.assertEqual(server.wait(timeout=15),0)
