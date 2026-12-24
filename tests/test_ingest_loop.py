"""kb/ingest_loop.py, kb/merge_labels.py and kb/export_entities.py with a new empty database and invented files."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import export_entities  # noqa: E402
import ingest_loop  # noqa: E402
import merge_entities  # noqa: E402
import merge_labels  # noqa: E402
import ontology  # noqa: E402

SHA = hashlib.sha256(b'source').hexdigest()


def pid(source, page=1):
    return f'psg:{source}:page-{page:06d}'


def page(source, number=1, text=None, **more):
    text = f'A gear of {source} is a wheel with teeth on page {number}.' if text is None else text
    return dict(dict(passage_id=pid(source, number), section_id=f'sec:{source}', ordinal=number, page_number=number,
                     locator=f'PDF physical page {number}', text=text, in_discovery=False,
                     sha256=hashlib.sha256(text.encode()).hexdigest(), page_kind='body'), **more)


def records(source, entity='ex:Gear', label='gear', definition='a wheel with teeth', meaning=None, facts=(), **more):
    meaning = meaning or f'm-{entity}-{source}'
    return dict(dict(
        entities=[dict(entity_id=entity, kind='class')],
        meanings=[dict(meaning_id=meaning, entity_id=entity, domain_id='general', authority='domain_passage',
                       passage_id=pid(source), definition=definition)],
        forms=[dict(meaning_id=meaning, written_form=label, language='en', form_type='canonical')],
        facts=[dict(triple=list(t), passage_id=pid(source)) for t in facts]), **more)


class LoopCase(unittest.TestCase):
    sources = 4

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.db_path, self.work = self.dir / 'kb.sqlite3', self.dir / 'work'
        self.media, self.errors = self.dir / 'refs', self.dir / 'errors.jsonl'
        self.media.mkdir()
        with closing(ontology.open_db(self.db_path, 'init')) as db, db:
            if not db.execute("SELECT 1 FROM kb_domain WHERE domain_id='general'").fetchone():
                db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('general','General')")
        for name in ('pages', 'records'):
            (self.work / name).mkdir(parents=True)
        self.list = self.dir / 'sources.jsonl'
        self.list.write_text(''.join(json.dumps(dict(
            id=f'S{i}', path=f's{i}.pdf', title=f'Title {i}', publisher='Issuer', edition='1', url='https://example.org/',
            language='en', sha256=SHA)) + '\n' for i in range(self.sources)))

    def pages(self, source, *lines):
        path = self.work / 'pages' / f'{source}.jsonl'
        path.write_text(''.join(json.dumps(line) + '\n' for line in lines or (page(source),)))

    def give(self, source, data, pages=True):
        if pages:
            self.pages(source)
        (self.work / 'records' / f'{source}.records.json').write_text(json.dumps(data))
        (self.work / 'records' / f'{source}.done').touch()

    def run_loop(self):
        loop = ingest_loop.Loop(self.db_path, self.work, [self.list], self.errors, self.media)
        self.addCleanup(loop.db.close)
        result = loop.run(once=True)
        return loop, result

    def rows(self, sql, *values):
        with closing(sqlite3.connect(self.db_path)) as db:
            return db.execute(sql, values).fetchall()

    def error_lines(self):
        return [json.loads(line) for line in self.errors.read_text().splitlines()] if self.errors.exists() else []

    def loaded(self, source):
        return json.loads((self.work / 'loaded' / f'{source}.json').read_text())


class Loop(LoopCase):
    def test_file_with_the_id_of_a_merged_entity_loads_into_the_active_entity(self):
        self.give('S0', records('S0'))
        self.give('S1', records('S1', entity='ex:Cog', label='cog', definition='a gear wheel'))
        self.run_loop()
        with closing(ontology.open_db(self.db_path, 'load')) as db:
            merge_entities.merge_entities(db, [{'from': 'ex:Cog', 'to': 'ex:Gear', 'reason': 'same part'}])
        self.give('S2', records('S2', entity='ex:Cog', label='cog wheel', facts=[('ex:Cog', 'ex:partOf', 'ex:Cog2')],
                                entities=[dict(entity_id=e, kind=k) for e, k in (
                                    ('ex:Cog', 'class'), ('ex:Cog2', 'class'), ('ex:partOf', 'object_property'))]))
        self.run_loop()
        self.assertEqual(self.rows('SELECT DISTINCT entity_id FROM kb_meaning'), [('ex:Gear',)])
        self.assertEqual(self.rows('SELECT subject FROM kb_fact'), [('ex:Gear',)])

    def test_pages_and_records_of_one_source(self):
        self.pages('S0', page('S0'), page('S0', 2, in_discovery=True))
        self.give('S0', records('S0', rules=[dict(rule_id='r', version=1, kind='kb', condition='c', action='a',
                                                  passage_id=pid('S0'), body=[['?x', 'rdf:type', 'ex:Gear']],
                                                  head=['?x', 'rdf:type', 'ex:Gear'])]), pages=False)
        self.run_loop()
        self.assertEqual(self.error_lines(), [])
        self.assertEqual(self.rows('SELECT document_id,issuer,title FROM source_document'), [('doc:S0', 'Issuer', 'Title 0')])
        self.assertEqual(self.rows('SELECT edition_id,source_sha256,language FROM src_edition_evidence'), [('ed:S0', SHA, 'en')])
        self.assertEqual(self.rows('SELECT ordinal,locator FROM src_source_passage ORDER BY 1'),
                         [(1, 'PDF physical page 1'), (2, 'PDF physical page 2')])
        self.assertEqual(self.rows('SELECT page_number,language_status,text_status FROM discovery_record'),
                         [(1, 'declared', 'native_text_candidate')])
        self.assertEqual(self.rows("SELECT count(*) FROM discovery_fts WHERE discovery_fts MATCH 'teeth'"), [(1,)])
        self.assertEqual(self.rows("SELECT definition,json_extract(definitions,'$[0].\"@language\"') FROM kb_meaning"),
                         [('a wheel with teeth', 'en')])
        self.assertEqual(self.rows('SELECT kind,body_sql FROM kb_inference_rule WHERE rule_id=?', 'r'), [('case', None)])
        state = self.loaded('S0')
        self.assertEqual((state['pages']['discovery_added'], state['records']['rules_as_case']), (1, 1))
        listed = [json.loads(line) for line in (self.work / 'entities.jsonl').read_text().splitlines()]
        self.assertIn(dict(entity_id='ex:Gear', iri=None, kind='class', labels=[['gear', 'en', 'canonical']]), listed)

    def test_page_repair_rechecks_unchanged_records(self):
        for i, noun in enumerate(('spindle', 'valve', 'motor')):
            source = f'S{i}'
            self.give(source, records(source, entity=f'ex:T{i}', label=noun, definition=noun))
        self.run_loop()
        for i, noun in enumerate(('spindle', 'valve', 'motor')):
            source = f'S{i}'
            self.assertEqual(self.loaded(source)['records']['fields_removed'], 1)
            self.pages(source, page(source, text=f'The {noun} rotates.'))
        self.run_loop()
        for i in range(3):
            self.assertEqual(self.loaded(f'S{i}')['records']['fields_removed'], 0)

    def test_bad_page_identity_leaves_independent_pages(self):
        for index, bad in enumerate((dict(sha256='x'), dict(source_sha256='wrong'), dict(sha256=''))):
            self.pages(f'S{index}', page(f'S{index}', **bad), page(f'S{index}', number=2))
        self.run_loop()
        self.assertEqual(self.rows('SELECT page_number FROM discovery_record'), [(2,)] * 3)
        self.assertEqual(len([e for e in self.error_lines() if 'digest differs' in e['error']]), 3)

    def test_another_target_cannot_reuse_receipts(self):
        self.give('S0', records('S0'))
        self.run_loop()
        for name in ('second', 'replacement', 'another'):
            target = self.dir / name
            with closing(ontology.open_db(target, 'init')):
                pass
            with self.assertRaisesRegex(ValueError, 'different database'):
                ingest_loop.Loop(target, self.work, [self.list], self.errors)
        self.run_loop()
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning'), [(1,)])

    def without_identity(self, *sources):
        for source in sources:
            state = self.loaded(source)
            state.pop('target')
            for part in ('pages', 'records'):
                state[part].pop('dependencies')
            (self.work / 'loaded' / f'{source}.json').write_text(json.dumps(state))

    def test_receipts_of_an_earlier_version_get_the_identity_of_the_database(self):
        for i in range(3):
            self.give(f'S{i}', records(f'S{i}', entity=f'ex:T{i}', label=f'gear{i}'))
        self.run_loop()
        before = [self.loaded(f'S{i}') for i in range(3)]
        self.without_identity('S0', 'S1', 'S2')
        self.pages('S2', page('S2'), page('S2', number=2))        # a file that changed after its receipt loads again
        self.run_loop()
        for i in range(2):
            self.assertEqual(self.loaded(f'S{i}'), before[i])
        self.assertNotEqual(self.loaded('S2')['pages'], before[2]['pages'])
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning'), [(3,)])

    def test_receipt_without_a_proof_of_its_database_stays_aside_and_its_files_load(self):
        self.give('S0', records('S0'))
        self.run_loop()
        self.without_identity('S0')
        target = self.dir / 'second'
        with closing(ontology.open_db(target, 'init')) as db, db:
            db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label) VALUES('general','General')")
        loop = ingest_loop.Loop(target, self.work, [self.list], self.errors)
        self.addCleanup(loop.db.close)
        loop.run(once=True)
        self.assertEqual(loop.db.execute('SELECT count(*) FROM kb_meaning').fetchone(), (1,))
        self.assertTrue((self.work / 'loaded' / 'unidentified' / 'S0.json').is_file())
        self.assertEqual([e['status'] for e in self.error_lines() if 'names no database' in e['error']], ['receipt_set_aside'])

    def test_hold_applies_to_a_dependency_retry_then_releases(self):
        self.give('S0', records('S0', facts=[('ex:Gear', 'rdfs:subClassOf', 'ex:Late')]))
        (self.work / 'entities.jsonl').write_text(json.dumps(dict(entity_id='ex:Late', iri=None, kind='class', labels=[])) + '\n')
        loop, _ = self.run_loop()
        loop.hold = self.dir / 'hold.json'
        loop.hold.write_text('["S0"]')
        self.give('S1', records('S1', entity='ex:Late', label='late', definition=''))
        loop.run(once=True)
        self.assertEqual(self.rows('SELECT count(*) FROM kb_fact'), [(0,)])
        loop.hold.write_text('[]')
        loop.run(once=True)
        self.assertEqual(self.rows('SELECT count(*) FROM kb_fact'), [(1,)])

    def test_restart_and_corrected_file(self):
        self.give('S0', records('S0', definition='a pump'))
        self.run_loop()
        self.assertEqual([x['status'] for x in self.error_lines()], ['field_removed'])
        _, result = self.run_loop()
        self.assertEqual((self.rows('SELECT definition FROM kb_meaning'), len(self.error_lines())), ([('',)], 1))
        self.give('S0', records('S0'), pages=False)
        self.run_loop()
        self.assertEqual(self.rows('SELECT definition FROM kb_meaning'), [('a wheel with teeth',)])
        self.assertEqual(self.loaded('S0')['records']['fields_removed'], 0)

    def test_record_waits_for_an_entity_of_a_later_file(self):
        (self.work / 'entities.jsonl').write_text(json.dumps(dict(entity_id='ex:Late', iri=None, kind='class', labels=[])) + '\n')
        self.give('S0', records('S0', facts=[('ex:Gear', 'rdfs:subClassOf', 'ex:Late')]))
        self.run_loop()
        self.assertEqual(self.loaded('S0')['records']['waiting'], 1)
        self.assertEqual(self.rows('SELECT count(*) FROM kb_fact'), [(0,)])
        self.give('S1', records('S1', entity='ex:Late', label='late', definition=''))
        loop, _ = self.run_loop()      # a new process reads the waiting records from the files
        self.assertEqual(self.rows('SELECT subject,object FROM kb_fact'), [('ex:Gear', 'ex:Late')])
        self.assertEqual((self.loaded('S0')['records']['waiting'], loop.waiting), (0, {}))
        self.assertEqual([x['status'] for x in self.error_lines()], ['waiting', 'loaded'])
        self.assertEqual((self.work / 'entities.jsonl').read_text().count('ex:Late'), 1)

    def test_equal_entity_takes_the_stored_id_in_every_file(self):
        self.give('S0', records('S0'))
        self.run_loop()
        self.give('S1', records('S1', entity='ex:GearWheel', label='Gear'))
        self.give('S2', records('S2', entity='ex:Hub', label='hub', definition='',
                                facts=[('ex:Hub', 'rdfs:seeAlso', 'ex:GearWheel')]))
        self.run_loop()
        self.assertEqual(self.rows("SELECT entity_id FROM kb_entity WHERE entity_id LIKE 'ex:%' ORDER BY 1"),
                         [('ex:Gear',), ('ex:Hub',)])
        self.assertEqual(self.rows('SELECT object FROM kb_fact'), [('ex:Gear',)])
        self.assertEqual(self.loaded('S1')['records']['merged'], {'ex:GearWheel': 'ex:Gear'})

    def test_one_id_for_two_meanings(self):
        self.give('S0', records('S0', meaning='m'))
        self.give('S1', records('S1', meaning='m'))
        self.run_loop()
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning WHERE passage_id IN (?,?)', pid('S0'), pid('S1')), [(2,)])
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning_form'), [(2,)])
        self.assertEqual(self.error_lines(), [])

    def test_failure_of_one_source(self):
        self.give('S0', records('S0'))
        (self.work / 'records' / 'S0.records.json').write_text('{')
        (self.work / 'records' / 'S1.done').touch()
        self.give('UNKNOWN', records('UNKNOWN'))
        self.give('S2', records('S2'))
        self.run_loop()
        failed = {x['source_id'] for x in self.error_lines() if x['status'] == 'source_failed'}
        self.assertEqual(failed, {'S0', 'S1', 'UNKNOWN'})
        self.assertEqual(self.loaded('S2')['records']['loaded']['meanings'], 1)

    def test_text_in_reading_order_replaces_the_layout_text(self):
        layout, ordered = 'The pump moves   A bearing carries the load', 'The pump moves the coolant. A bearing carries the load.'
        self.pages('S0', page('S0', text=layout), page('S0', 2, text='a gear wheel with many teeth on the rim'))
        self.run_loop()
        self.pages('S0', page('S0', text=ordered, read_by='reading_order'),
                   page('S0', 2, text='another text of the same page without a mark'))
        self.run_loop()
        self.assertEqual(self.rows('SELECT content FROM discovery_record ORDER BY page_number'),
                         [(ordered,), ('a gear wheel with many teeth on the rim',)])
        self.assertEqual(self.rows("SELECT count(*) FROM discovery_fts WHERE discovery_fts MATCH 'coolant'"), [(1,)])
        evidence = json.loads(self.rows('SELECT evidence_json FROM discovery_record WHERE page_number=1')[0][0])
        self.assertEqual((evidence['method'], evidence['native_extraction_sha256'], evidence['layout_sha256']),
                         ('pdftotext', *(hashlib.sha256(t.encode()).hexdigest() for t in (ordered, layout))))
        self.assertEqual(self.rows('SELECT span_sha256 FROM src_source_passage WHERE ordinal=1'),
                         [(evidence['native_extraction_sha256'],)])

    def test_order_of_the_source_ids_decides_a_shared_record_id(self):
        """20 generated pairs of record files with shared IDs, each loaded in two time orders."""
        import os
        import random
        for case in range(20):
            digests = []
            choice = random.Random(case)
            words = [choice.choice(['wheel', 'shaft', 'valve', 'pump']) for _ in range(2)]
            shared = choice.choice(['m-shared', None])
            texts = [f'A {word} is the part {case}.{n}.' for n, word in enumerate(words)]
            for order in ((1, 2), (2, 1)):
                base = self.dir / f'{case}-{order[0]}'
                for name in ('pages', 'records'):
                    (base / name).mkdir(parents=True)
                database = base / 'kb.sqlite3'
                with closing(ontology.open_db(database, 'init')) as db, db:
                    db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label) VALUES('general','General')")
                for source, text, word, time in zip(('S0', 'S1'), texts, words, order):
                    (base / 'pages' / f'{source}.jsonl').write_text(json.dumps(page(source, text=text)) + '\n')
                    file = base / 'records' / f'{source}.records.json'
                    file.write_text(json.dumps(records(source, entity=choice.choice(['ex:A']) if shared else f'ex:{source}',
                                                       label=word, definition=text, meaning=shared)))
                    (base / 'records' / f'{source}.done').touch()
                    for name in (file, base / 'pages' / f'{source}.jsonl'):
                        os.utime(name, (time * 1000, time * 1000))
                loop = ingest_loop.Loop(database, base, [self.list], base / 'errors.jsonl')
                loop.run(once=True)
                self.assertEqual(loop.db.execute('SELECT count(*) FROM kb_meaning').fetchone(), (2,))
                digests.append(ontology.rows_digest(loop.db))
                loop.db.close()
            self.assertEqual(digests[0], digests[1], case)

    def test_other_text_of_a_stored_passage_gives_a_note(self):
        long = 'a long text of the page that the text layer of the file gave'
        self.pages('S0', page('S0', text=long), page('S0', 2, text=long), page('S0', 3), page('S0', 4, text=''))
        self.run_loop()
        self.assertEqual(self.error_lines(), [])
        self.pages('S0', page('S0', text='another text without a mark'),
                   page('S0', 2, text='a reading of a page that has text', read_by='agent', text_changed=True), page('S0', 3),
                   page('S0', 4, text='a reading of the empty page', read_by='ocr', text_changed=True, ocr_confidence=81.5,
                        ocr_state='read'))
        self.run_loop()
        self.assertEqual([(x['status'], x['record_id'], x['record']['stored_sha256']) for x in self.error_lines()], [
            ('note', pid('S0', n), hashlib.sha256(long.encode()).hexdigest()) for n in (1, 2)])
        for text, sha in self.rows('SELECT content,span_sha256 FROM discovery_record JOIN src_source_passage ON ordinal=page_number'):
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), sha)
        reading = json.loads(self.rows('SELECT evidence_json FROM discovery_record WHERE page_number=4')[0][0])['page_reading']
        self.assertEqual((reading['ocr_confidence'], reading['ocr_state']), (81.5, 'read'))
        self.run_loop()
        self.assertEqual(len(self.error_lines()), 2)

    def test_evidence_names_the_reader_of_the_page(self):
        self.pages('S0', page('S0', method='pypdfium2 text layer'), page('S0', 2),
                   page('S0', 3, text='', method='pypdfium2 text layer', error='RuntimeError: broken page'))
        self.run_loop()
        evidence = [json.loads(row[0]) for row in self.rows('SELECT evidence_json FROM discovery_record ORDER BY page_number')]
        self.assertEqual([(e['method'], e.get('error')) for e in evidence], [
            ('pypdfium2 text layer', None), ('pdftotext -layout', None), ('pypdfium2 text layer', 'RuntimeError: broken page')])

    def test_text_of_a_scan_fills_the_stored_page(self):
        self.pages('S0', page('S0', text=''))
        self.run_loop()
        self.assertEqual(self.rows('SELECT content,text_status FROM discovery_record'), [('', 'no_native_text')])
        self.pages('S0', page('S0', text='torque of the shaft', in_discovery=True, read_by='ocr', text_changed=True))
        self.run_loop()
        self.assertEqual(self.rows('SELECT content,text_status,ocr_status FROM discovery_record'),
                         [('torque of the shaft', 'ocr_candidate', 'complete')])
        self.assertEqual(self.rows("SELECT count(*) FROM discovery_fts WHERE discovery_fts MATCH 'torque'"), [(1,)])
        self.assertEqual(self.rows('SELECT span_sha256 FROM src_source_passage'),
                         [(hashlib.sha256(b'torque of the shaft').hexdigest(),)])

    def test_better_reading_replaces_an_earlier_reading_only(self):
        long = 'a long text of the page that the first reading of the image gave'
        better = 'a long text of the page that the second reading of the image gave'
        self.pages('S0', page('S0', text=long, read_by='ocr', text_changed=True), page('S0', 2, text=long))
        self.run_loop()
        self.pages('S0', page('S0', text=better, read_by='agent', text_changed=True, in_discovery=True),
                   page('S0', 2, text=better, read_by='agent', text_changed=True, in_discovery=True))
        self.run_loop()
        self.assertEqual(self.rows('SELECT content FROM discovery_record ORDER BY page_number'), [(better,), (long,)])
        self.assertEqual(self.rows("SELECT count(*) FROM discovery_fts WHERE discovery_fts MATCH 'second'"), [(1,)])

    def test_media_references(self):
        row = dict(provider='other', record_id='fig:S0:1', revision='1', canonical_uri='https://example.org/s0.pdf',
                   media_type='image', mime_type='image/png', title='Figure 1', observed_at='2026-12-24T00:00:00Z',
                   passage_id=pid('S0'), segments=[dict(segment_type='description', text='A gear', page_number=1)])
        (self.media / 'S0.media.jsonl').write_text('\n'.join(map(json.dumps, (row, dict(row, passage_id='none', record_id='x')))))
        self.run_loop()
        self.assertFalse((self.work / 'loaded' / 'S0.json').exists())
        self.pages('S0')
        self.run_loop()
        self.assertEqual(self.rows('SELECT record_id,passage_id FROM media_reference'), [('fig:S0:1', pid('S0'))])
        self.assertEqual(self.loaded('S0')['media']['refused'], 1)
        self.assertEqual([x['table'] for x in self.error_lines()], ['media_reference'])

    def test_change_by_another_process(self):
        loop, _ = self.run_loop()
        with closing(ontology.open_db(self.db_path, 'load')) as db:
            ontology.load(db, dict(entities=[dict(entity_id='ex:Other', kind='class')]), {})
        self.give('S0', records('S0', facts=[('ex:Gear', 'rdfs:seeAlso', 'ex:Other')]))
        loop.run(once=True)
        self.assertEqual(self.rows('SELECT object FROM kb_fact'), [('ex:Other',)])

    def test_parts_and_hold(self):
        self.give('S0', records('S0'))
        self.pages('S1')
        hold = self.dir / 'hold.json'
        hold.write_text(json.dumps(['S1']))
        first = ingest_loop.Loop(self.db_path, self.work, [self.list], self.errors, self.media, parts=['pages'], hold=hold)
        self.addCleanup(first.db.close)
        self.assertEqual(first.run(once=True)['files'], {'pages': 1})
        self.assertEqual(set(self.loaded('S0')), {'source_id', 'target', 'pages'})
        self.assertFalse((self.work / 'loaded' / 'S1.json').exists())
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning'), [(0,)])
        hold.write_text('[]')
        self.assertEqual(first.run(once=True)['files'], {'pages': 1})
        _, result = self.run_loop()
        self.assertEqual(result['files']['records'], 1)
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning'), [(1,)])

    def test_stop_file(self):
        self.give('S0', records('S0'))
        (self.work / 'STOP').touch()
        _, result = self.run_loop()
        self.assertEqual(result['files'], {})
        self.assertFalse((self.work / 'STOP').exists())

    def test_command_and_one_loop_at_a_time(self):
        self.give('S0', records('S0'))
        command = [sys.executable, '-B', str(ROOT / 'kb/ingest_loop.py'), '--db', str(self.db_path), '--work', str(self.work),
                   '--source-list', str(self.list), '--error-log', str(self.errors), '--once']
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.splitlines()[-1])['files']['records'], 1)
        import fcntl
        with open(self.work / 'ingest_loop.lock') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn('another ingest loop', done.stderr)


class MergeLabels(unittest.TestCase):
    index = merge_labels.EntityIndex(
        [dict(entity_id='ex:A', kind='class', iri='http://a', labels=[['Gear', 'en', 'canonical']]),
         dict(entity_id='ex:B', kind='class', labels=[['gear', 'en', 'canonical']])], [('ex:A', 'A  wheel')])

    def merge(self, **more):
        return merge_labels.merge(records('S', entity='ex:N', **more), self.index, 'S')

    def test_equal_label_and_definition(self):
        data, mapping, unclear = self.merge(definition='a wheel', facts=[('ex:N', 'ex:p', 'ex:N')])
        self.assertEqual((mapping, unclear, data['entities']), ({'ex:N': 'ex:A'}, [], []))
        self.assertEqual((data['meanings'][0]['entity_id'], data['facts'][0]['triple']), ('ex:A', ['ex:A', 'ex:p', 'ex:A']))

    def test_equal_label_only(self):
        _, mapping, unclear = self.merge(definition='a tool')
        self.assertEqual((mapping, unclear[0]['case'], unclear[0]['stored_entity_ids']), ({}, 'equal_label', ['ex:A', 'ex:B']))

    def test_equal_iri_and_kind(self):
        _, mapping, unclear = self.merge(label='x', entities=[dict(entity_id='ex:N', kind='concept', iri='http://a')])
        self.assertEqual((mapping, unclear[0]['case']), ({'ex:N': 'ex:A'}, 'different_kind'))
        data, _, unclear = merge_labels.merge(dict(entities=[dict(entity_id='ex:A', kind='concept')]), self.index)
        self.assertEqual((data['entities'][0]['kind'], unclear[0]['case']), ('class', 'different_kind'))

    def test_rewrite_of_a_rule(self):
        given = dict(rule_id='r', body=[['?x', 'ex:N', 'ex:N', 'literal']], head=['?x', 'ex:p', 'ex:N'],
                     negated=[[['ex:N', 'ex:p', '?y']]], exceptions=[dict(negated_predicate='ex:N', description='d')])
        new = merge_labels.rewrite('rules', given, {'ex:N': 'ex:A'})
        self.assertEqual((new['body'], new['head']), ([['?x', 'ex:A', 'ex:N', 'literal']], ['?x', 'ex:p', 'ex:A']))
        self.assertEqual((new['negated'], new['exceptions'][0]['negated_predicate']), ([[['ex:A', 'ex:p', '?y']]], 'ex:A'))


class Export(LoopCase):
    def test_export(self):
        self.give('S0', records('S0'))
        self.run_loop()
        out = self.dir / 'out.jsonl'
        with mock.patch('builtins.print'):
            self.assertEqual(export_entities.main(['--db', str(self.db_path), '--out', str(out)]), 0)
        lines = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertIn(['gear', 'en', 'canonical'], next(x['labels'] for x in lines if x['entity_id'] == 'ex:Gear'))
        self.assertEqual([p.name for p in self.dir.glob('.out*')], [])


if __name__ == '__main__':
    unittest.main()
