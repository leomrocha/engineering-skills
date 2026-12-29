"""Exercise the bound catalog and occurrence review on a new synthetic collection."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import ontology
import passages


class TerminologyReview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / 'terms.sqlite3'
        self.document = self.root / 'paper.md'
        self.document.write_text('# Scope\n' + 'intelligence. ' * 101 + 'Bank.\n')
        self.mapping = self.root / 'map.json'
        self.mapping.write_text(json.dumps({'Scope': 'passage'}))
        with closing(ontology.open_db(self.db, 'init')) as db:
            db.executescript("""
                INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test','Paper');
                INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
                    VALUES('ed','doc','v2','test','urn:paper');
                INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','ed','Scope');
                INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES('passage','s','#S3.SS1.SSS1');
                INSERT INTO kb_domain(domain_id,label) VALUES('a','Cognition'),('b','Finance'),('c','Geography');
            """)
            for key, word, definition in [('a', 'intelligence', 'Cognitive ability'),
                                          ('b', 'bank', 'Financial institution'), ('c', 'bank', 'River edge')]:
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'concept')", (key,))
                db.execute("""INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id)
                           VALUES(?,?,?,?,'domain_passage','passage')""", ('m'+key, key, key, definition))
                fid = ontology.form_id(word, 'en')
                db.execute("""INSERT OR IGNORE INTO kb_lexical_form(form_id,written_form,language,normalized)
                           VALUES(?,?,'en',?)""", (fid, word, word))
                db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,'canonical')",
                           ('m'+key, fid))
            db.execute("UPDATE kb_meaning SET valid_until='2010-01-01' WHERE meaning_id='mc'")
            db.commit()

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', *args], cwd=self.root, text=True, capture_output=True,
                              check=True, timeout=60)

    def test_legacy_form_and_definition_schemas_keep_other_capabilities(self):
        from mcp_catalog import capabilities
        for table, field in [('kb_meaning', 'definitions'), ('kb_meaning_form', 'form_type'),
                             ('kb_lexical_form', 'language'), ('kb_meaning', 'reference_title')]:
            with self.subTest(field=field), closing(sqlite3.connect(':memory:')) as db:
                db.row_factory = sqlite3.Row
                for file in ('schema.sql', 'ontology.sql'):
                    db.executescript((ROOT/'kb'/file).read_text())
                self.assertIn('meanings', capabilities(db)[1])
                columns = [r['name'] for r in db.execute(f'PRAGMA table_info({table})') if r['name'] != field]
                columns[0] += ' TEXT PRIMARY KEY'
                db.execute(f'DROP TABLE {table}')
                db.execute(f"CREATE TABLE {table} ({','.join(columns)})")
                tools = capabilities(db)[1]
                self.assertNotIn('meanings', tools)
                self.assertTrue({'facts','passage_source','statements'} <= set(tools))

    def test_bound_mcp_meanings_and_independent_control(self):
        before = hashlib.sha256(self.db.read_bytes()).digest()
        self.cli(ROOT/'installers/multiclient/adapter/bind_runtime.py', '--project', self.root, '--runtime', ROOT)
        control = self.root/'.engineering-skills'
        (control/'data.json').write_text(json.dumps({'catalog':'catalog.json'}))
        (self.root/'catalog.json').write_text(json.dumps({'fixture':self.db.name}))
        messages = [dict(id=1, method='initialize', params={'protocolVersion':'2025-06-18'}),
                    dict(method='notifications/initialized'), dict(id=2, method='tools/list')]
        for ident, (tool, args) in enumerate([
                ('list_kbs', {}),
                ('meanings', dict(kb='fixture', term='intelligence', language='en')),
                ('meanings', dict(kb='fixture', term='BANK')),
                ('meanings', dict(kb='fixture', term='bank', as_of='2026-01-01')),
                ('meanings', dict(kb='fixture', term='bank', limit=1, offset=1)),
                ('meanings', dict(kb='fixture', term='bank', language='fr')),
                ('meanings', dict(kb='fixture', term='bank', limit=0)),
                ('passage_source', dict(kb='fixture', id='passage'))], 3):
            messages.append(dict(id=ident, method='tools/call', params=dict(name=tool, arguments=args)))
        response = subprocess.run([sys.executable, '-B', control/'run.py', 'kb/resources.py', 'mcp'],
                                  cwd=self.root, text=True, capture_output=True, check=True, timeout=60,
                                  input=''.join(json.dumps(dict(jsonrpc='2.0', **msg))+'\n' for msg in messages))
        replies = {row['id']:row['result'] for row in map(json.loads, response.stdout.splitlines())}
        tools = {tool['name']:tool for tool in replies[2]['tools']}
        self.assertTrue(tools['meanings']['annotations']['readOnlyHint'])
        aliases = {row['kb']:row for row in replies[3]['structuredContent']['result']}
        self.assertIn('meanings', aliases['fixture']['tools'], aliases)
        def result(ident):
            self.assertFalse(replies[ident]['isError'], replies[ident])
            return replies[ident]['structuredContent']['result']['result']
        item, = result(4)
        self.assertEqual((item['definition'], item['domain'], item['passage_id'], item['source_edition'],
                          item['source_locator']), ('Cognitive ability','Cognition','passage','v2','#S3.SS1.SSS1'))
        self.assertEqual([m['meaning_id'] for m in result(5)], ['mb','mc'])
        self.assertEqual(result(6), result(5)[:1])
        self.assertEqual(result(7), result(5)[1:])
        self.assertEqual(result(8), [])
        self.assertEqual(result(9), result(5))      # limit 0 gives every row
        self.assertEqual(result(10)['locator'], item['source_locator'])
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).digest(), before)

    def test_cli_review_and_single_occurrence_decision(self):
        args = [ROOT/'kb/passages.py','find',self.document,'--db',self.db,'--map',self.mapping,
                '--as-of','2009-01-01']
        findings = json.loads(self.cli(*args).stdout)
        occurrences = findings['occurrences']
        self.assertEqual(len(occurrences), 102)
        self.assertTrue(all('meaning_id' not in row for row in occurrences))
        self.assertTrue(all(r['candidate_meaning_ids']==['ma'] for r in occurrences[:-1]))
        self.assertEqual(occurrences[-1]['candidate_meaning_ids'], ['mb','mc'])
        text, spans = passages.spans(self.document)
        for row in occurrences:
            start = spans[0]['start']
            self.assertEqual(text[start+row['start_offset']:start+row['end_offset']], row['matched_text'])
        legacy = json.loads(self.cli(*args, '--auto-resolve').stdout)['occurrences']
        self.assertEqual(legacy[0]['meaning_id'], 'ma')
        self.assertNotIn('meaning_id', legacy[-1])
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, findings)
            reviewed = dict(occurrences[1], meaning_id='ma')
            ontology.load(db, {'occurrences':[reviewed]})
            ontology.load(db, {'occurrences':[reviewed]})
            self.assertEqual(db.execute('SELECT count(*),count(meaning_id) FROM src_entity_occurrence').fetchone()[:],
                             (102,1))
            self.assertEqual(db.execute('SELECT start_offset FROM src_entity_occurrence WHERE meaning_id IS NOT NULL')
                             .fetchone()[0], reviewed['start_offset'])

    def test_cli_long_singleton_and_name_limits(self):
        self.document.write_text('# Scope\nwe use cognitive architecture evaluation protocol design.\n'
                                 'we cite Institute of Applied Cognitive Science and Ada Lovelace.\nAda Lovelace.\n')
        args = [ROOT/'kb/passages.py','terms',self.document,'--language','en']
        result = self.cli(*args, '--min-count','1','--max-words','5','--names')
        self.assertFalse(json.loads(result.stderr)['scope']['exhaustive'])
        found = {row['term']:row for row in json.loads(result.stdout)}
        long_term = 'cognitive architecture evaluation protocol design'
        self.assertEqual(found[long_term]['count'], 1)
        self.assertEqual(found[long_term]['key'], 'Scope')
        self.assertEqual(found['Institute of Applied Cognitive Science']['count'], 1)
        self.assertTrue(found['Ada Lovelace']['name_candidate'])
        self.assertEqual(found['Ada Lovelace']['count'], 2)
        default = json.loads(self.cli(*args, '--min-count','1').stdout)
        self.assertNotIn(long_term, {row['term'] for row in default})
        names = json.loads(self.cli(*args, '--names', '--max-words', '5', '--document', 'doc',
                                    '--map', self.mapping).stdout)['candidates']
        self.assertTrue(any(r['term']=='Institute of Applied Cognitive Science' and r['passage_id']=='passage'
                            and r['method']=='pattern' for r in names))
        result = self.cli(*args, '--max-words', '0')
        self.assertIn('max_words must be between 1 and 32', result.stderr)
        json.loads(result.stdout)
