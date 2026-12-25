"""Exercise the stdio catalog against shipped snapshots and operator-created KBs."""
from contextlib import ExitStack, closing, contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

KB = Path(__file__).resolve().parents[1] / 'kb'
sys.path.insert(0, str(KB))
from mcp_catalog import (CATALOG_TOOLS, catalog_dispatch, has_subject_forms, open_catalog, read_annotation_extensions,
                         read_config, records)


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


@contextmanager
def client(*args, runtime=KB, launcher=None, cwd=None):
    command = [launcher, "kb/resources.py"] if launcher else [runtime/"resources.py"]
    with subprocess.Popen([sys.executable, '-B', *command, *args],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=cwd) as process:
        ident = 0

        def send(method, params=None, notify=False):
            nonlocal ident
            request = dict(jsonrpc='2.0', method=method, params=params or {})
            if not notify:
                ident += 1
                request['id'] = ident
            print(json.dumps(request), file=process.stdin, flush=True)
            if not notify:
                reply = json.loads(process.stdout.readline())
                if reply['id'] != ident:
                    raise AssertionError('mismatched response ID')
                return reply['result']

        try:
            result = send('initialize', dict(protocolVersion='2025-06-18', capabilities={},
                                            clientInfo=dict(name='catalog-test', version='1')))
            assert result['protocolVersion'] == '2025-06-18'
            send('notifications/initialized', notify=True)
            yield send
        finally:
            process.stdin.close()
            if process.wait(timeout=10):
                raise AssertionError('stdio server failed')


class Catalog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.config = self.root/'catalog.json'

    def call(self, send, name, **args):
        reply = send('tools/call', dict(name=name, arguments=args))
        self.assertFalse(reply['isError'], reply['content'])
        result = reply['structuredContent']['result']
        self.assertEqual(result, json.loads(reply['content'][0]['text']))
        if name == 'list_kbs':
            return result
        self.assertEqual(result['kb'], args['kb'])
        return result['result']

    def test_search_tool_advertises_page_continuation(self):
        description, keys, _ = CATALOG_TOOLS['search_kbs']
        self.assertIn('page.next_offset', description)
        self.assertIn('page.snapshot', description)
        self.assertTrue({'offset', 'snapshot', 'mode'} <= set(keys.split()))

    def test_impact_tool_lists_dependents_through_the_catalog_dispatch(self):
        from resource_mcp import tools_list, validate_arguments
        schema = next(tool for tool in tools_list(CATALOG_TOOLS) if tool['name'] == 'impact')
        exact_record_tools = {"fact_record", "private_record_exact"}
        self.assertTrue(exact_record_tools <= CATALOG_TOOLS.keys())
        self.assertEqual(len(CATALOG_TOOLS.keys() - exact_record_tools), 21)
        self.assertEqual(schema['inputSchema']['properties']['relations']['type'], 'array')
        self.assertEqual(schema['inputSchema']['properties']['depth']['type'], 'integer')
        self.assertEqual(schema['inputSchema']['required'], ['kb', 'kind', 'id'])
        self.assertTrue(schema['annotations']['readOnlyHint'])
        validate_arguments('impact', dict(kb='k', kind='statement', id='A', relations=['uses'], depth=1), CATALOG_TOOLS)
        with self.assertRaisesRegex(ValueError, 'invalid type for depth'):
            validate_arguments('impact', dict(kb='k', kind='statement', id='A', depth='1'), CATALOG_TOOLS)
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.execute("INSERT INTO source_document VALUES('D','Fixture','Impact fixture',NULL,NULL)")
            db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:impact',NULL,NULL)")
            db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
            db.executemany(
                "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
                "acquisition) VALUES(?,'S','definition','Fixture','fixture','','active','fixture')",
                [('A',), ('B',), ('C',)])
            db.executemany("INSERT INTO statement_relationship VALUES(?,'uses',?,'fixture',NULL,NULL)",
                           [('B', 'A'), ('C', 'B')])
            db.commit()
            db.execute('PRAGMA query_only=ON')
            dispatch = catalog_dispatch({'k': {'kb': 'k', 'tools': ['statements', 'statement_source']}}, None)
            reply = dispatch({'k': db}, 'impact', dict(kb='k', kind='statement', id='A', relations=['uses'], depth=1))
            self.assertEqual(reply['kb'], 'k')
            result = reply['result']
            self.assertEqual([(row['id'], row['depth']) for row in result['dependents']], [('B', 1)])
            self.assertEqual((result['outcome'], result['reasons'], result['relations']),
                             ('incomplete', ['depth limit'], ['uses']))
            full = dispatch({'k': db}, 'impact', dict(kb='k', kind='statement', id='A', relations=['uses']))['result']
            self.assertEqual([row['id'] for row in full['dependents']], ['B', 'C'])
            self.assertEqual(full['outcome'], 'complete')
            with self.assertRaisesRegex(ValueError, 'private-impact'):
                dispatch({'k': db}, 'impact', dict(kb='k', kind='private', id='A'))
            self.assertFalse(db.in_transaction)

    def test_impact_cli_and_stdio_match_on_catalog(self):
        paths = {alias: KB.parent / path for alias, path in json.loads((KB/'mcp-catalog.json').read_text()).items()}
        if not all(path.is_file() for path in paths.values()):
            self.skipTest('the three catalog inputs are unavailable')
        before = {alias:digest(path) for alias,path in paths.items()}
        with client('mcp') as send:
            inventory = {item['kb']:item for item in self.call(send,'list_kbs')}
            for alias,path in paths.items():
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
                    fact, passage = db.execute("SELECT fact_id,passage_id FROM kb_fact WHERE origin='asserted' "
                                               "AND passage_id IS NOT NULL ORDER BY fact_id LIMIT 1").fetchone()
                for kind, ident in [('fact',fact), ('passage',passage)]:
                    payload = dict(kb=alias,kind=kind,id=ident,depth=1,relations=['asserted-passage'])
                    reply = self.call(send, 'impact', **payload)
                    cmd = subprocess.run([sys.executable,'-B',KB/'resources.py','--db',path,'impact'],
                                         input=json.dumps(payload), text=True, capture_output=True, check=True)
                    self.assertEqual(json.loads(cmd.stdout), reply)
                    self.assertIn(kind, inventory[alias]['impact_kinds'])
                self.assertIn('impact', inventory[alias]['tools'])
                self.assertTrue(self.call(send,'facts',kb=alias,term=fact,limit=1))
            self.assertEqual(self.call(send,'impact',kb='engineering',kind='resource',
                                       id='R-SEH-CHANGE-IMPACT',rev=1)['root']['revision'],1)
        self.assertEqual(before, {alias:digest(path) for alias,path in paths.items()})

    def test_impact_validation_and_discovery_actions(self):
        from catalog_search import search_kbs
        from search_index import build_index
        path = self.root/'fixture.sqlite3'
        self.config.write_text(json.dumps({'sample':str(path)}))
        with closing(statement_source(path,[('id-a','sample')])) as db, client('mcp','--config',self.config) as send:
            catalog = {'sample':dict(kb='sample', tools=['statements','statement_source']),
                       'missing':dict(kb='missing', tools=[], error='unavailable')}
            dispatch = catalog_dispatch(catalog,None,providers={'other':dict(edition='1')})
            aliases = {i['kb']:i for i in dispatch({'sample':db},'list_kbs',{})}
            for alias in ('missing','other'):
                self.assertNotIn('impact', aliases[alias]['tools'])
                with self.assertRaises(ValueError):
                    dispatch({'sample':db},'impact',dict(kb=alias, kind='statement', id='id-a'))
            for field,value in [('relation',['uses']),('rev',3),('limit',-1),('depth','1')]:
                payload = dict(kind='statement',id='id-a',**{field:value})
                cmd = subprocess.run([sys.executable,'-B',KB/'resources.py','--db',path,'impact'],
                                     input=json.dumps(payload), text=True, capture_output=True)
                self.assertNotEqual(cmd.returncode,0)
                self.assertIn(field,cmd.stderr)
                reply = send('tools/call', dict(name='impact',arguments=dict(payload,kb='sample')))
                self.assertTrue(reply['isError'])
                self.assertIn(field,reply['content'][0]['text'])
            for built in (False,True):
                if built:
                    build_index(path)
                result = search_kbs({'sample':db},catalog,dict(kinds=['discovery'],term='sample',page_size=2,
                                                              sources=['sample']),dispatch,records)
                action = result['sources'][0]['action']
                self.assertIn('discovery',action)
                self.assertNotIn('Build',action)

    def test_impact_command_reads_one_file_read_only(self):
        path = self.root/'impact.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            db.executescript((KB/'schema.sql').read_text())
            db.execute("INSERT INTO source_document VALUES('D','Fixture','Impact fixture',NULL,NULL)")
            db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:impact',NULL,NULL)")
            db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
            db.executemany(
                "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
                "acquisition) VALUES(?,'S','definition','Fixture','fixture','','active','fixture')", [('A',), ('B',)])
            db.execute("INSERT INTO statement_relationship VALUES('B','depends_on','A','fixture',NULL,NULL)")
            db.commit()
        before = digest(path)
        done = subprocess.run([sys.executable, '-B', KB/'resources.py', '--db', path, 'impact'],
                              input=json.dumps(dict(kind='statement', id='A', relations=['depends_on'])),
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result['root']['kb'], 'impact')
        self.assertEqual([row['id'] for row in result['dependents']], ['B'])
        self.assertEqual(result['outcome'], 'complete')
        self.assertEqual(digest(path), before)
        self.assertEqual(sorted(item.name for item in self.root.iterdir()), ['impact.sqlite3'])

    def test_fact_search_without_form_tables_keeps_matching_fact_fields(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB/'ontology.sql').read_text())
            db.execute('DROP TABLE kb_meaning_form')
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) "
                       "VALUES('f','sample-subject','p','o','asserted','source')")
            self.assertEqual([row['fact_id'] for row in records(db,'facts',{'term':'sample-subject'})], ['f'])
            self.assertEqual(records(db,'facts',{'term':'sample subject'}), [])
            db.execute("CREATE VIEW kb_meaning_form AS SELECT 'm' AS meaning_id, 'label' AS form_id")
            self.assertFalse(has_subject_forms(db))
            self.assertEqual([row['fact_id'] for row in records(db,'facts',{'term':'sample-subject'})], ['f'])

    def test_fact_search_returns_object_forms_language_and_source_evidence(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test publisher','Joinery guide')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed','doc','3','test','https://example.test/guide')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','§5.2')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) "
                       "VALUES('p-form','sec',1,'PDF page 12','Traditional frame method')")
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','joinery')")
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('method:01','concept')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                       "VALUES('m-01','method:01','d','traditional frame method','domain_passage','p-form')")
            db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) "
                       "VALUES('f-ja','足固め・二方差し','ja','足固め・二方差し')")
            db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) "
                       "VALUES('f-ja-alias','足固め','ja','足固め')")
            db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,passage_id) "
                       "VALUES('m-01','f-ja','canonical','p-form')")
            db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,passage_id) "
                       "VALUES('m-01','f-ja-alias','variant','p-form')")
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('fact-01','assembly:01','uses-method','method:01','entity','asserted','p-form')")
            rows=records(db,'facts',{'term':'足固め・二方差し'})
            self.assertEqual([row['fact_id'] for row in rows],['fact-01'])
            form=rows[0]['object_entity']['canonical_forms'][0]
            self.assertEqual((form['written_form'],form['language'],form['form_type']),
                             ('足固め・二方差し','ja','canonical'))
            self.assertEqual(form['evidence']['passage_id'],'p-form')
            self.assertEqual(form['evidence']['locator'],'PDF page 12')
            self.assertEqual(form['evidence']['revision'],'3')
            alias=rows[0]['object_entity']['aliases'][0]
            self.assertEqual((alias['written_form'],alias['language'],alias['form_type']),('足固め','ja','variant'))
            self.assertEqual(alias['evidence']['passage_id'],'p-form')
            self.assertEqual(records(db,'facts',{'term':'足固め'})[0]['fact_id'],'fact-01')

    def test_fact_search_returns_public_annotations_and_preserves_citations(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test publisher','Drawing')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed','doc','1','test','https://example.test/drawing')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','Sheet 1')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) "
                       "VALUES('p-annotated','sec',1,'Central profile','Dimension callout')")
            annotations={
                'printed_values':['.30','.70'],
                'unit_status':'unknown; the source drawing states no unit for these callouts',
                'span_language':'ja',
                'punctuation_review':[{'location':'Upper-right plan','readable_digits':'30',
                                       'unresolved':'Small point overlaps the printed line.',
                                       'reviewer_email':'private@example.test'}],
                'source_id':'SRC-01','view':'上部胴付平面','printed_scale':'縮尺 拾分之壹',
                'mapping_justification':'manual source review','confidence':0.9,'mapping_date':'2026-12-16',
                'project_code':'P-7',
                'author_id':'orcid:private','private_note':'do not expose','unrecognized_field':'secret',
            }
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,datatype,language,origin,"
                       "passage_id,annotations) VALUES('fact-public','joint:01','dimension','.30 .70','literal',"
                       "'xsd:string',NULL,'asserted','p-annotated',?)",(json.dumps(annotations,ensure_ascii=False),))
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('fact-empty','joint:01','label','joint','literal','asserted','p-annotated')")
            catalog={'fixture':{'tools':['facts','passage_source'], '_annotation_extensions': {
                'project_code': {'type':'string','visible':True}}},
                     'other':{'tools':['facts','passage_source']}}
            dispatch=catalog_dispatch(catalog,None)
            databases={'fixture':db,'other':db}
            self.assertNotIn('_annotation_extensions', dispatch(databases,'list_kbs',{} )[0])
            rows=dispatch(databases,'facts',{'kb':'fixture','term':'fact-public'})['result']
            self.assertEqual(len(rows),1)
            hit=rows[0]
            self.assertEqual(hit['annotations'],{
                'confidence':0.9,'mapping_date':'2026-12-16','mapping_justification':'manual source review',
                'printed_scale':'縮尺 拾分之壹','printed_values':['.30','.70'],
                'punctuation_review':[{'location':'Upper-right plan','readable_digits':'30',
                                       'unresolved':'Small point overlaps the printed line.'}],
                'source_id':'SRC-01','span_language':'ja',
                'unit_status':'unknown; the source drawing states no unit for these callouts',
                'view':'上部胴付平面','project_code':'P-7',
            })
            self.assertEqual((hit['object'],hit['datatype'],hit['passage_id']),('.30 .70','xsd:string','p-annotated'))
            self.assertNotIn('author_id',hit['annotations'])
            self.assertNotIn('private_note',hit['annotations'])
            self.assertNotIn('unrecognized_field',hit['annotations'])
            other,=dispatch(databases,'facts',{'kb':'other','term':'fact-public'})['result']
            self.assertNotIn('project_code',other['annotations'])
            self.assertEqual(hit['annotations']['project_code'],'P-7')
            source=dispatch(databases,'passage_source',{'kb':'fixture','id':'p-annotated'})['result']
            self.assertEqual((source['passage_id'],source['locator'],source['summary']),
                             ('p-annotated','Central profile','Dimension callout'))
            unannotated,=dispatch(databases,'facts',{'kb':'fixture','term':'fact-empty'})['result']
            self.assertNotIn('annotations',unannotated)
            self.assertEqual(unannotated['passage_id'],'p-annotated')

    def test_fact_search_keeps_legacy_schema_without_annotations_column(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.create_function('as_of_date',0,lambda:'2026-12-16',deterministic=True)
            # A layer without the column stores no view that names it.
            for view in [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='view'")]:
                db.execute(f'DROP VIEW {view}')
            db.execute('ALTER TABLE kb_fact DROP COLUMN annotations')
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('fact-legacy','legacy:subject','label','legacy','literal','asserted','source')")
            hit,=records(db,'facts',{'term':'fact-legacy'})
            self.assertEqual((hit['fact_id'],hit['object']),('fact-legacy','legacy'))
            self.assertNotIn('annotations',hit)

    def test_statement_search_accepts_exact_alias_without_a_type_axiom(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','W3C','RDF')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('e','d','1','test','urn:rdf')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','line 51')")
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,"
                       "scope,limits,status,acquisition) VALUES('q','s','definition','A statement subject',"
                       "'RDF vocabulary','publisher wording','active','fixture')")
            db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES('rdf:subject','zxx','q','s')")
            hit, = records(db,'statements',{'term':'RDF:SUBJECT'},alias='ontology-engineering')
            self.assertEqual((hit['statement_kind'],hit['locator']), ('definition','line 51'))
            self.assertEqual(records(db,'statements',{'term':'rdf:sub'},alias='ontology-engineering'), [])
            self.assertNotIn('ontology_meaning', hit)
            db.executescript((KB/'ontology.sql').read_text())
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('rdf:subject','rdf_property')")
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','RDF')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES('p','s','line 51')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                       "VALUES('q','rdf:subject','d','A statement subject','domain_passage','p')")
            hit, = records(db,'statements',{'term':'rdf:subject'})
            self.assertNotIn('ontology_meaning', hit)  # Matching ID and wording alone do not entail a link.
            db.execute("UPDATE src_source_passage SET statement_id='q' WHERE passage_id='p'")
            hit, = records(db,'statements',{'term':'rdf:subject'})
            self.assertEqual([(meaning['entity_id'], meaning['kind']) for meaning in hit['ontology_meanings']],
                             [('rdf:subject', 'rdf_property')])
            self.assertEqual(records(db,'statement_source',{'id':'q'})['ontology_meanings'], hit['ontology_meanings'])
            db.execute("UPDATE kb_meaning SET definition='Different scoped wording' WHERE meaning_id='q'")
            self.assertNotIn('ontology_meaning', records(db,'statement_source',{'id':'q'}))


    def test_shipped_snapshots(self):
        files = {k: KB.parent/v for k, v in json.loads((KB/'mcp-catalog.json').read_text()).items()}
        if any(not path.is_file() for path in files.values()):
            self.skipTest('requires the three official databases')
        before = {p: digest(p) for p in files.values()}
        binder = KB.parent/'installers/multiclient/adapter/bind_runtime.py'
        subprocess.run([sys.executable, '-B', binder, '--project', self.root, '--runtime', KB.parent],
                       check=True, capture_output=True)
        helper = self.root/'.engineering-skills/run.py'
        self.assertFalse(list(self.root.rglob('*.sqlite3')))
        with client('mcp', launcher=helper, cwd=self.root) as send:
            for row in self.call(send, 'list_kbs'):
                self.assertIn('no designated', row['error'])
        data = self.root/'data'
        (data/'.git').mkdir(parents=True)
        wrong = data/'kb/engineering/engineering.sqlite3'
        wrong.parent.mkdir(parents=True)
        with closing(sqlite3.connect(wrong)) as db:
            db.executescript((KB/'schema.sql').read_text())
        owner_file = helper.parent/'data.json'
        owner_file.write_text(json.dumps(dict(data_root=str(data))))
        with client('mcp', launcher=helper, cwd=self.root) as send:
            rows = {row['kb']: row for row in self.call(send, 'list_kbs')}
            self.assertIn('expected ontology', rows['engineering']['error'])
            self.assertIn('missing file', rows['controlled-language']['error'])
        self.config.write_text(json.dumps(dict(project=str(wrong))))
        owner_file.write_text(json.dumps(dict(data_root=str(KB.parent), catalog=self.config.name)))
        deny = subprocess.run([sys.executable, '-B', helper, 'kb/resources.py', '--db',
                               files['engineering'], 'mcp'], capture_output=True, text=True)
        self.assertNotEqual(deny.returncode, 0)
        self.assertIn('bound MCP', deny.stderr)
        private_digest = digest(wrong)
        with client('mcp', launcher=helper, cwd=self.root) as send:
            tools = send('tools/list')['tools']
            self.assertTrue(all(t['annotations']['readOnlyHint'] for t in tools))
            listed = {r['kb']: r for r in self.call(send, 'list_kbs')}
            self.assertEqual(set(listed), {'project', *files})
            self.assertEqual(self.call(send, 'statements', kb='project'), [])
            retired = send('tools/call', dict(name='discover',arguments={'kb':'engineering-resources'}))
            self.assertTrue(retired['isError'])
            self.assertIn('unknown KB alias',retired['content'][0]['text'])

            self.assertEqual(digest(wrong), private_digest)
            for alias, path in files.items():
                with self.subTest(alias=alias), closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
                    self.assertNotIn('error', listed[alias])
                    if alias == 'engineering':
                        hit, = self.call(send, 'discover', kb=alias, term='R-FHWA-METHOD', method='exact', history=False)
                        pins = dict(kb=alias, id=hit['id'], rev=hit['rev'])
                        resource = self.call(send, 'get', **pins)
                        source = self.call(send, 'source', **pins)
                        self.assertEqual(source['citation'], resource['citation'])
                        self.assertEqual(source['citation']['locator'], hit['locator'])
                        statement = self.call(send, 'statement_source', kb=alias, id=resource['source'])
                        self.assertEqual(source['indexed_paraphrase'], statement['statement_text'])
                        self.call(send, 'evaluate', **pins)
                        self.call(send, 'select', kb=alias, kind=resource['kind'], scope=resource['scope'], goal=resource['goal'])
                    fact_id, passage_id, locator, edition, revision, url = db.execute("""
                        SELECT f.fact_id,p.passage_id,p.locator,s.edition_id,e.revision,e.url FROM kb_fact f
                        JOIN src_source_passage p USING(passage_id) JOIN document_section s USING(section_id)
                        JOIN document_edition e USING(edition_id) WHERE f.origin='asserted' LIMIT 1""").fetchone()
                    hits = self.call(send, 'facts', kb=alias, term=fact_id)
                    fact = next(row for row in hits if row['fact_id'] == fact_id)
                    self.assertEqual(fact['passage_id'], passage_id)
                    source = self.call(send, 'passage_source', kb=alias, id=passage_id)
                    self.assertEqual((source['locator'], source['edition_id'], source['revision'], source['url']), (locator, edition, revision, url))
                    self.assertIn(source, self.call(send, 'passages', kb=alias, term=passage_id))
        self.assertEqual(before, {p: digest(p) for p in files.values()})

    def test_local_settings_and_isolation(self):
        # A separate runtime owns this .env. The source checkout stays intact.
        runtime = self.root/'runtime'/'kb'
        runtime.mkdir(parents=True)
        shutil.copy(KB/'mcp-catalog.json', runtime)
        canonical = json.loads((KB/'mcp-catalog.json').read_text())
        for script in KB.glob('*.py'):
            shutil.copy(script, runtime)
        for relative in (
            'harness/__init__.py', 'harness/commands.py', 'harness/components.py',
            'harness/local_models.py', 'harness/vector_models.py', 'harness/policy.py', 'harness/state.py', 'contracts/engineering-commands.json',
        ):
            target = runtime.parent / relative
            target.parent.mkdir(exist_ok=True)
            shutil.copy(KB.parent / relative, target)
        (runtime.parent/'.env').write_text('MCP_CATALOG=../catalog.json\n')
        entries = {}
        for alias in ('local-statements', 'local-ontology'):
            path = self.root/(alias+'.db')
            entries[alias] = path.name
            with closing(sqlite3.connect(path)) as db:
                db.executescript((KB/'schema.sql').read_text())
                db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','issuer',?)", (alias,))
                db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','d','1','test','urn:test')")
                db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','page 1')")
                db.execute("""INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition)
                              VALUES('shared','s','definition','sample','local','test','active','fixture')""")
                if alias == 'local-ontology':
                    db.executescript((KB/'ontology.sql').read_text())
                    db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator) VALUES('p','s','shared','line 2')")
                    db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES('f','s','p','o','asserted','p')")
                db.commit()
        (self.root/'link.db').symlink_to(self.root/entries['local-ontology'])
        (self.root/'bad.db').write_bytes(b'not sqlite')
        with closing(sqlite3.connect(self.root/'other.db')) as db:
            db.execute('CREATE TABLE unrelated(x)')
        entries.update(link='link.db', directory='.', missing='absent', corrupt='bad.db', unrelated='other.db')
        self.config.write_text(json.dumps(entries))
        before = {p: digest(p) for p in self.root.glob('*.db')}
        with client('mcp', runtime=runtime, cwd=runtime.parent) as send:
            self.assertIn('list_kbs', [t['name'] for t in send('tools/list')['tools']])
            info = {row['kb']: row for row in self.call(send, 'list_kbs')}
            self.assertEqual(set(info), set(entries) | set(canonical))
            for alias in ('missing', 'corrupt', 'unrelated', 'link', 'directory'):
                self.assertTrue(info[alias]['error'])
            for name, args in [('facts', {'kb':'local-statements'}), ('statements', {'kb':'engineering'}),
                               ('statements', {'kb':'link'}), ('facts', {'kb':str(self.root/'local-ontology.db')}),
                               ('facts', {'kb':'local-ontology','sql':'DELETE FROM kb_fact'}),
                               ('facts', {'kb':'local-ontology','path':'other.db'}),
                               ('facts', {'kb':'local-ontology','limit':-1}),
                               ('passage_source', {'kb':'local-ontology','id':'unknown'})]:
                self.assertTrue(send('tools/call', dict(name=name, arguments=args))['isError'])
            for alias in ('local-statements', 'local-ontology'):
                hits = self.call(send, 'statements', kb=alias, term='sample')
                source = self.call(send, 'statement_source', kb=alias, id='shared')
                self.assertEqual(hits, [source])
                self.assertEqual(source['title'], alias)
            fact, = self.call(send, 'facts', kb='local-ontology', term='f')
            source = self.call(send, 'passage_source', kb='local-ontology', id=fact['passage_id'])
            self.assertEqual(source['locator'], 'line 2')
        override = self.root/'explicit.json'
        override.write_text(json.dumps({'chosen': 'local-statements.db'}))
        with client('mcp', '--config', override, runtime=runtime, cwd=runtime.parent) as send:
            names = {row['kb'] for row in self.call(send, 'list_kbs')}
            self.assertEqual(names, set(canonical) | {'chosen'})
        with ExitStack() as stack:
            _, connections = open_catalog(self.config, stack)
            db = connections['local-ontology']
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0], 1)
            db.execute('PRAGMA query_only=OFF')
            with self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
                db.execute('DELETE FROM kb_fact')
        self.assertEqual(before, {p: digest(p) for p in self.root.glob('*.db')})
        self.assertFalse((self.root/'absent').exists())

    def test_invalid_config(self):
        for data, error in [('{"kb":"first","kb":"second"}', 'duplicate'), ('{"../x":"x"}', 'alias'), ('{"engineering":"other.db"}', 'canonical')]:
            self.config.write_text(data)
            with client('mcp', '--config', self.config) as send:
                self.assertIn('list_kbs', [item['name'] for item in send('tools/list')['tools']])
                reply = send('tools/call', dict(name='list_kbs', arguments={}))
                self.assertTrue(reply['isError'])
                self.assertIn(error, reply['content'][0]['text'])

    def test_alias_annotation_extension_requires_type_and_visibility(self):
        self.config.write_text(json.dumps({'one': {'path':'one.sqlite3', 'annotation_extensions': {
            'project_code': {'type':'string', 'visible':True},
            'review_count': {'type':'number', 'visible':False},
        }}}))
        self.assertEqual(read_config(self.config), {'one':'one.sqlite3'})
        self.assertEqual(read_annotation_extensions(self.config), {'one':{
            'project_code': {'type':'string', 'visible':True},
            'review_count': {'type':'number', 'visible':False},
        }})
        self.config.write_text(json.dumps({'one': {'path':'one.sqlite3', 'annotation_extensions': {
            'project_code': {'type':'string'},
        }}}))
        with self.assertRaisesRegex(ValueError, 'explicit visibility'):
            read_config(self.config)
    def test_legacy_entry(self):
        path = KB/'engineering'/'engineering.sqlite3'
        if not path.is_file():
            self.skipTest('requires the legacy source checkout snapshot')
        before = digest(path)
        with client('--db', path, 'mcp') as send:
            names = {t['name'] for t in send('tools/list')['tools']}
            self.assertEqual(names, {'source','discover','get','select','evaluate'})
            reply = send('tools/call', dict(name='source', arguments=dict(id='R-FHWA-METHOD')))
            self.assertTrue(reply['structuredContent']['result']['citation']['locator'])
        self.assertEqual(before, digest(path))


TOOL_REQUIRED = {
    'list_kbs': [], 'search_kbs': [], 'search_autocomplete': ['term'], 'discover': ['kb'],
    'select': ['kb', 'kind', 'goal', 'scope'], 'get': ['kb', 'id'], 'evaluate': ['kb', 'id'], 'source': ['kb', 'id'],
    'statements': ['kb'], 'passages': ['kb'], 'facts': ['kb'], 'meanings': ['kb', 'term'], 'private_records': ['kb'],
    'fact_record': ['kb', 'id'], 'private_record_exact': ['kb', 'id', 'revision'],
    'media_record': ['kb', 'id'], 'discovery_record': ['kb', 'source_id'], 'statement_source': ['kb', 'id'],
    'passage_source': ['kb', 'id'], 'impact': ['kb', 'kind', 'id'],
    'answer_goal': ['kb', 'triple'], 'consult_case': ['kb', 'observations'],
    'find_rules': ['kb', 'task'],
}


def statement_source(path, statements):
    with closing(sqlite3.connect(path)) as db:
        db.executescript((KB/'schema.sql').read_text())
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Fixture document')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                   "VALUES('edition','doc','1','fixture','urn:fixture')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('section','edition','1')")
        db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,"
                       "status,acquisition) VALUES(?,'section','definition',?,'fixture','','active','fixture')",
                       statements)
        db.commit()
    reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    reader.row_factory = sqlite3.Row
    reader.execute('PRAGMA query_only=ON')
    return reader


class ToolTexts(unittest.TestCase):
    def test_tool_list_keeps_names_and_required_lists_and_describes_each_argument(self):
        from resource_mcp import tools_list
        tools = tools_list(CATALOG_TOOLS)
        self.assertEqual({tool['name']: tool['inputSchema']['required'] for tool in tools}, TOOL_REQUIRED)
        for tool in tools:
            with self.subTest(tool=tool['name']):
                self.assertTrue(tool['description'])
                for key, prop in tool['inputSchema']['properties'].items():
                    self.assertIn('Example:', prop.get('description', ''), key)

    def test_unknown_argument_error_names_the_accepted_arguments(self):
        import io
        from resource_mcp import serve, validate_arguments
        with self.assertRaises(ValueError) as caught:
            validate_arguments('meanings', {'kb': 'engineering', 'form': 'ontology'}, CATALOG_TOOLS)
        text = str(caught.exception)
        self.assertIn('unknown argument: form', text)
        self.assertIn('missing argument: term', text)
        self.assertIn('accepted arguments: kb, term, language, as_of, limit, offset', text)
        self.assertIn('required arguments: kb, term', text)
        requests = [dict(jsonrpc='2.0', id=1, method='initialize', params=dict(protocolVersion='2025-06-18')),
                    dict(jsonrpc='2.0', method='notifications/initialized'),
                    dict(jsonrpc='2.0', id=2, method='tools/call',
                         params=dict(name='meanings', arguments={'kb': 'engineering', 'form': 'ontology'}))]
        output = io.StringIO()
        serve(None, lambda *_: self.fail('query must not run'),
              io.StringIO(''.join(json.dumps(r) + '\n' for r in requests)), output, CATALOG_TOOLS)
        reply = json.loads(output.getvalue().splitlines()[-1])['result']
        self.assertTrue(reply['isError'])
        self.assertIn('accepted arguments: kb, term', reply['content'][0]['text'])
        from resources import checked_args
        with self.assertRaisesRegex(ValueError, 'unknown query input: form; accepted arguments: id, rev, snapshot'):
            checked_args({'form': 'x'}, 'id rev snapshot')

    def test_unknown_alias_error_names_the_available_aliases(self):
        catalog = {'engineering': {'kb': 'engineering', 'tools': ['statements']},
                   'broken': {'kb': 'broken', 'error': 'missing file or not a regular file', 'tools': []}}
        dispatch = catalog_dispatch(catalog, lambda *_: self.fail('query must not run'))
        with self.assertRaises(ValueError) as caught:
            dispatch({}, 'statements', {'kb': 'engineering-resources'})
        self.assertEqual(str(caught.exception),
                         'unknown KB alias: engineering-resources; available aliases: engineering')

    def test_search_reply_names_the_action_for_a_missing_search_index_file(self):
        import os
        from unittest.mock import patch
        from catalog_search import search_kbs
        from search_index import build_index, _cache_path
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, XDG_CACHE_HOME=str(Path(folder)/'cache')):
            root = Path(folder)
            with ExitStack() as stack:
                missing = stack.enter_context(closing(statement_source(root/'missing.sqlite3', [('M-1', 'bearing seal')])))
                indexed = stack.enter_context(closing(statement_source(root/'indexed.sqlite3', [('I-1', 'bearing cage')])))
                build_index(root/'indexed.sqlite3')
                self.assertFalse(_cache_path(root/'missing.sqlite3').exists())
                files = sorted(path.relative_to(root) for path in root.rglob('*'))
                tools = ['statements', 'statement_source']
                catalog = {'missing': {'kb': 'missing', 'tools': tools}, 'indexed': {'kb': 'indexed', 'tools': tools}}
                databases = {'missing': missing, 'indexed': indexed}
                dispatch = catalog_dispatch(catalog, lambda *_: {'result': []})
                result = search_kbs(databases, catalog, {'term': 'bearing', 'page_size': 10}, dispatch, records)
                states = {state['kb']: state for state in result['sources']}
                self.assertEqual(states['missing']['index_cause'], 'missing')
                self.assertIn('kb/search_index.py build --db "$KB_PATH"', states['missing']['action'])
                self.assertIn('alias missing', states['missing']['action'])
                self.assertEqual(states['indexed']['index'], 'ready')
                self.assertNotIn('action', states['indexed'])
                self.assertEqual(list(result)[:4], ['requested', 'selected', 'sources', 'matches'])
                self.assertIn(('indexed', 'I-1'), {(row['kb'], row['id']) for row in result['matches']})
                self.assertEqual(files, sorted(path.relative_to(root) for path in root.rglob('*')))
                Path(str(_cache_path(root/'indexed.sqlite3')) + '-wal').touch()
                filtered = search_kbs(databases, catalog, {'term': '', 'page_size': 10,
                                                           'annotation_filters': {'unresolved': True}}, dispatch, records)
                states = {state['kb']: state for state in filtered['sources']}
                self.assertEqual(states['missing']['index'], 'missing')
                self.assertEqual(states['indexed']['index'], 'unavailable')
                for alias in ('missing', 'indexed'):
                    self.assertEqual(states[alias]['outcome'], 'incomplete')
                    self.assertIn('kb/search_index.py build --db "$KB_PATH"', states[alias]['action'])
                    self.assertIn('alias ' + alias, states[alias]['action'])
