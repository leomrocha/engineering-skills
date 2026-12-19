"""Regression cases for evidence retention, typed inference and offline source replay."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))
import annotation_schema
import discovery
import load_sources
import ontology
import owl2rl
import passages
import reasoning
import test_ontology


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'fixture.db'
        self.db.touch()
        self.register = self.root / 'sources.jsonl'
        self.source = self.root / 'paper.txt'
        self.source.write_text('The nominal value is 1.\n')
        self.entry = dict(id='spec', edition='A', path='paper.txt', title='Specification')
        self.register.write_text(json.dumps(self.entry) + '\n')

    def batch(self, name, evidence, **kwargs):
        path = self.root / name
        discovery.prepare_batch(self.register, 'spec', path, evidence=evidence, **kwargs)
        return path

    def connection(self, path=None):
        db = sqlite3.connect(path or self.db)
        db.row_factory = sqlite3.Row
        return db

    def test_derivative_pointer_and_malformed_evidence(self):
        path = self.batch('batch', {})
        self.register.write_text(json.dumps(dict(self.entry, extraction='new.json')))
        self.batch('batch', {})
        self.source.write_text('different bytes')
        with self.assertRaisesRegex(ValueError, 'source_sha256'):
            self.batch('batch', {})
        discovery.import_batch(self.db, path)
        args = ['prepare', '--source-list', str(self.register), '--source-id', 'spec',
                '--out', str(self.root / 'second'), '--evidence-json']
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            discovery.main(args + ['[1]'])
        self.assertFalse((self.root / 'second').exists())
        with redirect_stdout(io.StringIO()):
            discovery.main(args + ['{"review":"page 1"}'])
        data = json.loads((self.root / 'second/discovery-batch.json').read_text())
        self.assertEqual(data['evidence']['review'], 'page 1')

    def test_import_evidence_in_both_orders_and_atomic_conflict(self):
        originals, corrections = [], []
        for i in range(30):
            pages = self.root / f'pages-{i}'
            pages.write_text(''.join(json.dumps(dict(locator=f'row {j}', content=f'row {j}')) + '\n'
                                     for j in range(2 if i < 25 else 1)))
            evidence = {'document_scope': f'volume {i}'} if i < 4 else {}
            if i < 3:
                evidence['archive_members'] = list(range([14, 8, 4][i]))
            originals.append(self.batch(f'base-{i}', evidence, page_records=pages, edition_id=str(i)))
            if i < 11:
                corrections.append(self.batch(f'gap-{i}', {'source_review_gaps': [{'id': f'problem{i}'}]},
                                              edition_id=str(i)))
        for index, order in enumerate((originals + corrections, corrections + originals)):
            target = self.root / f'target-{index}'
            target.touch()
            for batch in order + corrections:
                discovery.import_batch(target, batch)
            with closing(self.connection(target)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 85 + 11)
                for i in range(4):
                    source = discovery.get_discovery(db, 'spec', str(i))
                    self.assertEqual(source['evidence']['document_scope'], f'volume {i}')
                    self.assertEqual(source['text_status'], 'extracted_text')
                    if i < 3:
                        self.assertEqual(len(source['evidence']['archive_members']), [14, 8, 4][i])
                self.assertEqual(len(discovery.search_discoveries(db, {'term': 'problem1', 'edition_id': '1'})[0]), 1)
                bad = self.batch('conflict', {'archive_members': [0]}, edition_id='0')
                with self.assertRaisesRegex(ValueError, 'archive_members'):
                    discovery.import_batch(target, bad)
                self.assertEqual(len(discovery.get_discovery(db, 'spec', '0')['evidence']['archive_members']), 14)

    def test_failed_attempts_and_repeated_gaps(self):
        initial = self.batch('first', {'source_review_gaps': ['missingbox', 'missingbox']})
        with closing(self.connection()) as db:
            legacy = discovery.SCHEMA.read_text()
            start = legacy.index('source_sha256 TEXT CHECK((source_sha256')
            end = legacy.index('  kind TEXT', start)
            db.executescript(legacy[:start] + 'source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),\n' +
                             legacy[end:])
        discovery.import_batch(self.db, initial)
        with closing(self.connection()) as db:
            prior = list(map(tuple, db.execute('SELECT rowid,* FROM discovery_record ORDER BY rowid')))
            db.executescript('CREATE TABLE linked(id TEXT REFERENCES discovery_record ON DELETE CASCADE);'
                             'INSERT INTO linked SELECT discovery_id FROM discovery_record;')
        blocked = self.batch('blocked', {'reason': 'timeout'}, edition_id='failed', discovery_status='failed')
        with self.assertRaisesRegex(ValueError, 'linked references'):
            discovery.import_batch(self.db, blocked)
        with closing(self.connection()) as db:
            self.assertEqual(list(map(tuple, db.execute('SELECT rowid,* FROM discovery_record ORDER BY rowid'))), prior)
            self.assertEqual(db.execute('SELECT count(*) FROM linked').fetchone()[0], len(prior))
            db.execute('DROP TABLE linked')
        for i, reason in enumerate(('timeout', 'refusal', 'timeout')):
            invalid = self.batch(f'attempt-{i}', {'reason': reason}, edition_id='failed', discovery_status='failed')
            discovery.import_batch(self.db, invalid)
        with closing(self.connection()) as db:
            migrated = db.execute('SELECT rowid,* FROM discovery_record WHERE edition_id=? ORDER BY rowid', ('ed:spec',))
            self.assertEqual(list(map(tuple, migrated)), prior)
            self.assertEqual(len(discovery.search_discoveries(db, {'term': 'missingbox'})[0]), 2)
            records = discovery.get_discovery(db, 'spec', 'failed')['records']
            self.assertEqual(len(records), 2)
            for reason in ('timeout', 'refusal'):
                matches = discovery.search_discoveries(db, {'term': reason})[0]
                self.assertEqual(len(matches), 1)
                self.assertIsNone(matches[0]['source_sha256'])
                self.assertEqual(matches[0]['discovery_status'], 'failed')

    def test_acquisition_recovery_and_late_failure(self):
        failed = self.batch('timeout', {'reason': 'timeout'}, discovery_status='failed')
        discovery.import_batch(self.db, failed)
        verified = self.batch('ready', {})
        discovery.import_batch(self.db, verified)
        late = self.batch('late', {'reason': 'refusal'}, discovery_status='failed')
        discovery.import_batch(self.db, late)
        discovery.import_batch(self.db, failed)
        self.source.write_text('different bytes')
        with self.assertRaisesRegex(ValueError, 'another digest'):
            discovery.import_batch(self.db, self.batch('conflict', {}))
        with closing(self.connection()) as db:
            source = discovery.get_discovery(db, 'spec', 'ed:spec')
            self.assertEqual(source['source_sha256'], json.loads((verified / 'discovery-batch.json').read_text())['source_sha256'])
            self.assertEqual(source['discovery_status'], 'ready')
            self.assertEqual(len(source['evidence']['acquisition_attempts']), 2)
            for reason in ('timeout', 'refusal'):
                matches = discovery.search_discoveries(db, {'term': reason})[0]
                self.assertEqual([r['discovery_status'] for r in matches], ['failed'])
                self.assertIsNone(matches[0]['source_sha256'])

    def test_receipt_requires_existing_target_and_explicit_restore(self):
        selection = discovery.prepare_many(self.register, self.root / 'selected')['selection']
        self.assertEqual(discovery.import_many(self.db, selection)['imported'], 1)
        args = self.db, 'spec', 'ed:spec'
        discovery.remove_source(*args, confirm=discovery.remove_source(*args)['preview'])
        for action in ('removed', 'in-place', 'replacement'):
            if action == 'in-place':
                with closing(self.connection()) as db:
                    db.executescript('DELETE FROM discovery_record; DELETE FROM discovery_source;')
            elif action == 'replacement':
                fresh = self.root / 'fresh.db'
                fresh.touch()
                fresh.replace(self.db)
            result = discovery.import_many(self.db, selection)
            self.assertEqual((result['target_missing'], result['attempted']), (1, 0))
            with closing(self.connection()) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM discovery_source').fetchone()[0], 0)
            self.assertEqual(discovery.import_many(self.db, selection, restore_missing=True)['imported'], 1)
            self.assertFalse(discovery.import_many(self.db, selection)['items'])
        with closing(self.connection()) as db:
            db.executescript('DELETE FROM discovery_record;')
        self.assertEqual(discovery.import_many(self.db, selection)['target_missing'], 1)
        self.assertEqual(discovery.import_many(self.db, selection, restore_missing=True)['imported'], 1)
        with closing(self.connection()) as db:
            db.executescript("UPDATE discovery_source SET source_sha256='" + 'a' * 64 + "';")
        invalid = discovery.import_many(self.db, selection, restore_missing=True)
        self.assertEqual((invalid['target_invalid'], invalid['attempted']), (1, 0))

    def test_exact_removal(self):
        for edition in ('first', 'second'):
            discovery.import_batch(self.db, self.batch(edition, {}, edition_id=edition))
        args = self.db, 'spec', 'first'
        token = discovery.remove_source(*args)['preview']
        discovery.import_batch(self.db, self.batch('update', {'source_review_gaps': ['missing']}, edition_id='first'))
        with self.assertRaisesRegex(ValueError, 'stale'):
            discovery.remove_source(*args, confirm=token)
        token = discovery.remove_source(*args)['preview']
        self.assertEqual(discovery.remove_source(*args, confirm=token)['removed'], 2)
        self.assertEqual(discovery.remove_source(*args, confirm=token)['removed'], 0)
        with closing(self.connection()) as db:
            self.assertEqual([r['edition_id'] for r in discovery.search_discoveries(db, {'term': 'Specification'})[0]],
                             ['second'])
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_member_line_locators_and_per_target_import(self):
        entries = []
        for i, data in enumerate((b'# reserved\nunique_identifier = 1\n', b'\x00')):
            path = self.root / f'source{i}.py'
            path.write_bytes(data)
            entries.append(dict(id=f'id{i}', path=path.name, member_path=f'package{i}/module.py',
                                member_sha256=discovery._digest(path)))
        self.register.write_text(''.join(json.dumps(e) + '\n' for e in entries))
        selection = discovery.prepare_many(self.register, self.root / 'selected')['selection']
        for target in (self.db, self.root / 'second.db'):
            target.touch()
            self.assertEqual(discovery.import_many(target, selection)['imported'], 2)
            self.assertEqual(discovery.import_many(target, selection)['attempted'], 0)
            with closing(self.connection(target)) as db:
                self.assertEqual(discovery.get_discovery(db, 'id0')['text_status'], 'extracted_text')
                self.assertEqual(discovery.get_discovery(db, 'id1')['text_status'], 'metadata_only')
                match = discovery.search_discoveries(db, {'term': 'unique_identifier'})[0]
                self.assertEqual(match[0]['locator'], 'package0/module.py:2')

    def test_exact_cross_span_term_counts(self):
        self.source.write_text('# One\n' + 'cognitive architecture\n' * 1001 +
                               '# Two\n' + 'cognitive architecture\n' * 20)
        rows = passages.terms(self.source, 'markdown', 1, None, 'en', max_words=2)
        term = next(row for row in rows if row['term'] == 'cognitive architecture')
        self.assertEqual((term['count'], term['spans']), (1021, 2))

    def test_public_locator_projection(self):
        evidence = dict(source_id='manual', passage_id='psg:manual:1', physical_pdf_page=8, printed_page=7,
                        docling_text='#/texts/3', cited_reference_as_printed='(Ref 2)', cited_reference_resolved=False)
        self.assertEqual(annotation_schema.public_annotations({'source_evidence': evidence, 'private': 'x'}),
                         {'source_evidence': evidence, 'schema_version': 1})
        for bad in (dict(evidence, private='x'), dict(evidence, physical_pdf_page=False)):
            self.assertFalse(annotation_schema.public_annotations({'source_evidence': bad}))

    def test_cardinality_must_use_the_required_datatype(self):
        tested = []
        for name, asserted, expected in test_ontology.RULE_CASES:
            if not name.startswith('cls-max'):
                continue
            tested.append(name)
            with closing(test_ontology.new_db()) as db:
                assertions = test_ontology.facts(*asserted)
                assertions[0]['datatype'] = 'xsd:string'
                ontology.load(db, dict(facts=assertions))
                reasoning.reason(db, test_ontology.AS_OF)
                self.assertIsNone(test_ontology.derived(db, *expected))
        self.assertEqual(len(tested), 6)
        self.assertEqual(set(owl2rl.DATATYPE_COVERAGE), {'dt-type1', 'dt-type2', 'dt-eq', 'dt-diff', 'dt-not-type'})
        for name, record in owl2rl.DATATYPE_COVERAGE.items():
            self.assertFalse(record['supported'])
            self.assertIn('Table 8', record['locator'])
            self.assertIn(name, record['locator'])
        self.assertIn('W3C-OWL2-RL-T8', [r['id'] for r in owl2rl.source_seed()['evidence']])

    def test_candidate_context_round_trip(self):
        with closing(test_ontology.new_db()) as db:
            citation = 'psg:TEST-OD101-S3'
            ontology.load(db, dict(
                entities=[dict(entity_id=k, kind='class') for k in ('ex:A', 'ex:B')],
                meanings=[dict(meaning_id=k, entity_id='ex:' + k, domain_id='general',
                               authority='domain_passage', definition=k, passage_id=citation) for k in 'AB'],
                forms=[dict(meaning_id=k, written_form='term', language='en', form_type='canonical',
                            passage_id=citation) for k in 'AB']))
            occurrences = [dict(passage_id=citation, start_offset=i, end_offset=i+4, method='pattern',
                                language='en', written_form='term', candidate_meaning_ids=ids)
                           for i, ids in enumerate([['A'], ['A', 'B'], []])]
            for _ in range(2):
                ontology.load(db, {'occurrences': occurrences})
            self.assertEqual(ontology.closure(db)['pending_context']['count'], 1)
            _, exported = ontology.export_records(db)
            self.assertEqual({row['start_offset']: row['candidate_meaning_ids'] for row in exported['occurrences']},
                             {0: ['A'], 1: ['A', 'B'], 2: []})
            self.assertFalse(any(row.get('meaning_id') for row in exported['occurrences']))
            ontology.load(db, dict(occurrences=[dict(occurrences[0], meaning_id='A')]))
            self.assertEqual(ontology.closure(db)['pending_context']['count'], 0)

    def test_review_withdrawal_form_change_and_migration(self):
        import test_ontology_iteration4
        with closing(test_ontology_iteration4.old_layer()[0]) as db:
            oid = db.execute('SELECT occurrence_id FROM src_entity_occurrence WHERE start_offset=1').fetchone()[0]
            ontology.insert_legacy(db, 'src_occurrence_review', (oid, '[]', 'unresolved', 'Needs review'))
            ontology.create(db)
            history = db.execute("SELECT record FROM hist_record_withdrawal WHERE table_name='src_occurrence_review'").fetchall()
            self.assertEqual([json.loads(r[0])['reason'] for r in history], ['Needs review'])
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

        with closing(test_ontology.new_db()) as db:
            citation = 'psg:TEST-OD101-S3'
            form = dict(written_form='term', language='en')
            ontology.load(db, dict(
                entities=[dict(entity_id='ex:' + k, kind='class') for k in 'AB'],
                meanings=[dict(meaning_id=k, entity_id='ex:' + k, domain_id='general',
                               authority='domain_passage', definition=k, passage_id=citation) for k in 'AB'],
                forms=[dict(form, meaning_id=k, form_type='canonical', passage_id=citation) for k in 'AB'],
                occurrences=[dict(form, passage_id=citation, start_offset=i, end_offset=i+4, method='pattern',
                                  candidate_meaning_ids=ids, review_reason='Needs qualified review')
                             for i, ids in enumerate([['A'], ['A', 'B']])]))
            ontology.withdraw(db, dict(reason='direct', occurrences=[dict(form, passage_id=citation, start_offset=0)]))
            ontology.withdraw(db, dict(reason='change', forms=[dict(form, meaning_id='A')]))
            records, exported = ontology.export_records(db)
            self.assertEqual(exported['occurrences'][0]['candidate_meaning_ids'], ['B'])
            with closing(test_ontology.new_db()) as other:
                ontology.load(other, records)
                ontology.load(other, exported)
                self.assertEqual(ontology.closure(other)['pending_context']['count'], 1)
            ontology.withdraw(db, dict(reason='all', forms=[dict(form, meaning_id='B', all_occurrences=True)]))
            history = {k: json.loads(v) for k, v in db.execute(
                "SELECT reason,record FROM hist_record_withdrawal WHERE table_name='src_occurrence_review'")}
            for reason, candidates, state in [('direct', ['A'], 'pending_context'), ('change', ['A', 'B'], 'ambiguous'),
                                              ('all', ['B'], 'pending_context')]:
                self.assertEqual(json.loads(history[reason]['candidate_meaning_ids']), candidates)
                self.assertEqual(history[reason]['review_state'], state)
                self.assertEqual(history[reason]['reason'], 'Needs qualified review')

    def test_source_batch_targets_keep_rights_gaps_and_facts(self):
        batch = self.root / 'source-batch'
        self.register.write_text(json.dumps(dict(self.entry, licence='notice paragraph 2', language='en')))
        load_sources.prepare_batch(self.register, 'spec', batch, 'revA')
        review = json.loads((batch / 'review.json').read_text())
        review['evidence_gaps'] = [dict(gap_id='missing', source_locator=f'page {i}', finding='lost header')
                                   for i in [3, 5]]
        (batch / 'review.json').write_text(json.dumps(review))
        (batch / 'records.json').write_text(json.dumps(dict(facts=[
            dict(triple=['ex:item', 'ex:reported', 'value'], object_kind='literal', passage_id='psg:spec:0001')])))
        load_sources.mark_batch_ready(batch)
        targets = [self.root / f'candidate{i}.db' for i in range(2)]
        for target in targets:
            ontology.open_db(target, 'init').close()
        keys = []
        for target in targets + targets:
            result = load_sources.import_batch(batch, target, 'revA')
            keys.append(result['import_target'])
            with closing(self.connection(target)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM kb_fact WHERE subject='ex:item'").fetchone()[0], 1)
                self.assertEqual(db.execute('SELECT count(*) FROM src_review_gap').fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT json_extract(rights_json,'$.licence') FROM src_edition_evidence")
                                 .fetchone()[0], 'notice paragraph 2')
        self.assertEqual(keys[:2], keys[2:])
        self.assertNotEqual(keys[0], keys[1])
        with closing(ontology.open_db(targets[0])) as db:
            gap = db.execute("SELECT gap_key FROM src_review_gap WHERE locator='page 3'").fetchone()[0]
            ontology.load(db, dict(gap_resolutions=[dict(gap_key=gap, resolution='verified on original page 3')]))
            self.assertEqual(db.execute('SELECT locator FROM src_review_gap WHERE resolution IS NULL').fetchall(),
                             [('page 5',)])

        self.assertEqual(load_sources.import_batch(batch, targets[0], 'revA')['status'], 'complete')

    def test_source_receipt_detects_changes_before_replay(self):
        import build
        from unittest.mock import patch
        batch = self.root / 'replay'
        load_sources.prepare_batch(self.register, 'spec', batch, 'revA')
        fact = dict(triple=['ex:item', 'ex:reported', 'value'], object_kind='literal', passage_id='psg:spec:0001')
        (batch / 'records.json').write_text(json.dumps(dict(facts=[fact])))
        media = dict(provider='url', record_id='picture', revision='1',
                     canonical_uri='https://example.test/figure', media_type='image',
                     mime_type='image/png', title='Figure', observed_at='2026-12-17T00:00:00Z',
                     passage_id=fact['passage_id'],
                     segments=[dict(segment_type='figure', page_number=1, text='Plan')])
        (batch / 'media.jsonl').write_text(json.dumps(media))
        load_sources.mark_batch_ready(batch)
        target, independent = self.root / 'first.db', self.root / 'second.db'
        for path in (target, independent):
            ontology.open_db(path, 'init').close()
        args = batch, target, 'revA'
        with patch.object(ontology, 'load', side_effect=RuntimeError('interrupt')):
            with self.assertRaisesRegex(RuntimeError, 'interrupt'):
                load_sources.import_batch(*args)
        with closing(self.connection(target)) as db:
            db.executescript('DELETE FROM src_source_passage;')
        with self.assertRaisesRegex(ValueError, 'target_missing: source-loaded'):
            load_sources.import_batch(*args)
        with patch('media_reference.add_reference', side_effect=RuntimeError('media interrupt')):
            with self.assertRaisesRegex(RuntimeError, 'media interrupt'):
                load_sources.import_batch(*args, restore_missing=True)
        with closing(self.connection(target)) as db:
            db.executescript("DELETE FROM kb_fact WHERE subject='ex:item';")
        with self.assertRaisesRegex(ValueError, 'target_missing: records-loaded'):
            load_sources.import_batch(*args)
        load_sources.import_batch(*args, restore_missing=True)
        load_sources.import_batch(batch, independent, 'revA')
        cmd = ['import-batch', '--batch', str(batch), '--db', str(target), '--kb-revision', 'revA']
        with closing(self.connection(target)) as db:
            db.executescript("UPDATE kb_fact SET object='changed' WHERE subject='ex:item';")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(build.main(cmd + ['--restore-missing']), 2)
                self.assertIn('target_invalid', errors.getvalue())
            self.assertEqual(db.execute("SELECT object FROM kb_fact WHERE subject='ex:item'").fetchone()[0], 'changed')
            db.executescript("DELETE FROM kb_fact WHERE subject='ex:item';")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(build.main(cmd), 2)
                self.assertIn('target_missing', errors.getvalue())
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE subject='ex:item'").fetchone()[0], 0)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(cmd + ['--restore-missing']), 0)
            for table in ('media_segment', 'media_reference'):
                db.executescript('PRAGMA foreign_keys=ON; DELETE FROM ' + table + ';')
                with self.assertRaisesRegex(ValueError, 'target_missing.*' + table):
                    load_sources.import_batch(*args)
                load_sources.import_batch(*args, restore_missing=True)
                self.assertEqual(db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 1)
        fresh = self.root / 'rebuilt.db'
        ontology.open_db(fresh, 'init').close()
        fresh.replace(target)
        with self.assertRaisesRegex(ValueError, 'target_missing'):
            load_sources.import_batch(*args)
        with closing(self.connection(target)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)
        self.assertEqual(load_sources.import_batch(batch, independent, 'revA')['status'], 'complete')
        self.assertEqual(load_sources.import_batch(*args, restore_missing=True)['status'], 'complete')
        with patch.object(load_sources, 'load', side_effect=AssertionError('unexpected source rewrite')):
            self.assertEqual(load_sources.import_batch(*args)['status'], 'complete')

    def test_reviewed_alias_keeps_original_spelling(self):
        pages = self.root / 'pages.jsonl'
        alias = dict(written='I CARUS', equivalent='ICARUS', start=0, review='visual check at page 2')
        first = dict(content='I CARUS in the diagram.', locator='page 2', evidence={'reviewed_aliases': [alias]})
        second = dict(content='I CARUS in a different context.', locator='page 3')
        pages.write_text(json.dumps(dict(first, evidence={})) + '\n' + json.dumps(second))
        original = self.batch('unreviewed', {}, page_records=pages)
        discovery.import_batch(self.db, original)
        pages.write_text(json.dumps(first) + '\n' + json.dumps(second))
        discovery.import_batch(self.db, self.batch('reviewed', {}, page_records=pages))
        discovery.import_batch(self.db, original)
        with closing(self.connection()) as db:
            rows = discovery.search_discoveries(db, {'term': 'icarus'})[0]
            self.assertEqual([r['locator'] for r in rows], ['page 2'])
            self.assertEqual(rows[0]['excerpt'], first['content'])
            self.assertEqual(rows[0]['evidence']['reviewed_aliases'], [alias])
        alias['start'] = 1
        pages.write_text(json.dumps(first))
        with self.assertRaisesRegex(ValueError, 'original text'):
            self.batch('invalid', {}, page_records=pages)

    def test_multilingual_names_and_explicit_length_bound(self):
        self.source.write_text('# Span\n' + 'logic for discrete event control\n' * 3)
        def candidates(size):
            return {r['term'] for r in passages.terms(self.source, 'markdown', 1, None, 'en', max_words=size)}
        self.assertIn('logic for discrete event control', candidates(5))
        self.assertNotIn('logic for discrete event control', candidates(4))
        self.assertIn('discrete event', candidates(4))
        with self.assertRaisesRegex(ValueError, 'max_words'):
            candidates(33)
        self.assertEqual(len(passages._japanese_grams('建築 ' * 1021)['建築']['offsets']), 1021)
