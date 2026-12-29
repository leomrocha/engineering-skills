"""Tests of kb/build.py on a temporary folder with one HTML, one Markdown and one Turtle file, with one PDF, and with
one SQLite database file."""
import contextlib
import io
from contextlib import closing
from datetime import date
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402
import error_document  # noqa: E402
import extract  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_extract import make_pdf  # noqa: E402

os.environ[extract.PDF_ROUTE_VARIABLE] = 'windows'  # the build commands of these tests leave each PDF to the agents

FIXTURES = ROOT / 'tests' / 'fixtures'
TURTLE = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
          '@prefix ex: <http://c.example/> .\n<http://c.example/onto> a owl:Ontology .\n'
          'ex:Pump a owl:Class ; rdfs:label "pump" ; rdfs:comment "A machine that moves a fluid." .\nex:Valve a owl:Class ; rdfs:subClassOf ex:Pump .\n')
RDF_XML = ('<?xml version="1.0"?>\n<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
           'xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#" xmlns:owl="http://www.w3.org/2002/07/owl#">\n'
           '<owl:Class rdf:about="http://e.example/Tank"><rdfs:label>tank</rdfs:label>'
           '<rdfs:comment>A vessel that holds a fluid.</rdfs:comment></owl:Class>\n'
           '<owl:Class rdf:about="http://e.example/Pipe"><rdfs:label>pipe</rdfs:label></owl:Class>\n</rdf:RDF>\n')


def make_sources(base):
    src = Path(base) / 'src'
    src.mkdir()
    (src / 'a.html').write_bytes((FIXTURES / 'extract_fixture.html').read_bytes())
    (src / 'b.md').write_text('# Head\n\nBody text.\n\n## Part\n\nMore text.\n', encoding='utf-8')
    (src / 'c.ttl').write_text(TURTLE, encoding='utf-8')
    listing = Path(base) / 'sources.jsonl'
    acquire.write_source_list(listing, [dict(id='a', path='src/a.html', language='en'),
                                        dict(id='b', path='src/b.md', language='en'),
                                        dict(id='c', path='src/c.ttl', language='en')])
    return listing


def kb_keys():
    """The keys of kb/ontology-engineering/kb.json without the key extractions: that key names a folder relative to
    the KB folder, and a build in a temporary folder writes no copy outside it."""
    keys = json.loads((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
    keys.pop('extractions', None)
    return json.dumps(keys)


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        self.listing = make_sources(self.tmp)
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text(kb_keys())
        # The checks of the agent steps read the as-of date from the key as_of of the checks.json of the KB folder.
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}))
        self.out = self.tmp / 'out'

    def build(self):
        return build.build(self.db, self.listing, self.out, 3)

    def write_marker(self, step, open_work=None):
        """Write the marker file of step. open_work None: one entry with a reason for each row of the check lists of
        the step (build.check_lists)."""
        if open_work is None:
            open_work = [{'check': qualified.split('.', 1)[1], 'item': build.item_key(qualified.split('.', 1)[1], row),
                          'reason': 'no source passage states the missing part'}
                         for qualified, rows in build.check_lists(self.db, step)['lists'].items() for row in rows]
        (self.out / 'agent-done').mkdir(exist_ok=True)
        (self.out / 'agent-done' / f'{step}.json').write_text(json.dumps({'step': step, 'open_work': open_work}))

    def test_stops_at_the_first_agent_step(self):
        state = self.build()
        self.assertEqual(state['finished'], ['init', 'extract', 'plan', 'seed', 'pdf', 'pdf-stitch', 'pdf-recovery',
                                             'pdf-assemble', 'spans', 'load', 'verify-extraction', 'language-check',
                                             'maps',
                                             'import', 'clear-derived'])
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['next']['inputs']['max_ocr_agents'], 3)
        self.assertEqual(json.loads((self.out / 'build-state.json').read_text())['next']['step'], 'terms')
        self.assertEqual(state['records']['plan'], {'sequences': {}})
        self.assertEqual(state['short_pdf_pages'], 4)
        self.assertEqual(state['records']['maps'], {})
        self.assertEqual(state['records']['import'], {'files': ['c'], 'kept': []})
        self.assertEqual(state['imported'], {'c': acquire.sha256_file(self.tmp / 'src' / 'c.ttl') + ' language en'})
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertGreater(db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0], 0)
            self.assertGreater(db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 0)

    def extraction_records(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return {row[0]: row[1:] for row in db.execute(
                'SELECT edition_id,tool,arguments,text_sha256,span_count,verified_on FROM src_extraction_record')}

    def test_verify_extraction_step_checks_each_edition(self):
        state = self.build()
        today = date.today().isoformat()
        index = json.loads((self.out / 'spans' / 'maps' / '_index.json').read_text())
        records = self.extraction_records()
        self.assertEqual(sorted(records), ['ed:a', 'ed:b', 'ed:c'])
        for source in ('a', 'b'):
            digest = acquire.sha256_file(self.out / 'docling' / f'{source}.json')
            self.assertEqual(records[f'ed:{source}'], ('kb/passages.py', 'cut --format docling', digest,
                                                       index[source]['span_count'], today))
        [copy] = (self.out / 'terms-input').glob('c.*.rdf')
        spans = len(passages.spans(copy, 'rdf')[1])
        self.assertGreater(spans, 0)
        self.assertEqual(records['ed:c'], ('kb/passages.py', 'cut --format rdf', acquire.sha256_file(copy), spans,
                                           today))
        record = state['records']['verify-extraction']
        self.assertEqual(sorted(record['editions']), ['ed:a', 'ed:b', 'ed:c'])
        self.assertEqual(record['without_text'], [])
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(ontology.coverage(db)['document_without_extraction']['items'], [])
            shares = {s['edition_id']: s for s in ontology.document_shares(db)}
        self.assertEqual((shares['ed:a']['verified_on'], shares['ed:a']['span_share']), (today, 1.0))

    def test_verify_extraction_checks_each_edition_and_logs_a_changed_file(self):
        self.build()
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            db.execute('UPDATE src_extraction_record SET verified_on=NULL,span_count=NULL')
        docling = self.out / 'docling' / 'a.json'
        docling.write_bytes(docling.read_bytes() + b' ')
        result = build.verify_extractions(self.db, self.out, self.listing, '2026-01-02')
        self.assertRegex(result['editions']['ed:a']['error'], 'differs from manifest.json')
        [line] = [line for line in error_document.read(self.out) if line['step'] == 'verify-extraction']
        self.assertEqual((line['source'], line['record']), ('a', None))
        self.assertRegex(line['reason'], '^ed:a: .*differs from manifest.json')
        records = self.extraction_records()
        self.assertEqual(records['ed:a'][3:], (None, None))
        self.assertEqual(records['ed:b'][4], '2026-01-02')
        # A new run of the step removes its earlier line and checks the edition again.
        docling.write_bytes(docling.read_bytes()[:-1])
        result = build.verify_extractions(self.db, self.out, self.listing, '2026-01-03')
        self.assertNotIn('error', result['editions']['ed:a'])
        self.assertEqual([line for line in error_document.read(self.out) if line['step'] == 'verify-extraction'], [])

    def test_verify_extraction_fails_on_a_stored_record_with_another_digest(self):
        state = build.build(self.db, self.listing, self.out, 3)
        self.assertIn('verify-extraction', state['finished'])
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            db.execute("UPDATE src_extraction_record SET text_sha256=? WHERE edition_id='ed:b'", ('0' * 64,))
        result = build.verify_extractions(self.db, self.out, self.listing)
        self.assertRegex(result['editions']['ed:b']['error'],
                         'no extraction record of edition ed:b holds the text_sha256')
        self.assertEqual(self.extraction_records()['ed:a'][4], date.today().isoformat())

    def test_terms_stop_lists_each_document_with_its_text_and_map(self):
        state = self.build()
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        self.assertEqual(sorted(documents), ['a', 'b', 'c'])
        for source in ('a', 'b'):
            self.assertEqual((documents[source]['format'], documents[source]['text'], documents[source]['map']),
                             ('docling', str(self.out / 'docling' / f'{source}.json'),
                              str(self.out / 'spans' / 'maps' / f'{source}.json')))
            self.assertTrue(Path(documents[source]['map']).is_file())
        # Step terms skips a structured source: step import reads it.
        turtle = documents['c']
        self.assertEqual((turtle['class'], turtle['format'], turtle['text'], turtle['map'], turtle['document_id'],
                          turtle['reason']), ('structured', None, None, None, 'doc:c', build.IMPORT_REASON))
        for source in ('a', 'b', 'c'):
            self.assertEqual((documents[source]['term_run'], documents[source]['recognition']), (False, False))

    def test_terms_documents_give_a_reason_for_a_file_without_text(self):
        self.build()
        manifest = json.loads((self.out / 'manifest.json').read_text())
        manifest['files'].append(dict(id='d', file='d.java', **{'class': 'unsupported'}, docling=None))
        (self.out / 'manifest.json').write_text(json.dumps(manifest))
        documents = {d['id']: d for d in build.term_documents(self.out, self.listing, self.db)}
        self.assertEqual((documents['d']['text'], documents['d']['format'], documents['d']['map']), (None, None, None))
        self.assertEqual(documents['d']['reason'], 'class unsupported: kb/passages.py has no cut of this file')
        self.assertEqual((documents['d']['term_run'], documents['d']['recognition']), (True, True))

    def add_source(self, name, text, kind='structured'):
        """Write src/NAME, add it to the source list and to manifest.json. Return its id."""
        source_id = Path(name).stem
        (self.tmp / 'src' / name).write_text(text, encoding='utf-8')
        entries = acquire.read_source_list(self.listing) + [dict(id=source_id, path=f'src/{name}', language='en')]
        acquire.write_source_list(self.listing, entries)
        manifest = json.loads((self.out / 'manifest.json').read_text())
        manifest['files'].append(dict(id=source_id, file=name, **{'class': kind}, docling=None))
        (self.out / 'manifest.json').write_text(json.dumps(manifest))
        return source_id

    def test_verify_extraction_checks_an_rdf_xml_structured_edition(self):
        (self.tmp / 'src' / 'e.rdf').write_text(RDF_XML, encoding='utf-8')
        entries = acquire.read_source_list(self.listing) + [dict(id='e', path='src/e.rdf', language='en')]
        acquire.write_source_list(self.listing, entries)
        state = self.build()
        source = self.tmp / 'src' / 'e.rdf'
        self.assertEqual(list((self.out / 'terms-input').glob('e.*')), [])
        self.assertEqual(len(passages.spans(source, 'rdf')[1]), 2)
        self.assertEqual(self.extraction_records()['ed:e'], ('kb/passages.py', 'cut --format rdf',
                                                             acquire.sha256_file(source), 2, date.today().isoformat()))
        self.assertIn('ed:e', state['records']['verify-extraction']['editions'])
        document = {d['id']: d for d in state['next']['inputs']['documents']}['e']
        self.assertEqual((document['class'], document['text'], document['reason']),
                         ('structured', None, build.IMPORT_REASON))

    def test_verify_extraction_keeps_the_rdf_xml_copy_of_a_turtle_edition(self):
        self.build()
        [copy] = (self.out / 'terms-input').glob('c.*.rdf')
        digest = acquire.sha256_file(copy)
        build.verify_extractions(self.db, self.out, self.listing, '2026-01-04')
        self.assertEqual(acquire.sha256_file(copy), digest)
        self.assertEqual(self.extraction_records()['ed:c'][4], '2026-01-04')

    def test_the_copy_of_a_turtle_edition_names_the_imported_entity_of_a_relative_iri(self):
        (self.tmp / 'src' / 'c.ttl').write_text(TURTLE + '<#valve> a owl:Class ; rdfs:label "Valve" .\n', encoding='utf-8')
        self.build()
        [copy] = (self.out / 'terms-input').glob('c.*.rdf')
        with closing(ontology.open_db(self.db, 'read')) as db:
            [(iri,)] = db.execute("SELECT iri FROM kb_entity WHERE iri LIKE '%#valve'")
        self.assertIn(f'"{iri}"', copy.read_text(encoding='utf-8'))

    def test_a_changed_rdf_source_passes_the_check_and_gets_a_new_import(self):
        (self.tmp / 'src' / 'e.rdf').write_text(RDF_XML, encoding='utf-8')
        acquire.write_source_list(self.listing, acquire.read_source_list(self.listing) + [
            dict(id='e', path='src/e.rdf', language='en')])
        self.build()
        before = self.extraction_records()
        (self.tmp / 'src' / 'c.ttl').write_text(TURTLE + 'ex:Added a owl:Class ; rdfs:label "Added part" .\n', encoding='utf-8')
        xml = RDF_XML.replace('</rdf:RDF>', '<rdf:Description rdf:about="http://e.example/New"><rdf:type rdf:resource='
                              '"http://www.w3.org/2002/07/owl#Class"/></rdf:Description></rdf:RDF>')
        self.assertNotEqual(xml, RDF_XML)
        (self.tmp / 'src' / 'e.rdf').write_text(xml, encoding='utf-8')
        state = build.build(self.db, self.listing, self.out, 3, rerun='extract')
        editions = state['records']['verify-extraction']['editions']
        for edition in ('ed:c', 'ed:e'):
            self.assertEqual(editions[edition].get('earlier_text_sha256'), before[edition][2], editions[edition])
            self.assertTrue(editions[edition]['verified'])
            self.assertNotEqual(self.extraction_records()[edition][2], before[edition][2])
        self.assertNotIn('earlier_text_sha256', editions['ed:a'])
        self.assertEqual(sorted(state['records']['import']['files']), ['c', 'e'])
        self.assertEqual([line for line in error_document.read(self.out) if line['step'] == 'verify-extraction'], [])
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_lexical_form WHERE written_form='Added part'").fetchone(), (1,))

    def test_verify_extraction_logs_an_unreadable_structured_file(self):
        self.build()
        self.add_source('f.ttl', 'this is not RDF <<<')
        result = build.verify_extractions(self.db, self.out, self.listing)
        self.assertRegex(result['editions']['ed:f']['error'], 'kb/rdfimport.py read_store cannot read the source file')
        self.assertIn('f', error_document.failed_files(self.out, build.FILE_ERROR_STEPS))

    def test_terms_documents_give_the_import_reason_to_an_unreadable_structured_file(self):
        self.build()
        self.add_source('f.ttl', 'this is not RDF <<<')
        documents = {d['id']: d for d in build.term_documents(self.out, self.listing, self.db)}
        self.assertEqual((documents['f']['text'], documents['f']['format'], documents['f']['map'],
                          documents['f']['reason']), (None, None, None, build.IMPORT_REASON))

    def test_terms_documents_write_no_passage_of_a_structured_source(self):
        (self.tmp / 'src' / 'c.ttl').write_text(TURTLE + 'ex:Note <http://c.example/note> "A note text." .\n',
                                                encoding='utf-8')
        self.build()
        with closing(ontology.open_db(self.db, 'read')) as db:
            before = db.execute("SELECT count(*) FROM src_source_passage WHERE section_id='sec:c'").fetchone()[0]
        build.term_documents(self.out, self.listing, self.db)
        with closing(ontology.open_db(self.db, 'read')) as db:
            after = db.execute("SELECT count(*) FROM src_source_passage WHERE section_id='sec:c'").fetchone()[0]
        self.assertEqual(after, before)
        self.assertFalse((self.out / 'terms-input' / 'c.map.json').exists())

    def test_main_continues_when_verify_extraction_finds_an_error(self):
        run_step = build.run_step

        def change_after_load(step, *args, **options):
            result = run_step(step, *args, **options)
            if step == 'load':
                docling = self.out / 'docling' / 'a.json'
                docling.write_bytes(docling.read_bytes() + b' ')
            return result
        # A library that the step imports needs a text stream at sys.stdout.
        with mock.patch.object(build, 'run_step', side_effect=change_after_load), \
                contextlib.redirect_stdout(io.StringIO()):
            build.main(['--db', str(self.db), '--source-list', str(self.listing), '--out', str(self.out),
                        '--max-ocr-agents', '3'])
        state = json.loads((self.out / 'build-state.json').read_text())
        self.assertIn('verify-extraction', state['finished'])
        self.assertIn('error', state['records']['verify-extraction']['editions']['ed:a'])
        self.assertEqual(state['next']['step'], 'terms')
        # Step terms gives the edition no text.
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        self.assertEqual((documents['a']['text'], documents['a']['map']), (None, None))
        self.assertTrue(documents['a']['reason'].startswith('error document: step verify-extraction: ed:a: '))
        self.assertEqual(documents['b']['format'], 'docling')

    def test_a_source_that_step_load_refuses_gets_no_later_work_and_the_state_names_it(self):
        self.build()
        path = self.tmp / 'src' / 'b.md'
        path.write_text(path.read_text().replace('Body text.', 'Other text.'), encoding='utf-8')
        state = build.build(self.db, self.listing, self.out, 3, rerun='extract')
        [refused] = state['records']['load']['refused']
        self.assertEqual(refused['source'], 'b')
        self.assertIn('to another text', refused['reason'])
        self.assertEqual(state['records']['verify-extraction']['failed_files'],
                         {'ed:b': f"step load: {refused['reason']}"})
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        self.assertIsNone(documents['b']['text'])
        self.assertEqual(documents['a']['format'], 'docling')
        self.assertEqual([e['step'] for e in error_document.read(self.out) if e['source'] == 'b'], ['load'])

    def test_second_run_repeats_no_finished_step(self):
        self.build()
        with mock.patch.object(build, 'run_step', side_effect=AssertionError('a finished step ran')):
            state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.write_marker('terms')
        with mock.patch.object(build, 'run_step', side_effect=AssertionError('a finished step ran')):
            state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        for step in ('meanings', 'facts', 'link', 'checks'):
            self.write_marker(step)
            state = self.build()
        self.assertEqual(state['status'], 'complete')
        self.assertNotIn('next', state)

    def test_each_agent_stop_holds_the_prompt_file_of_its_step(self):
        self.build()
        for step in ('terms', 'meanings', 'facts', 'link', 'checks'):
            state = self.build()
            self.assertEqual(state['next']['step'], step)
            self.assertEqual(state['next']['inputs']['prompt'], f'skills/knowledge-curation/agents/{step}.md')
            self.write_marker(step)
        self.assertEqual(self.build()['status'], 'complete')

    def counts(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
                    for t in ('kb_entity', 'kb_meaning', 'kb_fact', 'src_source_passage')}

    def open_work(self, state, step):
        """The count of the open_work entries of step in state, by check."""
        counts = {}
        for entry in state.get('open_work', []):
            if entry['step'] == step:
                counts[entry['check']] = counts.get(entry['check'], 0) + 1
        return counts

    def test_build_records_the_remaining_items_as_open_work_and_runs_the_next_step(self):
        self.build()
        before = self.counts()
        self.write_marker('terms', [])
        state = self.build()
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        self.assertTrue((self.out / 'agent-done' / 'terms.json').is_file())
        self.assertEqual(list((self.out / 'agent-done').glob('*rejected*')), [])
        [check] = state['step_checks']['terms']
        self.assertFalse(check['accepted'])
        self.assertEqual(check['remaining_counts'], {'coverage.document_without_recognition': 2,
                                                     'coverage.document_without_term_run': 2})
        result = json.loads(Path(check['file']).read_text())
        self.assertFalse(result['accepted'])
        self.assertEqual(sorted(result['remaining_items']['coverage.document_without_term_run']),
                         [['doc:a'], ['doc:b']])
        self.assertEqual(self.open_work(state, 'terms'), {'coverage.document_without_recognition': 2,
                                                          'coverage.document_without_term_run': 2})
        entries = [e for e in state['open_work'] if e['check'] == 'coverage.document_without_term_run']
        self.assertEqual(sorted(e['item'] for e in entries), [['doc:a'], ['doc:b']])
        self.assertEqual({e['file'] for e in entries}, {check['file']})
        self.assertEqual(state['records']['terms']['open_work'], 4)
        self.assertEqual(json.loads((self.out / 'build-state.json').read_text())['open_work'], state['open_work'])
        self.assertEqual(self.counts(), before)
        # A second run starts no step again: the agent of terms ran once.
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(len(state['step_checks']['terms']), 1)

    def test_each_open_work_entry_of_the_build_state_holds_reason_and_passages(self):
        self.build()
        self.write_marker('terms', [])
        state = self.build()
        entries = [e for e in state['open_work'] if e['step'] == 'terms']
        self.assertEqual(len(entries), 4)
        for entry in entries:
            self.assertEqual((entry['reason'], entry['passages']), (build.OPEN_WORK_REASON, []))
            self.assertTrue(build.entry_complete(entry))
        stored = json.loads((self.out / 'build-state.json').read_text())['open_work']
        self.assertTrue(all('reason' in e and 'passages' in e for e in stored))

    def test_entry_without_reason_or_passages_covers_no_item(self):
        self.build()
        self.write_marker('terms', [{'check': name, 'item': document}
                                    for name in ('document_without_recognition', 'document_without_term_run')
                                    for document in ('doc:a', 'doc:b', 'doc:c')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(self.open_work(state, 'terms'),
                         {'coverage.document_without_recognition': 2, 'coverage.document_without_term_run': 2})

    def test_entry_for_one_document_leaves_the_other_documents(self):
        self.build()
        self.write_marker('terms', [{'check': 'coverage', 'item': 'doc:a', 'reason': 'no text'}])
        state = self.build()
        self.assertEqual(self.open_work(state, 'terms'),
                         {'coverage.document_without_recognition': 1, 'coverage.document_without_term_run': 1})

    def test_entries_with_passages_read_accept_the_step(self):
        self.build()
        self.write_marker('terms', [{'check': name, 'item': document, 'passages': ['psg-1']}
                                    for name in ('document_without_recognition', 'document_without_term_run')
                                    for document in ('doc:a', 'doc:b', 'doc:c')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertNotIn('remaining', state['next']['inputs'])
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        [check] = state['step_checks']['terms']
        self.assertEqual((check['accepted'], check['attempt']), (True, 1))
        self.assertEqual(state['records']['terms']['checks'], check['file'])
        self.assertEqual(state['records']['terms']['counts']['coverage.document_without_term_run'], 2)
        self.assertEqual(self.open_work(state, 'terms'), {})

    def test_marker_that_is_no_json_gives_open_work_for_each_item(self):
        self.build()
        (self.out / 'agent-done').mkdir()
        (self.out / 'agent-done' / 'terms.json').write_text('not json')
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual((self.out / 'agent-done' / 'terms.json').read_text(), 'not json')
        self.assertEqual(self.open_work(state, 'terms'),
                         {'coverage.document_without_recognition': 2, 'coverage.document_without_term_run': 2})

    def test_rerun_moves_the_records_of_the_step_aside_and_waits_at_the_step(self):
        self.build()
        self.write_marker('terms', [])
        self.assertIn('terms', self.build()['finished'])
        state = build.build(self.db, self.listing, self.out, 3, rerun='terms')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertNotIn('terms', state['finished'])
        self.assertEqual(state['finished'][-1], 'clear-derived')
        [entry] = state['reruns']
        self.assertEqual(entry['steps'][:2], ['clear-derived', 'terms'])
        self.assertEqual(len(entry['step_checks']['terms']), 1)
        self.assertEqual(state['step_checks']['terms'], [])
        self.assertFalse((self.out / 'agent-done' / 'terms.json').exists())
        self.assertTrue((self.out / 'agent-done' / 'terms.before-rerun-1.json').is_file())
        self.assertTrue((self.out / 'agent-checks' / 'terms.1.before-rerun-1.json').is_file())
        self.assertEqual(self.open_work(state, 'terms'), {})

    def test_rerun_of_an_unknown_step_or_onto_an_existing_path_moves_nothing(self):
        self.build()
        self.write_marker('terms', [])
        self.build()
        with self.assertRaisesRegex(ValueError, 'no such step'):
            build.build(self.db, self.listing, self.out, 3, rerun='nothing')
        (self.out / 'agent-done' / 'terms.before-rerun-1.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'target paths exist'):
            build.build(self.db, self.listing, self.out, 3, rerun='terms')
        self.assertTrue((self.out / 'agent-done' / 'terms.json').is_file())
        self.assertIn('terms', json.loads((self.out / 'build-state.json').read_text())['finished'])

    def test_state_of_an_earlier_version_with_a_rejected_check_finishes_the_step(self):
        self.build()
        self.write_marker('terms', [])
        check = build.check_agent_step(self.out, 'terms', self.db, 1)
        (self.out / 'agent-done' / 'terms.json').replace(self.out / 'agent-done' / 'terms.rejected-1.json')
        saved = json.loads((self.out / 'build-state.json').read_text())
        saved.setdefault('step_checks', {})['terms'] = [check]
        (self.out / 'build-state.json').write_text(json.dumps(saved))
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(len(state['step_checks']['terms']), 1)
        self.assertEqual(sum(self.open_work(state, 'terms').values()), 4)

    def test_item_of_a_list_with_a_key_of_two_cells(self):
        checked = {'lists': {'closure.untriaged_candidate': [['doc:a', 'pump', 'pattern', 4, None],
                                                             ['doc:a', 'valve', 'pattern', 2, None]]}}
        marker = {'open_work': [{'check': 'untriaged_candidate', 'item': ['doc:a', 'pump'], 'reason': 'r'},
                                {'check': 'untriaged_candidate', 'item': 'doc:a', 'reason': 'r'}]}
        self.assertEqual(build.remaining_items(checked, marker),
                         {'closure.untriaged_candidate': [['doc:a', 'valve', 'pattern', 2, None]]})

    def test_entries_that_copy_the_list_name_and_item_keys_of_the_result_file_accept_the_step(self):
        self.build()
        self.write_marker('terms', [])
        result = json.loads(Path(build.check_agent_step(self.out, 'terms', self.db, 1)['file']).read_text())
        self.write_marker('terms', [{'check': qualified, 'item': key, 'reason': 'no source passage names a term'}
                                    for qualified, keys in result['remaining_items'].items() for key in keys])
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertTrue(state['step_checks']['terms'][-1]['accepted'])

    def test_entry_with_the_full_row_covers_the_row(self):
        checked = {'lists': {'closure.untriaged_candidate': [['doc:a', 'pump', 'pattern', 4, None]]}}
        marker = {'open_work': [{'check': 'closure.untriaged_candidate',
                                 'item': ['doc:a', 'pump', 'pattern', 4, None], 'reason': 'r'}]}
        self.assertEqual(build.remaining_items(checked, marker), {})

    def test_entry_of_a_structure_item_covers_the_row_only_with_passages(self):
        checked = {'lists': {'structure.class_without_superclass': [['oc:Drink'], ['oc:Food'], ['oc:Meal']],
                             'structure.property_without_domain': [['oc:hasPart']]}}
        marker = {'open_work': [{'check': 'class_without_superclass', 'item': 'oc:Drink',
                                 'passages': ['psg:OC-S026:0013'], 'reason': 'no source states a superclass'},
                                {'check': 'class_without_superclass', 'item': 'oc:Food',
                                 'reason': 'no source states a superclass'},
                                {'check': 'class_without_superclass', 'item': 'oc:Meal', 'passages': [],
                                 'reason': 'no source states a superclass'},
                                {'check': 'structure', 'item': 'oc:hasPart', 'reason': 'no source states a domain'}]}
        self.assertEqual(build.remaining_items(checked, marker),
                         {'structure.class_without_superclass': [['oc:Food'], ['oc:Meal']],
                          'structure.property_without_domain': [['oc:hasPart']]})
        self.assertFalse(build.entry_complete({'reason': 'r'}, 'entity_without_relation'))
        self.assertTrue(build.entry_complete({'reason': 'r'}, 'shared_canonical_label'))

    def test_a_reason_without_a_passage_covers_no_ambiguous_occurrence(self):
        checked = {'lists': {'closure.ambiguous_occurrence': [['occ-1', 'psg:a:1', 'form-1', 2], ['occ-2', 'psg:a:1', 'form-1', 2]]}}
        marker = {'open_work': [{'check': 'ambiguous_occurrence', 'item': 'occ-1', 'reason': 'a sample of 12 shows no choice'},
                                {'check': 'ambiguous_occurrence', 'item': 'occ-2', 'reason': 'no meaning fits',
                                 'passages': ['psg:a:1']}]}
        self.assertEqual(build.remaining_items(checked, marker), {'closure.ambiguous_occurrence': [['occ-1', 'psg:a:1', 'form-1', 2]]})

    def test_entry_for_one_edition_leaves_the_other_edition(self):
        checked = {'lists': {'coverage.document_without_extraction': [['doc:a', 'ed:a1', 3], ['doc:a', 'ed:a2', 2]],
                             'structure.rule_filter_warning': [['rule:r', 1, 'w1'], ['rule:r', 1, 'w2']]}}
        marker = {'open_work': [{'check': 'coverage', 'item': ['doc:a', 'ed:a1'], 'reason': 'r'},
                                {'check': 'coverage', 'item': 'doc:a', 'reason': 'r'},
                                {'check': 'rule_filter_warning', 'item': ['rule:r', '1', 'w1'], 'reason': 'r'},
                                {'check': 'rule_filter_warning', 'item': 'rule:r', 'reason': 'r'}]}
        self.assertEqual(build.remaining_items(checked, marker),
                         {'coverage.document_without_extraction': [['doc:a', 'ed:a2', 2]],
                          'structure.rule_filter_warning': [['rule:r', 1, 'w2']]})

    def test_checks_without_the_key_as_of_run_without_a_date_and_name_the_dated_records(self):
        self.build()
        self.write_marker('terms', [])
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, dict(entities=[dict(entity_id='x:Old', kind='class', valid_until='2020-01-01')]))
        for content in ({'declaration': []}, None):
            with self.subTest(content=content):
                (self.tmp / 'checks.json').unlink(missing_ok=True)
                if content is not None:
                    (self.tmp / 'checks.json').write_text(json.dumps(content))
                checked = build.check_lists(self.db, 'checks')
                self.assertIsNone(checked['as_of'])
                self.assertIn('No date was given.', checked['note'])
                self.assertIn('x:Old', [row[1] for row in checked['dated']['items']])
                # The list of dated records is no open item of the step.
                self.assertFalse([name for name in checked['lists'] if name.endswith('.dated')])
        self.build()
        result = json.loads((self.out / 'agent-checks' / 'terms.1.json').read_text())
        self.assertEqual((result['as_of'], result['dated']['count']), (None, 1))
        self.assertIn('No date was given.', result['note'])

    def complete_build(self):
        """Run the build and write a marker that covers each check row for each agent step with a marker file."""
        self.build()
        for step in ('terms', 'meanings', 'facts', 'link', 'checks'):
            self.write_marker(step)
            state = self.build()
        return state

    def test_build_loads_the_owl2rl_rules_and_runs_the_reasoner_after_the_agent_steps(self):
        # The statement records of the 6 OWL 2 RL rule tables: 1 document, 1 edition, 6 sections, 6 statements.
        state = self.complete_build()
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(state['finished'][-4:], ['checks', 'load-owl2rl', 'reason', 'gate'])
        as_of = date.today().isoformat()
        rules = state['records']['load-owl2rl']
        self.assertEqual((rules['as_of'], rules['statements'], len(rules['added'])), (as_of, 14, rules['rules']))
        run = state['records']['reason']
        self.assertEqual(run['as_of'], as_of)
        self.assertGreater(run['derived'], 0)
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute('SELECT run_id,as_of,derived FROM kb_reasoning_run').fetchall(),
                             [(run['run_id'], as_of, run['derived'])])
            self.assertGreater(db.execute("SELECT count(*) FROM kb_fact WHERE origin='derived'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM kb_inference_rule WHERE kind='owl2rl'").fetchone()[0],
                             rules['rules'])

    def test_second_build_round_deletes_the_derived_facts_before_the_agent_steps(self):
        self.complete_build()
        # The copy holds the records of round 1 without the derived facts. It is in the folder of the database, so
        # check_lists reads the same checks.json.
        copy = self.tmp / 'asserted.sqlite3'
        with closing(sqlite3.connect(self.db)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
            with target:
                build.reasoning.clear_derived(target)
        expected = build.check_lists(copy, 'checks')['lists']
        self.out = self.tmp / 'out-2'
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertGreater(state['records']['clear-derived']['kb_fact'], 0)
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute("SELECT (SELECT count(*) FROM kb_fact WHERE origin='derived'),"
                                        "(SELECT count(*) FROM kb_fact_trace),"
                                        "(SELECT count(*) FROM kb_reasoning_run)").fetchone(), (0, 0, 0))
        self.assertEqual(build.check_lists(self.db, 'checks')['lists'], expected)

    def test_load_owl2rl_step_writes_the_statements_and_the_rules_once(self):
        self.build()
        build.run_step('load-owl2rl', self.db, self.listing, self.out, None)
        again = build.run_step('load-owl2rl', self.db, self.listing, self.out, None)
        self.assertEqual((again['statements'], again['added']), (0, []))

    def test_the_error_document_names_the_open_records_of_an_rdf_import_without_a_date(self):
        run = build.run_program

        def program(script, *arguments):
            output = run(script, *arguments)
            if script != 'rdfimport.py':
                return output
            return json.dumps(dict(json.loads(output), left_open=dict(meanings=['m:1'], facts=['f:1'], reason='No date.')))
        with mock.patch.object(build, 'run_program', side_effect=program):
            self.build()
        self.assertIn(('c', 'sec:c', 'No date. f:1, m:1'),
                      [(line['source'], line['record'], line['reason']) for line in error_document.read(self.out)])

    def test_reasoning_steps_without_the_key_as_of_store_no_date(self):
        self.build()
        for content in ({'declaration': []}, None):
            (self.tmp / 'checks.json').unlink(missing_ok=True)
            if content is not None:
                (self.tmp / 'checks.json').write_text(json.dumps(content))
            with self.subTest(content=content):
                rules, run = (build.run_step(step, self.db, self.listing, self.out, None) for step in ('load-owl2rl', 'reason'))
                self.assertEqual((rules['as_of'], run['as_of']), (None, None))
                self.assertIn('No date was given.', run['note'])
                with closing(ontology.open_db(self.db, 'read')) as db:
                    self.assertEqual(db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run').fetchall(), [('',)])
                    self.assertEqual(db.execute('SELECT count(*) FROM kb_inference_rule WHERE valid_from IS NOT NULL')
                                     .fetchone(), (0,))

    def add_decisions(self, kb_rules=False):
        """Four form decisions of doc:a: one rule decision (http) and three other decisions (head, pump, valve). The
        candidate of pump has noise null and method statistical. kb_rules False: rule noise-url (test noise url) of
        the generic rule file of the test replaces kb/triage_rules.json (triage.RULES_FILE). kb_rules True: rule
        kb-http (test prefix http) is in the file triage_rules.json in the folder of the database, and the generic
        rule file of the test holds only rule ident (test noise identifier_part), which matches no candidate. The
        rules of the folder of the database come before the generic rules."""
        rule = {'triage_rule_id': 'noise-url', 'test': {'noise': ['url']}, 'decision': 'not_a_term',
                'reason': 'URL part'}
        generic = self.tmp / 'rules.json'
        if kb_rules:
            rule = dict(rule, triage_rule_id='kb-http', test={'prefix': ['http']})
            (self.tmp / 'triage_rules.json').write_text(json.dumps({'rules': [rule]}))
            generic.write_text(json.dumps({'rules': [{'triage_rule_id': 'ident',
                                                      'test': {'noise': ['identifier_part']},
                                                      'decision': 'not_a_term', 'reason': 'identifier part'}]}))
        else:
            generic.write_text(json.dumps({'rules': [rule]}))
        patcher = mock.patch.object(build.triage, 'RULES_FILE', generic)
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, {
                'candidates': [{'document_id': 'doc:a', 'term': 'http', 'language': 'en', 'method': 'statistical',
                                'count': 5, 'noise': 'url'},
                               {'document_id': 'doc:a', 'term': 'pump', 'language': 'en', 'method': 'statistical',
                                'count': 4, 'noise': None}],
                'decisions': [{'written_form': 'http', 'language': 'en', 'document_id': 'doc:a',
                               'decision': 'not_a_term', 'reason': f"triage rule {rule['triage_rule_id']}: URL part"}]
                             + [{'written_form': form, 'language': 'en', 'document_id': 'doc:a',
                                 'decision': 'not_a_term', 'reason': 'the span of a states no definition'}
                                for form in ('head', 'pump', 'valve')]})

    def review_output(self, batch, reviewed=(), open_work=()):
        """Write the output file of a batch with a review row for each form of reviewed and the open_work entries,
        and load it as a reader does."""
        records = {'decision_reviews': [{'written_form': form, 'language': 'en', 'document_id': 'doc:a',
                                         'reviewer': 'run:reader-1', 'reviewed_on': date.today().isoformat()}
                                        for form in reviewed],
                   'open_work': list(open_work)}
        Path(batch['output']).write_text(json.dumps(records))
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, records)

    def test_review_step_without_decisions_finishes_without_a_stop(self):
        self.build()
        self.write_marker('terms')
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        [check] = state['step_checks']['decision-review']
        self.assertEqual((check['accepted'], check['counts']), (True, {'closure.decision_without_review': 0}))
        self.assertNotIn('batches', check)

    def test_review_step_gives_batches_once_and_records_each_remaining_decision_as_open_work(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        with mock.patch.object(build, 'REVIEW_BATCH_SIZE', 2):
            state = self.build()
        self.assertEqual(state['next']['step'], 'decision-review')
        self.assertNotIn('marker', state['next'])
        inputs = state['next']['inputs']
        self.assertEqual(inputs['prompt'], 'skills/knowledge-curation/agents/decision-review.md')
        self.assertTrue((ROOT / inputs['prompt']).is_file())
        self.assertEqual(inputs['remaining']['counts'], {'closure.decision_without_review': 3})
        first, second = inputs['batches']
        self.assertEqual((first['count'], second['count']), (2, 1))
        self.assertEqual(Path(first['output']), self.out / 'work' / 'decision-review' / '1' / 'batch-1.out.json')
        decisions = json.loads(Path(first['input']).read_text())['decisions'] + \
            json.loads(Path(second['input']).read_text())['decisions']
        self.assertEqual([d['written_form'] for d in decisions], ['head', 'pump', 'valve'])
        pump = decisions[1]
        self.assertEqual(pump['candidate'], {'method': 'statistical', 'occurrences': 4, 'passage_id': None,
                                             'noise': None})
        self.assertEqual(pump['docling'], str(self.out / 'docling' / 'a.json'))
        self.assertEqual((pump['decision'], pump['reason']), ('not_a_term', 'the span of a states no definition'))
        self.assertIsNone(decisions[0]['candidate'])
        # A run before the readers end gives the same batches and no new check.
        state = self.build()
        self.assertEqual(state['next']['inputs']['batches'], [first, second])
        self.assertEqual(len(state['step_checks']['decision-review']), 1)
        self.review_output(first, reviewed=('head', 'pump'))
        state = self.build()
        self.assertEqual(state['next']['inputs']['batches'], [second])
        # The reader of the second batch writes no review row and no open_work entry: the build records the decision
        # valve as open work and runs the next step. It writes no batch of a second attempt.
        self.review_output(second)
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-1], 'decision-review')
        self.assertFalse((self.out / 'work' / 'decision-review' / '2').exists())
        checks = state['step_checks']['decision-review']
        self.assertEqual([c['accepted'] for c in checks], [False, False])
        self.assertEqual(checks[-1]['remaining_counts'], {'closure.decision_without_review': 1})
        self.assertEqual(state['records']['decision-review']['checks'], checks[-1]['file'])
        [entry] = [e for e in state['open_work'] if e['step'] == 'decision-review']
        self.assertEqual((entry['check'], entry['item']),
                         ('closure.decision_without_review', ['doc:a', 'valve', 'en', 'valve']))
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM tmp_build_form_decision').fetchone()[0], 4)
            self.assertEqual(sorted(r for r, in db.execute('SELECT written_form FROM tmp_build_decision_review')),
                             ['head', 'pump'])

    def test_review_step_excludes_the_decisions_of_a_rule_of_the_rule_file_of_the_kb_folder(self):
        self.build()
        self.add_decisions(kb_rules=True)
        self.assertEqual([r['triage_rule_id'] for r in build.check_rules(self.db)], ['kb-http', 'ident'])
        # The check of the step terms lists the rule of the KB folder: the rule has strings and no valid sample.
        unchecked = build.check_lists(self.db, 'terms')['lists']['closure.triage_rule_unchecked']
        self.assertEqual([row[0] for row in unchecked], ['kb-http'])
        self.write_marker('terms')
        state = self.build()
        [batch] = state['next']['inputs']['batches']
        self.assertEqual([d['written_form'] for d in json.loads(Path(batch['input']).read_text())['decisions']],
                         ['head', 'pump', 'valve'])

    def test_review_step_writes_the_output_of_a_batch_whose_decisions_all_have_docling_null(self):
        self.build()
        self.add_decisions()
        (self.out / 'docling' / 'a.json').unlink()
        self.write_marker('terms')
        with mock.patch.object(build, 'REVIEW_BATCH_SIZE', 2):
            state = self.build()
        # Code writes the output file of each batch: no batch goes to a reader, and the step finishes.
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-1], 'decision-review')
        folder = self.out / 'work' / 'decision-review' / '1'
        entries = [entry for number in (1, 2)
                   for entry in json.loads((folder / f'batch-{number}.out.json').read_text())['open_work']]
        self.assertEqual(entries, [{'check': 'decision_without_review', 'item': ['doc:a', form, 'en', form],
                                    'reason': build.NO_SOURCE_REASON + '. The document doc:a has no text file in this '
                                              'build. The reason of the decision stays unchecked.', 'passages': []}
                                   for form in ('head', 'pump', 'valve')])
        self.assertEqual(build.NO_SOURCE_REASON, 'the decision names no document file: no source text to read')
        self.assertEqual([c['remaining_counts'] for c in state['step_checks']['decision-review']],
                         [{'closure.decision_without_review': 3}, {}])

    def test_review_step_gives_a_reader_each_batch_with_a_decision_with_source_text(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        with mock.patch.object(build, 'REVIEW_BATCH_SIZE', 2):
            first, second = self.build()['next']['inputs']['batches']
        # A batch file of the state whose decisions all have docling null gets its output file at the next run.
        batch = json.loads(Path(second['input']).read_text())
        batch['decisions'][0]['docling'] = None
        Path(second['input']).write_text(json.dumps(batch))
        state = self.build()
        self.assertEqual(state['next']['inputs']['batches'], [first])
        [entry] = json.loads(Path(second['output']).read_text())['open_work']
        self.assertEqual(entry['item'], ['doc:a', 'valve', 'en', 'valve'])
        # No text file of doc:a holds valve: sources is empty, and the entry names the missing location.
        self.assertEqual(batch['decisions'][0]['sources'], [])
        self.assertEqual(entry['reason'], build.NO_LOCATION_REASON + '. The search read the text file of doc:a. The '
                         'reason of the decision stays unchecked.')

    def test_form_locations_search_the_document_or_every_text_file(self):
        self.build()
        texts = build.review_texts(self.out, self.listing)
        # Step decision-review skips the structured source c: it has no text file.
        self.assertEqual(sorted(texts), ['doc:a', 'doc:b'])
        self.assertEqual(texts['doc:a'], (self.out / 'docling' / 'a.json', 'docling'))
        head, body, absent, missing = build.form_locations(
            texts, [('doc:b', 'head'), ('', 'more text'), ('doc:a', 'pump'), ('doc:x', 'pump')])
        # The text file of doc:b holds the word head. The source of doc:a holds head only as an HTML tag.
        self.assertEqual([entry['document_id'] for entry in head['sources']], ['doc:b'])
        self.assertEqual([(entry['document_id'], entry['format']) for entry in body['sources']], [('doc:b', 'docling')])
        self.assertTrue(body['sources'][0]['span_keys'])
        self.assertEqual(absent, dict(documents_total=0, sources=[]))
        self.assertIsNone(missing)

    def text_folder(self, texts):
        """A build folder with one DoclingDocument file for each entry (id -> list of (heading, text))."""
        out = self.tmp / 'texts'
        (out / 'docling').mkdir(parents=True, exist_ok=True)
        files = []
        for name, sections in texts.items():
            items = [part for number, (heading, text) in enumerate(sections) for part in (
                dict(self_ref=f'#/texts/{2 * number}', label='section_header', text=heading, orig=heading, level=1, prov=[]),
                dict(self_ref=f'#/texts/{2 * number + 1}', label='text', text=text, orig=text, prov=[]))]
            for item in items:
                item.update(parent={'$ref': '#/body'}, children=[], content_layer='body')
            document = dict(schema_name='DoclingDocument', version='1.9.0', name=name, groups=[], tables=[], pictures=[],
                            texts=items, body=dict(self_ref='#/body', children=[{'$ref': i['self_ref']} for i in items]))
            (out / 'docling' / f'{name}.json').write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
            files.append(dict(id=name, file=f'{name}.md', docling=f'docling/{name}.json', **{'class': 'docling'}))
        (out / 'manifest.json').write_text(json.dumps(dict(files=files)))
        return out

    def test_a_written_form_of_any_script_gets_its_location(self):
        out = self.text_folder({
            'ru': [('Арматура', 'Другой текст.'), ('Насос', 'Предохранительный  клапан открыт.')],
            'el': [('Α', 'Η ΒΑΛΒΊΔΑ ασφαλείας ανοίγει.')], 'ja': [('弁', 'この安全弁は開く。')],
            'th': [('ก', 'เปิดวาล์วนิรภัยแล้ว')], 'zh': [('阀', '打开安全阀门。')],
            'fr': [('Vitesse', 'La VÉLOCITÉ est ± 5 m/s, sans vélocités.')]})
        texts = build.review_texts(out)
        for document, form in (('ru', 'предохранительный клапан'), ('el', 'βαλβίδα'), ('ja', '安全弁'), ('th', 'วาล์ว'),
                               ('zh', '安全阀'), ('fr', 'vélocité'), ('fr', '±')):
            for wanted in ('doc:' + document, ''):
                with self.subTest(form, document=wanted):
                    [found] = build.form_locations(texts, [(wanted, form)])
                    [source] = found['sources']
                    self.assertEqual((source['document_id'], source['occurrences'], found['documents_total']),
                                     ('doc:' + document, 1, 1))
        # The span key names the section that holds the form.
        [found] = build.form_locations(texts, [('', 'предохранительный клапан')])
        self.assertEqual(found['sources'][0]['span_keys'], ['#/texts/2'])
        # A part of a word with word spaces, and another word of the same script, give no location.
        for form in ('клапа', 'locit', '全開', 'задвижка'):
            self.assertEqual(build.form_locations(texts, [('', form)])[0]['documents_total'], 0, form)

    def test_location_lists_hold_fifty_files_and_name_the_total_and_the_rest(self):
        out = self.text_folder({f'd{n:02d}': [(f'H{k}', 'The safety valve opens.') for k in range(120 if n == 0 else 1)]
                                for n in range(60)})
        texts = build.review_texts(out)
        [found] = build.form_locations(texts, [('', 'safety valve')])
        self.assertEqual((len(found['sources']), found['documents_total']), (50, 60))
        first = found['sources'][0]
        self.assertEqual((len(first['span_keys']), first['spans_total'], first['occurrences']), (100, 120, 120))
        [every] = build.form_locations(texts, [('', 'safety valve')], 0, 0)
        self.assertEqual((len(every['sources']), len(every['sources'][0]['span_keys'])), (60, 120))

        def command(*options):
            done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), 'locations', '--out', str(out),
                                   '--form=safety valve', *options], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)
        short = command()
        self.assertEqual(len(short['sources']), 50)
        self.assertIn('Text files with the written form: 60. This reply lists 50. Listed files with more spans than their '
                      'list: 1. The option --locations 0 gives', short['text'])
        full = command('--locations', '0')
        self.assertEqual((len(full['sources']), full['text']),
                         (60, 'Text files with the written form: 60. This reply lists 60.'))
        one = command('--document', 'doc:d07', '--characters', '4')
        self.assertEqual(one['sources'][0]['texts'], [dict(span_key='#/texts/0', text='The safety valve ope')])
        self.assertEqual(command('--locations', '2')['documents_total'], 60)

    def test_a_decision_with_a_short_list_holds_the_command_for_the_rest(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        out = self.text_folder({'x': [('A', 'pump')], 'y': [('B', 'pump')], 'z': [('C', 'pump')]})
        rows = [('', 'pump', 'en', 'pump', 'not_a_term', 'r'), ('doc:x', 'pump', 'en', 'pump', 'not_a_term', 'r'),
                ('', 'absent', 'en', 'absent', 'not_a_term', 'r'), ('doc:c', 'pump', 'en', 'pump', 'not_a_term', 'r')]
        manifest = json.loads((out / 'manifest.json').read_text())
        manifest['files'].append(dict(id='c', file='c.ttl', docling=None, **{'class': 'structured'}))
        (out / 'manifest.json').write_text(json.dumps(manifest))
        [batch] = build.review_batches(out, self.db, 1, rows, limits=(2, 2))
        every, one, absent, missing = json.loads(Path(batch['input']).read_text())['decisions']
        self.assertEqual((len(every['sources']), every['documents_total']), (2, 3))
        self.assertTrue(every['more'].endswith(f"kb/build.py locations --out {out} --form=pump --locations 0"), every['more'])
        self.assertNotIn('more', one)
        # The text names what the search read, the source without a text file and the open part.
        self.assertEqual(absent['reason_without_text'], build.NO_LOCATION_REASON + '. Text files that the search read: 3. '
                         'Sources without a text file, which the search did not read: 1 (c). The reason of the decision '
                         'stays unchecked.')
        self.assertIn('The document doc:c has no text file in this build.', missing['reason_without_text'])
        self.assertIsNone(missing['sources'])

    def test_the_command_locations_names_an_empty_form_and_a_document_without_text(self):
        out = self.text_folder({'a': [('Pump', 'A pump.')]})
        for form in ('', '  '):
            for document in ('', 'doc:a', 'doc:zz'):
                with self.subTest(form=form, document=document):
                    reply = build.locations(out, form, document)
                    self.assertEqual((reply['documents_total'], reply['text']),
                                     (0, 'The written form is empty, so the search looked for no text.'))
        self.assertEqual(build.locations(out, 'pump', 'doc:zz')['text'],
                         'The document doc:zz has no text file in this build.')
        self.assertNotIn('decision', build.locations(out, 'valve')['text'])
        self.assertEqual(build.no_text_reason('doc:zz', 'pump', None, {}, []),
                         build.NO_SOURCE_REASON + '. The document doc:zz has no text file in this build. '
                         'The reason of the decision stays unchecked.')

    def test_the_option_locations_stays_in_the_state(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        with mock.patch.object(build, 'review_step', return_value=[]) as step:
            for given, expected in ((None, (50, 100)), (0, (0, 0)), (None, (0, 0)), (7, (7, 7))):
                with self.assertRaises(IndexError):
                    build.build(self.db, self.listing, self.out, 3, locations=given)
                self.assertEqual(step.call_args.args[-1], expected)
        with self.assertRaisesRegex(ValueError, '--locations must be 0 or more'):
            build.build(self.db, self.listing, self.out, 3, locations=-1)

    def test_each_stop_says_how_a_step_agent_runs_a_command(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('ENGINEERING_SKILLS_BINDING', None)
            inputs = self.build()['next']['inputs']
            self.assertEqual((inputs['command'], inputs['runtime']), ('uv run python -B', str(ROOT)))
            project = self.tmp / 'a project'
            os.environ['ENGINEERING_SKILLS_BINDING'] = str(project / '.engineering-skills' / 'binding.json')
            inputs = self.build()['next']['inputs']
        self.assertEqual(shlex.split(inputs['command']),
                         ['uv', 'run', 'python', '-B', str(project / '.engineering-skills' / 'run.py')])
        self.assertEqual((project / inputs['runtime'] / inputs['prompt']).resolve(), (ROOT / inputs['prompt']).resolve())

    def test_review_entry_without_reason_or_passages_covers_no_decision(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        [batch] = self.build()['next']['inputs']['batches']
        self.review_output(batch, open_work=[{'check': 'decision_without_review', 'item': ['doc:a', form, 'en', form]}
                                             for form in ('head', 'pump', 'valve')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(self.open_work(state, 'decision-review'), {'closure.decision_without_review': 3})

    def test_review_output_that_is_no_json_covers_no_decision(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        [batch] = self.build()['next']['inputs']['batches']
        Path(batch['output']).write_text('not json')
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(self.open_work(state, 'decision-review'), {'closure.decision_without_review': 3})

    def pdf_sources(self):
        """A source list with one PDF of two pages."""
        make_pdf(self.tmp / 'src' / 'p.pdf', [(612, 792, 'Page one'), (612, 792, 'Page two')])
        listing = self.tmp / 'pdf-sources.jsonl'
        acquire.write_source_list(listing, [dict(id='p', path='src/p.pdf', language='en')])
        return listing

    def test_build_stops_at_pdf_with_the_windows_and_continues_after_valid_outputs(self):
        listing = self.pdf_sources()
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['finished'], ['init', 'extract', 'plan', 'seed'])
        self.assertEqual(state['next']['step'], 'pdf')
        inputs = state['next']['inputs']
        self.assertEqual((inputs['max_ocr_agents'], inputs['prompt']), (3, 'skills/knowledge-curation/agents/pdf.md'))
        [window] = inputs['windows']
        self.assertEqual((window['source_id'], window['start_page'], window['end_page'], window['start']),
                         ('p', 1, 2, None))
        self.assertNotIn('pdf', window)
        self.assertEqual(Path(window['window_file']).name, '000001-000002_p.pdf')
        self.assertTrue(Path(window['window_file']).is_file())
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['next']['inputs']['windows'], [window])
        texts = [{'label': 'section_header', 'text': 'Scope', 'orig': 'Scope', 'level': 1, 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 5]}]},
                 {'label': 'text', 'text': 'Page one.', 'orig': 'Page one.', 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 100, 'r': 300, 'b': 112, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]},
                 {'label': 'text', 'text': 'Page two.', 'orig': 'Page two.', 'prov': [
                     {'page_no': 2, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]}]
        Path(window['output']).write_text(json.dumps({
            'producer': 'model-x', 'source_id': 'p', 'sequence': 1, 'start_page': 1, 'end_page': 2, 'start': None,
            'end': {'page': 2, 'text': 'Page two.'}, 'sequence_end': True, 'texts': texts, 'tables': [], 'pictures': [],
            'empty_pages': [], 'not_found': []}))
        state = build.build(self.db, listing, self.out, 3)
        self.assertFalse(Path(window['window_file']).exists())
        self.assertEqual(state['next']['step'], 'terms')
        self.assertTrue({'pdf', 'pdf-stitch', 'pdf-recovery', 'pdf-assemble', 'spans', 'load'} <= set(state['finished']))
        self.assertEqual(state['records']['pdf-assemble'],
                         {'p': {'failed_pages': [], 'not_found': [], 'unresolved_overlaps': []}})
        manifest = json.loads((self.out / 'manifest.json').read_text())
        entry = next(e for e in manifest['files'] if e['id'] == 'p')
        self.assertEqual(entry['docling_sha256'], acquire.sha256_file(self.out / 'docling' / 'p.json'))
        spans = json.loads((self.out / 'spans' / 'p.json.spans.json').read_text())
        self.assertTrue(any(s['locator'].endswith('p.1') for s in spans['spans']))

    def write_pdf_output(self, window):
        """Write a valid output of the window of the PDF p of two pages (pdf_sources)."""
        texts = [{'label': 'section_header', 'text': 'Scope', 'orig': 'Scope', 'level': 1, 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 5]}]},
                 {'label': 'text', 'text': 'Page one.', 'orig': 'Page one.', 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 100, 'r': 300, 'b': 112, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]},
                 {'label': 'text', 'text': 'Page two.', 'orig': 'Page two.', 'prov': [
                     {'page_no': 2, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]}]
        Path(window['output']).write_text(json.dumps({
            'producer': 'model-x', 'source_id': 'p', 'sequence': 1, 'start_page': 1, 'end_page': 2, 'start': None,
            'end': {'page': 2, 'text': 'Page two.'}, 'sequence_end': True, 'texts': texts, 'tables': [], 'pictures': [],
            'empty_pages': [], 'not_found': []}))

    def build_with_pdf(self, listing):
        """Build listing to the stop at step terms: write the output of the window of the PDF p at the stop at
        step pdf."""
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['next']['step'], 'pdf')
        [window] = state['next']['inputs']['windows']
        self.write_pdf_output(window)
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['next']['step'], 'terms')
        return state

    def finish_agent_steps(self, listing):
        """Write the marker of each agent step with a marker file and build listing to the status complete."""
        for step in ('terms', 'meanings', 'facts', 'link', 'checks'):
            self.write_marker(step)
            state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['status'], 'complete')
        return state

    def load_term_run(self, document):
        """Load the tmp_build_term_candidate rows of the term run of document (an entry of next.inputs.documents),
        as the terms agent does: kb/passages.py terms with the document and the map, then kb/ontology.py load."""
        found = passages.terms(document['text'], document['format'], min_count=1, document=document['document_id'])
        records = passages.candidates(found, document['document_id'], json.loads(Path(document['map']).read_text()))
        self.assertTrue(records['candidates'])
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            ontology.load(db, records)

    def section_passages(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return dict(db.execute('SELECT section_id,count(*) FROM src_source_passage GROUP BY section_id'))

    def test_rerun_extract_after_a_new_source_keeps_the_finished_work(self):
        make_pdf(self.tmp / 'src' / 'p.pdf', [(612, 792, 'Page one'), (612, 792, 'Page two')])
        acquire.write_source_list(self.listing, acquire.read_source_list(self.listing)
                                  + [dict(id='p', path='src/p.pdf', language='en')])
        state = self.build_with_pdf(self.listing)
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        for source in ('a', 'b'):
            self.load_term_run(documents[source])
        self.finish_agent_steps(self.listing)
        docling = {path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                   for path in sorted((self.out / 'docling').iterdir())}
        self.assertEqual(sorted(docling), ['a.json', 'b.json', 'p.json'])
        before = self.section_passages()
        gaps = json.loads((self.out / 'manifest.json').read_text())
        gaps = next(e for e in gaps['files'] if e['id'] == 'p')['pdf_gaps']
        (self.tmp / 'src' / 'd.md').write_text('# Vorn\n\nKelt text of the new source.\n', encoding='utf-8')
        acquire.write_source_list(self.listing, acquire.read_source_list(self.listing)
                                  + [dict(id='d', path='src/d.md', language='en')])
        state = build.build(self.db, self.listing, self.out, 3, rerun='extract')
        self.assertEqual((state['status'], state['next']['step']), ('waiting', 'terms'))
        records = state['records']
        self.assertEqual((records['extract']['extracted'], records['extract']['kept']), (['d'], ['a', 'b', 'c', 'p']))
        for name, (data, written) in docling.items():
            path = self.out / 'docling' / name
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (data, written), name)
        self.assertEqual(records['pdf-stitch'], {})
        self.assertEqual(records['pdf-assemble'], {'p': gaps})
        self.assertEqual(records['import'], {'files': [], 'kept': ['c']})
        after = self.section_passages()
        self.assertEqual({section: after[section] for section in before}, before)
        self.assertGreater(after.get('sec:d', 0), 0)
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        self.assertEqual({source: documents[source]['term_run'] for source in ('a', 'b', 'd')},
                         {'a': True, 'b': True, 'd': False})
        self.finish_agent_steps(self.listing)

    def test_rerun_of_pdf_assemble_assembles_each_pdf_again(self):
        listing = self.pdf_sources()
        self.build_with_pdf(listing)
        self.finish_agent_steps(listing)
        path = self.out / 'docling' / 'p.json'
        digest = acquire.sha256_file(path)
        os.utime(path, ns=(10 ** 9, 10 ** 9))
        state = build.build(self.db, listing, self.out, 3, rerun='pdf-assemble')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(sorted(state['records']['pdf-assemble']), ['p'])
        self.assertNotEqual(path.stat().st_mtime_ns, 10 ** 9)
        self.assertEqual(acquire.sha256_file(path), digest)

    def test_rerun_of_import_imports_each_structured_source_again(self):
        self.build()
        state = build.build(self.db, self.listing, self.out, 3, rerun='import')
        self.assertEqual(state['records']['import'], {'files': ['c'], 'kept': []})
        state = build.build(self.db, self.listing, self.out, 3, rerun='verify-extraction')
        self.assertEqual(state['records']['import'], {'files': [], 'kept': ['c']})

    def test_state_without_the_key_imported_imports_each_structured_source_one_time(self):
        self.build()
        saved = json.loads((self.out / 'build-state.json').read_text())
        saved.pop('imported')
        (self.out / 'build-state.json').write_text(json.dumps(saved))
        state = build.build(self.db, self.listing, self.out, 3, rerun='verify-extraction')
        self.assertEqual(state['records']['import'], {'files': ['c'], 'kept': []})
        self.assertEqual(json.loads((self.out / 'build-state.json').read_text())['imported'],
                         {'c': acquire.sha256_file(self.tmp / 'src' / 'c.ttl') + ' language en'})
        state = build.build(self.db, self.listing, self.out, 3, rerun='verify-extraction')
        self.assertEqual(state['records']['import'], {'files': [], 'kept': ['c']})

    def test_second_run_with_another_db_stops(self):
        self.build()
        with self.assertRaisesRegex(ValueError, 'db'):
            build.build(self.tmp / 'other.sqlite3', self.listing, self.out, 3)
        with self.assertRaisesRegex(ValueError, 'max_ocr_agents'):
            build.build(self.db, self.listing, self.out, 2)
        with self.assertRaisesRegex(ValueError, 'short_pdf_pages'):
            build.build(self.db, self.listing, self.out, 3, short_pdf_pages=2)
        self.assertFalse((self.tmp / 'other.sqlite3').exists())

    def test_extractions_option_writes_each_extraction_and_its_location_and_a_second_run_with_another_folder_stops(self):
        folder = self.tmp / 'sources' / 'kb-a'
        build.build(self.db, self.listing, self.out, 3, extractions=folder)
        entries = {e['id']: e for e in acquire.read_source_list(self.listing)}
        self.assertEqual({k: v['extraction'] for k, v in entries.items()},
                         {'a': 'sources/kb-a/a.json', 'b': 'sources/kb-a/b.json', 'c': None})
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['a.json', 'b.json'])
        for source_id in ('a', 'b'):
            self.assertEqual((folder / f'{source_id}.json').read_bytes(),
                             (self.out / 'docling' / f'{source_id}.json').read_bytes())
        stored = json.loads((self.out / 'build-state.json').read_text())
        self.assertEqual(stored['extractions'], str(folder.absolute()))
        with self.assertRaisesRegex(ValueError, 'extractions'):
            build.build(self.db, self.listing, self.out, 3, extractions=self.tmp / 'other')
        self.assertFalse((self.tmp / 'other').exists())

    def test_a_resume_from_another_working_directory_keeps_the_default_folder_of_the_state(self):
        # Without --extractions and without the key extractions, the first run stores $PWD/_local/sources/NAME. A
        # resume of the same --out from another working directory takes the stored folder and gives no error.
        first, second = self.tmp / 'cwd-a', self.tmp / 'cwd-b'
        first.mkdir()
        second.mkdir()
        with contextlib.chdir(first):
            stored = self.build()['extractions']
        folder = first / '_local' / 'sources' / self.tmp.name
        self.assertEqual(Path(stored).resolve(), folder.resolve())
        with contextlib.chdir(second):
            self.assertEqual(self.build()['extractions'], stored)
        self.assertFalse((second / '_local').exists())
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['a.json', 'b.json'])

    def test_extractions_come_from_the_key_of_kb_json_of_the_db_folder_and_an_explicit_option_wins(self):
        (self.tmp / 'kb.json').write_text(json.dumps(dict(json.loads(kb_keys()), extractions='sources/kb-a')))
        folder = self.tmp / 'sources' / 'kb-a'
        state = self.build()
        self.assertEqual(state['extractions'], str(folder.absolute()))
        entries = {e['id']: e for e in acquire.read_source_list(self.listing)}
        self.assertEqual({k: v['extraction'] for k, v in entries.items()},
                         {'a': 'sources/kb-a/a.json', 'b': 'sources/kb-a/b.json', 'c': None})
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['a.json', 'b.json'])
        # A second run with the same key gives no error.
        self.assertEqual(self.build()['extractions'], str(folder.absolute()))
        other = self.tmp / 'other'
        state = build.build(self.db, self.listing, self.tmp / 'out2', 3, extractions=other)
        self.assertEqual(state['extractions'], str(other.absolute()))
        self.assertEqual(sorted(p.name for p in other.iterdir()), ['a.json', 'b.json'])

    def test_state_with_extractions_null_takes_the_folder_of_kb_json_and_the_command_gives_no_exit_code_2(self):
        from contextlib import redirect_stdout
        import io
        # Without the key extractions, the build takes the default folder $PWD/_local/sources/NAME.
        self.assertEqual(self.build()['extractions'], str(Path.cwd() / '_local' / 'sources' / self.tmp.name))
        # A state of an earlier version holds extractions null.
        stored = json.loads((self.out / 'build-state.json').read_text())
        (self.out / 'build-state.json').write_text(json.dumps(dict(stored, extractions=None)))
        (self.tmp / 'kb.json').write_text(json.dumps(dict(json.loads(kb_keys()), extractions='sources/kb-a')))
        folder = self.tmp / 'sources' / 'kb-a'
        printed = io.StringIO()
        with redirect_stdout(printed):
            build.main(['--db', str(self.db), '--source-list', str(self.listing), '--out', str(self.out),
                        '--max-ocr-agents', '3'])
        self.assertEqual(json.loads(printed.getvalue())['extractions'], str(folder.absolute()))
        stored = json.loads((self.out / 'build-state.json').read_text())
        self.assertEqual(stored['extractions'], str(folder.absolute()))
        self.assertEqual(stored['finished'][:2], ['init', 'extract'])
        # Another folder than the stored folder still stops the run.
        with self.assertRaisesRegex(ValueError, 'extractions'):
            build.build(self.db, self.listing, self.out, 3, extractions=self.tmp / 'other')

    def test_domain_option_reaches_seed_and_import(self):
        build.build(self.db, self.listing, self.out, 3, 'process-engineering', 'Process engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('process-engineering', 'Process engineering')])
            self.assertEqual({d for d, in db.execute('SELECT DISTINCT domain_id FROM kb_meaning')},
                             {'process-engineering'})

    def test_domain_label_comes_from_kb_json_of_the_db_folder(self):
        state = self.build()
        self.assertEqual((state['domain'], state['domain_label']), ('ontology-engineering', 'Ontology engineering'))
        stored = json.loads((self.out / 'build-state.json').read_text())
        self.assertEqual(stored['domain_label'], 'Ontology engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('ontology-engineering', 'Ontology engineering')])

    def test_explicit_domain_label_wins_over_kb_json(self):
        state = build.build(self.db, self.listing, self.out, 3, domain_label='Ontology work')
        self.assertEqual((state['domain'], state['domain_label']), ('ontology-engineering', 'Ontology work'))
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('ontology-engineering', 'Ontology work')])

    def test_build_of_a_complete_state_runs_each_step_that_the_state_does_not_list_as_finished(self):
        # A state of an earlier version: status complete, the agent steps terms, meanings, facts and checks finished,
        # steps verify-extraction, clear-derived, decision-review, load-owl2rl, reason and gate not finished, and span
        # files without the map index of the gate.
        self.complete_build()
        self.add_decisions()
        saved = json.loads((self.out / 'build-state.json').read_text())
        earlier = ['init', 'extract', 'plan', 'seed', 'pdf', 'pdf-stitch', 'pdf-recovery', 'pdf-assemble', 'spans',
                   'load', 'rdfimport', 'terms', 'meanings', 'facts', 'checks']
        saved.update(status='complete', finished=earlier)
        saved['step_checks'].pop('decision-review')
        (self.out / 'build-state.json').write_text(json.dumps(saved))
        (self.out / 'spans' / 'maps' / '_index.json').unlink()
        checks = {step: len(saved['step_checks'][step]) for step in ('terms', 'meanings', 'facts', 'checks')}
        state = self.build()
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'decision-review')
        self.assertEqual(state['finished'], [step for step in earlier if step != 'spans']
                         + ['spans', 'verify-extraction', 'language-check', 'maps', 'import', 'clear-derived'])
        self.assertTrue((self.out / 'spans' / 'maps' / '_index.json').is_file())
        [batch] = state['next']['inputs']['batches']
        self.review_output(batch, reviewed=('head', 'pump'))
        state = self.build()
        self.assertEqual(state['status'], 'complete')
        self.assertNotIn('next', state)
        self.assertEqual(state['finished'][len(earlier) + 5:], ['decision-review', 'link', 'load-owl2rl', 'reason',
                                                                'gate'])
        self.assertEqual({step: len(state['step_checks'][step]) for step in checks}, checks)
        self.assertEqual(self.open_work(state, 'decision-review'), {'closure.decision_without_review': 1})
        self.assertGreater(state['records']['reason']['derived'], 0)
        gate = json.loads((self.out / 'gate.json').read_text())
        self.assertEqual(gate['derived']['reasoning_run']['run_id'], state['records']['reason']['run_id'])
        self.assertEqual(sorted(gate['source']['quote_check']['documents']), ['a', 'b'])

    def add_database_source(self, script=''):
        """Create src/s.sqlite3 from tests/fixtures/source_database_a.sql plus the SQL text script, and add it to the
        source list with the id s. Return the database file."""
        path = self.tmp / 'src' / 's.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            db.executescript((FIXTURES / 'source_database_a.sql').read_text(encoding='utf-8') + script)
            db.commit()
        entries = acquire.read_source_list(self.listing) + [dict(id='s', path='src/s.sqlite3', language='en')]
        acquire.write_source_list(self.listing, entries)
        return path

    def write_ignore_map(self, state):
        """Write the map file of each source of the stop at step maps with the field ignore for each column, as the
        map agent writes it for tables without terms. Return the next state."""
        self.assertEqual(state['next']['step'], 'maps')
        for source in state['next']['inputs']['maps']:
            path = Path(source['map'])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                'url': source['file'], 'dc:created': '2026-12-14', 'dc:modified': '2026-12-14', 'dc:creator': 'agent',
                'kb:status': 'proposed', 'kb:source_sha256': source['source_sha256'],
                'tables': [{'url': table['table'], 'tableSchema': {'columns': [
                    {'titles': column, 'kb:field': 'ignore'} for column in table['columns']]}}
                    for table in source['tables']]}))
        return self.build()

    def test_database_source_gives_a_row_file_and_no_passage(self):
        # Docling reads no structured source: kb/extract.py writes the row file OUT/rows/s.jsonl and the step spans
        # cuts no passage of the database source.
        self.add_database_source()
        state = self.write_ignore_map(self.build())
        self.assertEqual((state['status'], state['next']['step']), ('waiting', 'terms'))
        self.assertEqual(state['records']['import']['rows']['s']['failed'], 0)
        self.assertFalse((self.out / 'docling' / 's.json').exists())
        locators = [line['locator'] for line in extract.read_row_file(self.out / 'rows' / 's.jsonl')]
        row = 'zarvo {"zarvo_nim":1}'
        self.assertEqual(locators.count(row), 1)
        with closing(ontology.open_db(self.db, 'read')) as db:
            stored = db.execute("SELECT count(*) FROM src_source_passage WHERE section_id='sec:s'").fetchone()[0]
        self.assertEqual(stored, 0)
        self.assertNotIn('ed:s', self.extraction_records())
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        entry = documents['s']
        self.assertEqual((entry['class'], entry['format'], entry['text'], entry['map'], entry['reason']),
                         ('structured', None, None, None, build.IMPORT_REASON))
        self.assertIn(dict(edition_id='ed:s', file='s.sqlite3', reason=build.ROW_FILE_REASON, **{'class': 'structured'}),
                      state['records']['verify-extraction']['without_text'])
        record = state['records']['extract']
        self.assertEqual({key: record[key] for key in ('database_gaps', 'extracted', 'kept')},
                         {'database_gaps': {}, 'extracted': ['a', 'b', 'c', 's'], 'kept': []})
        self.assertIn('no publisher in the file or in the source list', record['report'][-1])

    def test_extract_record_reports_an_open_point_of_a_source_and_another_row_file_gives_another_import(self):
        folder = self.tmp / 'reader'
        folder.mkdir()
        (folder / 'r.csv').write_bytes(b'code,d\nA,20 \xb5m\n')
        listing = folder / 'sources.jsonl'
        acquire.write_source_list(listing, [dict(id='r', path='r.csv', publisher='Org')])
        record = build.run_step('extract', self.db, listing, folder / 'out', 'd', extractions=folder / 'x')
        self.assertEqual(len(record['report']), 1)
        self.assertIn('source r, content: the file holds bytes that are no UTF-8', record['report'][0])
        entry = extract.read_manifest(folder / 'out')['files'][0]
        digest = build.import_digest(entry, 'map', folder)
        self.assertEqual(digest, f"{entry['source_sha256']} rows {entry['rows_sha256']}")
        self.assertNotEqual(build.import_digest(dict(entry, rows_sha256='0' * 64), 'map', folder), digest)

    def test_build_stores_every_row_across_the_former_limit_in_the_row_file(self):
        rows = 10001
        self.add_database_source(
            'CREATE TABLE plindor (plindor_n INTEGER PRIMARY KEY, vesk TEXT);\n'
            'WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < %d)\n'
            "INSERT INTO plindor SELECT i, 'vesk ' || i FROM n;\n" % rows)
        state = self.build()
        gaps = state['records']['extract']['database_gaps']
        self.assertEqual(gaps, {})
        locators = [line['locator'] for line in extract.read_row_file(self.out / 'rows' / 's.jsonl')
                    if line['table'] == 'plindor']
        self.assertCountEqual(locators, ['plindor {"plindor_n":%d}' % i for i in range(1, rows + 1)])
        stored = json.loads((self.out / 'build-state.json').read_text())
        self.assertEqual(stored['records']['extract'], state['records']['extract'])

    def test_build_with_a_database_source_reaches_the_status_complete(self):
        self.add_database_source()
        self.write_ignore_map(self.build())
        state = self.complete_build()
        self.assertEqual(state['status'], 'complete')
        gate = json.loads((self.out / 'gate.json').read_text())
        self.assertNotIn('s', gate['source']['quote_check']['documents'])

    def test_command_without_db_fails(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), '--source-list',
                                 str(self.listing), '--out', str(self.out), '--max-ocr-agents', '2'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--db', result.stderr)
        self.assertFalse(self.out.exists())


class GateStepTest(unittest.TestCase):
    """Step spans and step gate of kb/build.py on one Markdown source with one meaning."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        (self.tmp / 'src').mkdir()
        (self.tmp / 'src' / 'b.md').write_text('# Pump\n\nA pump is a machine that moves a fluid through a pipe.\n',
                                               encoding='utf-8')
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [dict(id='b', path='src/b.md', language='en')])
        (self.tmp / 'kb.json').write_text(kb_keys())
        (self.tmp / 'questions.md').write_text('| ID | Level | Question |\n|---|---|---|\n'
                                               '| CQ-B-01 | L1 | Passages? |\n| CQ-B-02 | L2 | Derived facts? |\n')
        self.cq = self.tmp / 'cq.sql'
        self.cq.write_text("-- CQ: CQ-B-01\n-- expect: [[1]]\n"
                           "SELECT count(*) FROM src_source_passage WHERE passage_id='psg:b:0001'\n\n"
                           "-- CQ: CQ-B-02\n-- expect: [[0]]\nSELECT count(*) FROM kb_fact WHERE origin='derived'\n")
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat(),
                                                          'cq': {'questions': str(self.tmp / 'questions.md')},
                                                          'support': {'min_words': 3, 'min_share': 0.3}}))
        self.db, self.out = self.tmp / 'kb.sqlite3', self.tmp / 'out'

    def test_span_step_writes_the_map_index_that_the_gate_reads(self):
        state = build.build(self.db, self.listing, self.out, 1)
        self.assertEqual(state['next']['step'], 'terms')
        maps = self.out / 'spans' / 'maps'
        index = json.loads((maps / '_index.json').read_text())
        self.assertEqual(sorted(index), ['b'])
        self.assertEqual((index['b']['root'], index['b']['file'], index['b']['format']),
                         ('out', 'docling/b.json', 'docling'))
        self.assertEqual(json.loads((maps / 'b.json').read_text()), {'#/texts/0': 'psg:b:0001'})
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, dict(entities=[dict(entity_id='ex:Pump', kind='class')],
                                   meanings=[dict(meaning_id='mPump', entity_id='ex:Pump',
                                                  domain_id='ontology-engineering', authority='domain_passage',
                                                  definition='A pump is a machine that moves a fluid through a pipe.',
                                                  passage_id='psg:b:0001')]))
            db.commit()
        record = build.run_gate(self.db, self.out, self.cq)
        self.assertEqual(record['file'], str(self.out / 'gate.json'))
        for check in ('source.quote_check', 'source.support'):
            self.assertEqual(record['status'][check], 'ALL_CHECKED')
        self.assertEqual((record['status']['source.cq'], record['status']['derived.cq']), ('PASS', 'PASS'))
        gate = json.loads((self.out / 'gate.json').read_text())
        quote = gate['source']['quote_check']
        self.assertEqual((quote['definitions'], quote['checked'], quote['errors'], quote['findings']['count']),
                         (1, 1, 0, 0))
        self.assertEqual(quote['documents']['b']['documents'], ['doc:b'])
        self.assertEqual(quote['map_index'], str(maps / '_index.json'))

    def test_meaning_batches_give_the_passage_and_the_definitions_of_each_ambiguous_occurrence(self):
        from docling_core.types.doc import DoclingDocument
        document = DoclingDocument(name='b')
        document.add_heading('Pump')
        document.add_text(label='text', text='A pump is a machine that moves a fluid through a pipe.')
        for name, content in (('docling/b.json', document.model_dump_json()), ('spans/maps/b.json', '{"#/texts/0": "psg:b:0001"}'),
                              ('manifest.json', json.dumps(dict(files=[dict(id='b', docling='docling/b.json')])))):
            (self.out / name).parent.mkdir(parents=True, exist_ok=True)
            (self.out / name).write_text(content)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(''.join((Path(build.__file__).parent / name).read_text() for name in ('schema.sql', 'ontology.sql')))
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc:b','test','Pumps')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed:b','doc:b','1','file','file:b')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec:b','ed:b','file')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES('psg:b:0001','sec:b','#/texts/0')")
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('ontology-engineering','Ontology engineering')")
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            ontology.load(db, dict(
                entities=[dict(entity_id=f'ex:{k}', kind='class') for k in ('Pump', 'Shoe')],
                meanings=[dict(meaning_id=f'm{k}', entity_id=f'ex:{k}', domain_id='ontology-engineering',
                               authority='domain_passage', definition=text, passage_id='psg:b:0001')
                          for k, text in (('Pump', 'A machine that moves a fluid.'), ('Shoe', 'A shoe without laces.'))],
                forms=[dict(meaning_id=f'm{k}', written_form='pump', language='en', form_type='canonical') for k in ('Pump', 'Shoe')],
                occurrences=[dict(passage_id='psg:b:0001', written_form='pump', language='en', start_offset=n,
                                  end_offset=n + 4, method='pattern') for n in (0, 7)]))
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(build.main(['meaning-batches', '--db', str(self.db), '--out', str(self.out)]), 0)
        result = json.loads(printed.getvalue())
        self.assertEqual((result['occurrences'], result['passages_without_text']), (2, []))
        [batch] = result['batches']
        batch = json.loads(Path(batch['file']).read_text())
        self.assertIn('moves a fluid through a pipe', batch['passages']['psg:b:0001']['text'])
        [form] = batch['forms'].values()
        self.assertEqual([c['definition'] for c in form['candidates']], ['A machine that moves a fluid.', 'A shoe without laces.'])
        self.assertEqual([row['start_offset'] for row in batch['occurrences']], [0, 7])

    def finish_agent_steps(self, **gate_options):
        """Write the marker file of each agent step and run the build after each marker. Only the first run after
        the step spans gets gate_options. Returns the last state."""
        build.build(self.db, self.listing, self.out, 1)
        for number, step in enumerate(('terms', 'meanings', 'facts', 'link', 'checks')):
            (self.out / 'agent-done').mkdir(exist_ok=True)
            (self.out / 'agent-done' / f'{step}.json').write_text(json.dumps({'step': step, 'open_work': []}))
            state = build.build(self.db, self.listing, self.out, 1, **(gate_options if number == 0 else {}))
        return state

    def test_a_build_without_a_checks_file_completes_and_names_the_absent_values(self):
        (self.tmp / 'checks.json').unlink()
        state = self.finish_agent_steps()
        self.assertEqual((state['status'], state['finished'][-1]), ('complete', 'gate'))
        record = state['records']['gate']
        self.assertIn(f"The file {self.tmp.resolve() / 'checks.json'} is absent.", record['note'])
        self.assertIn('Keys that no checks file states: as_of, cq, declaration, upper.', record['note'])
        self.assertEqual(record['status']['source.closure'], 'CLOSED')
        gate = json.loads((self.out / 'gate.json').read_text())
        self.assertIsNone(gate['checks']['as_of'])
        self.assertEqual(gate['checks']['options']['status'], 'NONSTANDARD')
        self.assertFalse((self.tmp / 'checks.json').exists())
        (self.tmp / 'checks.json').write_text('{}')
        self.assertNotIn('note', build.run_gate(self.db, self.out))

    def test_gate_is_the_last_step_of_the_build(self):
        expect = self.tmp / 'cq-expect.json'
        expect.write_text(json.dumps([dict(id='CQ-B-01', level='L1', expect=[[1]]),
                                      dict(id='CQ-B-02', level='L2', expect=[[0]])]))
        # The later runs give no --cq-file and no --cq-expect: the build takes the values of build-state.json.
        state = self.finish_agent_steps(cq_file=self.cq, cq_expect=expect)
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(state['finished'][-4:], ['checks', 'load-owl2rl', 'reason', 'gate'])
        self.assertEqual((state['cq_file'], state['cq_expect']), (str(self.cq), str(expect)))
        record = state['records']['gate']
        self.assertEqual(record['inputs'][record['inputs'].index('--cq-file') + 1], str(self.cq))
        self.assertEqual(record['inputs'][record['inputs'].index('--cq-expect') + 1], str(expect))
        self.assertEqual(record['status']['source.cq'], 'PASS')
        gate = json.loads((self.out / 'gate.json').read_text())
        self.assertEqual(gate['source']['cq']['expect'], str(expect))
        with mock.patch.object(build, 'run_gate', side_effect=AssertionError('the gate ran again')):
            self.assertEqual(build.build(self.db, self.listing, self.out, 1)['status'], 'complete')
            self.assertEqual(build.build(self.db, self.listing, self.out, 1, cq_file=self.cq)['status'], 'complete')

    def test_later_run_with_another_cq_file_runs_the_gate_again(self):
        state = self.finish_agent_steps()
        self.assertEqual(state['finished'][-1], 'gate')
        self.assertEqual(state['records']['gate']['status']['source.cq'], 'ERROR')
        self.assertNotIn('--cq-file', state['records']['gate']['inputs'])
        state = build.build(self.db, self.listing, self.out, 1, cq_file=self.cq)
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(state['finished'].count('gate'), 1)
        self.assertEqual(state['finished'][-1], 'gate')
        self.assertEqual(state['cq_file'], str(self.cq))
        record = state['records']['gate']
        self.assertEqual(record['inputs'][record['inputs'].index('--cq-file') + 1], str(self.cq))
        self.assertEqual(record['status']['source.cq'], 'PASS')


if __name__ == '__main__':
    unittest.main()
