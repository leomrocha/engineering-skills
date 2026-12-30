"""Statistics of invented knowledge bases: counts, store states, read-only behavior, comparison and public projection."""
from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

import checks
import kb_stats
import kb_stats_readers as readers
import search_index
import vector_index

DAY = '2026-06-01'
SHA = {name: hashlib.sha256(name.encode()).hexdigest() for name in ('one', 'two', 'text a', 'text b')}


def execute(path, *statements):
    with closing(sqlite3.connect(path)) as db:
        for statement in statements:
            db.execute(statement) if isinstance(statement, str) else db.execute(*statement)
        db.commit()


def empty_store(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        for name in ('schema', 'ontology', 'discovery', 'media_reference'):
            db.executescript((ROOT / 'kb' / f'{name}.sql').read_text(encoding='utf-8'))
        db.commit()
    return path


def filled_store(path):
    """Two works, one with two editions; three languages; one duplicate passage text; one ended fact."""
    empty_store(path)
    execute(
        path,
        "INSERT INTO source_document(document_id,issuer,title) VALUES('d1','Office','Pump guide'),('d2','Works','Valve')",
        "INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES"
        "('e1','d1','1','guide','https://example.org/1'),('e2','d1','2','guide','https://example.org/2'),"
        "('e3','d2','1','standard','')",
        "INSERT INTO document_section(section_id,edition_id,locator) VALUES('s1','e1','p1'),('s2','e2','p1'),('s3','e3','p1')",
        ("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary,span_sha256) VALUES"
         "('p1','s1',0,'l1','A pump.',?),('p2','s2',0,'l1',NULL,?),('p3','s3',0,'','Valve.',?)",
         (SHA['text a'], SHA['text a'], SHA['text b'])),
        ("INSERT INTO src_edition_evidence(edition_id,source_sha256,registration_sha256,language,rights_json,acquisition_json)"
         " VALUES('e1',?,?,'en','{\"licence\":\"open\"}','{}'),('e2',?,?,'fr','{}','{}')",
         (SHA['one'], SHA['two'], SHA['one'], SHA['two'])),
        "INSERT INTO kb_domain(domain_id,label) VALUES('dom','Machines')",
        "INSERT INTO kb_entity(entity_id,kind) VALUES('x:pump','class'),('x:valve','concept'),('x:feeds','object_property'),"
        "('x:bare','class')",
        "INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES"
        "('m1','x:pump','dom','Moves fluid.','domain_passage','p1'),('m2','x:valve','dom','','domain_passage','p2'),"
        "('m3','x:feeds','dom','Gives fluid.','domain_passage','p1')",
        "INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES('f1','Pump','en','pump'),"
        "('f2','pump','en','pump'),('f3','pompe','fr','pompe'),('f4','مضخة','ar','مضخة')",
        "INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES('m1','f1','canonical'),('m1','f2','variant'),"
        "('m1','f3','synonym'),('m1','f4','synonym')",
        "INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest,derived,inconsistencies) VALUES('r1','2026-01-01','x',1,2)",
        "INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,body_sql,passage_id) VALUES"
        "('u1',1,'kb','c','a','SELECT 1','p1'),('u1',2,'kb','c','a','SELECT 1','p1')",
        "INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id,valid_until) VALUES"
        "('k1','x:pump','x:feeds','x:valve','asserted','p1',NULL),('k2','x:valve','x:feeds','x:pump','asserted','p2','2026-02-01')",
        "INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,run_id) VALUES"
        "('k3','x:pump','x:feeds','x:pump','derived','r1'),('k4','x:none','x:feeds','x:pump','derived','r1')",
        "INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES('k3','u1',2,'r1',1)",
        "INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES('k3',0,'k1'),('k3',1,'k2')")
    return path


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        cache = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.folder / 'cache')})
        cache.start()
        self.addCleanup(cache.stop)
        os.environ.pop('ENGINEERING_SKILLS_BINDING', None)
        self.assertEqual(readers.local_models.cache_folder(), self.folder / 'cache' / 'engineering-skills')

    def one(self, path, **options):
        options.setdefault('mode', 'exact')
        result = kb_stats.collect(paths=[path], as_of=DAY, **options)
        row = result['collections'][0]
        return result['stores'].get(row['store']), row

    def value(self, store, name):
        record = store['metrics'][name]
        return {row['key']: row['value'] for row in record['rows']} if 'rows' in record else record['value']


class Counts(Case):
    def test_validity_needs_a_date_but_independent_counts_continue(self):
        path = filled_store(self.folder / 'undated.sqlite3')
        result = kb_stats.collect(paths=[path], mode='exact')
        self.assertIsNone(result['as_of'])
        self.assertIn('NO_DATE_IN_QUESTION', kb_stats.markdown(result))
        metrics = next(iter(result['stores'].values()))['metrics']
        for name in ('facts_by_validity', 'stale_facts'):
            self.assertEqual(metrics[name]['reason'], 'no_date_in_question')
            self.assertIsNone(metrics[name]['value'])
        for name, count in (('facts', 4), ('documents', 2), ('editions', 3)):
            self.assertEqual(metrics[name]['value'], count)
        for day in ('2024-02-29', DAY, '2030-01-01'):
            dated = kb_stats.collect(paths=[path], mode='exact', as_of=day)
            self.assertEqual(dated['as_of'], day)
            self.assertEqual(next(iter(dated['stores'].values()))['metrics']['stale_facts']['status'], 'exact')
        for bad in ('', '2025-02-29', 'no date'):
            with self.assertRaises(ValueError):
                kb_stats.collect(paths=[path], mode='exact', as_of=bad)

    def test_known_store(self):
        store, row = self.one(filled_store(self.folder / 'a.sqlite3'))
        self.assertEqual((row['state'], store['consistent'], store['schema_state']), ('complete', True, 'knowledge_base'))
        expected = dict(
            documents=2, editions=3, documents_with_several_editions=1, passages=3, original_digests=1,
            editions_with_original_digest=2, originals_of_several_editions=1, editions_with_rights=1, editions_with_url=2,
            entities=4, concepts=3, meanings=3, definitions=2, lexical_forms=4, terms=3, aliases=3, facts=4, relations=4,
            relation_types=1, rules=2, rule_identities=1, proofs=1, proof_links=2, stale_facts=1, facts_with_evidence=3,
            unsupported_facts=1, passages_without_locator=1, duplicate_passages=1, entities_without_meaning=1,
            facts_with_unknown_subject=1, run_inconsistencies=2, cited_passages=2, cited_passages_without_summary=1,
            contradicting_statements=0)
        self.assertEqual({name: self.value(store, name) for name in expected}, expected)
        self.assertEqual(self.value(store, 'editions_by_language'), {'en': 1, 'fr': 1})
        self.assertEqual(self.value(store, 'forms_by_language'), {'en': 2, 'fr': 1, 'ar': 1})
        self.assertEqual(self.value(store, 'facts_by_validity'), {'current': 3, 'ended': 1})
        self.assertEqual(self.value(store, 'orphan_references'), {})
        self.assertEqual(store['ratios']['fact_evidence_coverage']['value'], 0.75)

    def test_without_a_date_the_result_counts_the_recorded_dates_only(self):
        path = filled_store(self.folder / 'a.sqlite3')
        execute(path, "UPDATE kb_fact SET valid_from='2025-01-01' WHERE fact_id IN ('k1','k2')")
        result = kb_stats.collect(paths=[path], mode='exact')
        store = result['stores']['store-1']
        self.assertEqual((result['as_of'], result['state']), (None, 'complete'))
        dates = {'facts_with_start_date': 2, 'facts_with_end_date': 1, 'facts_without_dates': 2}
        self.assertEqual({name: self.value(store, name) for name in dates}, dates)
        for name in ('facts_by_validity', 'stale_facts'):
            self.assertEqual({key: store['metrics'][name][key] for key in ('value', 'status', 'reason')},
                             {'value': None, 'status': 'unavailable', 'reason': 'no_date_in_question'})
        text = kb_stats.markdown(result)
        self.assertIn('As-of date: none.', text)
        self.assertIn('The request gives no date, so the result counts no valid, future or ended facts. path-1: 2 facts have a '
                      'start date, 1 have an end date, 2 have no date.', text)
        self.assertIn('Unavailable, the request gives no date (--as-of), and this count needs one: facts_by_validity, stale_facts.', text)
        dated = kb_stats.collect(paths=[path], mode='exact', as_of=DAY)
        self.assertEqual({name: self.value(dated['stores']['store-1'], name) for name in dates}, dates)
        self.assertNotIn('The request gives no date', kb_stats.markdown(dated))
        self.assertIn('The as-of dates differ (none and 2026-06-01)', kb_stats.markdown(kb_stats.compare(result, dated)))
        self.assertIn('these counts belong to --mode exact', kb_stats.markdown(kb_stats.collect(paths=[path])))
        with self.assertRaises(ValueError):
            kb_stats.collect(paths=[path], as_of='')

    def test_every_count_has_its_definition_and_state(self):
        store, _ = self.one(filled_store(self.folder / 'a.sqlite3'))
        definitions = readers.definitions()
        self.assertEqual(store['metrics'].keys(), definitions.keys())
        for name, record in store['metrics'].items():
            self.assertIn(record['status'], ('exact', 'approximate', 'unavailable'))
            if record['status'] == 'unavailable':
                self.assertIn(record['reason'], readers.REASONS, name)
                self.assertIsNone(record['value'])
            else:
                self.assertTrue(record['revision'], name)
                for field in ('definition', 'relation', 'distinct_key'):
                    self.assertTrue(definitions[name][field], (name, field))

    def test_empty_store_gives_zero_and_null_ratios(self):
        store, row = self.one(empty_store(self.folder / 'a.sqlite3'))
        self.assertEqual((row['state'], self.value(store, 'facts'), self.value(store, 'entities_by_kind')), ('complete', 0, {}))
        self.assertIsNone(store['ratios']['fact_evidence_coverage']['value'])
        self.assertEqual(store['metrics']['run_inconsistencies']['reason'], 'no_record')
        self.assertEqual(store['ratios']['fact_evidence_coverage']['reason'], 'the denominator is 0')

    def test_orphans_and_duplicate_statements(self):
        path = filled_store(self.folder / 'a.sqlite3')
        execute(path, "INSERT INTO document_section(section_id,edition_id,locator) VALUES('s9','absent','p')",
                "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
                "acquisition) VALUES('t1','s1','requirement','Check it.','','','active',''),"
                "('t2','s2','requirement','Check it.','','','active',''),('t3','s2','definition','A pump.','','','active','')",
                "INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('t1','contradicts','t3','')")
        store, _ = self.one(path)
        self.assertEqual(self.value(store, 'orphan_references'), {'document_section': 1})
        self.assertEqual((self.value(store, 'duplicate_statements'), self.value(store, 'contradicting_statements')), (1, 1))
        self.assertEqual(self.value(store, 'statements_by_kind'), {'requirement': 2, 'definition': 1})

    def test_fast_mode_counts_rows_and_names_the_rest(self):
        store, row = self.one(filled_store(self.folder / 'a.sqlite3'), mode='fast')
        self.assertEqual((row['state'], self.value(store, 'facts')), ('complete', 4))
        self.assertEqual(store['metrics']['aliases']['reason'], 'needs_exact')
        with patch.object(readers, 'APPROXIMATE_BYTES', 0):
            store, _ = self.one(self.folder / 'a.sqlite3', mode='fast')
        self.assertEqual((store['metrics']['facts']['status'], self.value(store, 'facts')), ('approximate', 4))

    def test_no_group_is_dropped(self):
        path = filled_store(self.folder / 'a.sqlite3')
        with closing(sqlite3.connect(path)) as db:
            db.executemany("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,?,?)",
                           [(f'n{number}', f'w{number}', f'x-{number}', 'w') for number in range(1500)])
            db.commit()
        store, _ = self.one(path)
        self.assertEqual(len(self.value(store, 'forms_by_language')), 1503)


class Indexes(Case):
    def vectors(self, path, sizes=(2,), leave_out=0, key='small@1', name=None):
        """A vector file with the layout of vector_index and invented values."""
        target = vector_index.index_path(path, key if name else None)
        with closing(sqlite3.connect(path)) as source, closing(vector_index.open_index(target)) as db:
            token = search_index._source_token(source)
            parts = [('fact', 'k1', 0, 0, b'a'), ('fact', 'k1', 0, 1, b'b'), ('fact', 'k2', 0, 0, b'a'),
                     ('passage', 'p1', 0, 0, b'c')]
            db.executemany('INSERT INTO record_part VALUES(?,?,?,?,?)', parts)
            for size in sizes:
                db.executemany("INSERT INTO embedding VALUES(?,?,?,'float16',?)",
                               [(key, size, digest, bytes(2 * size)) for digest in (b'a', b'b', b'c')[leave_out:]])
                db.execute('INSERT INTO vector_state VALUES(?,?)', (f'ready:{key}:{size}', token))
            if name:
                db.execute('INSERT INTO vector_state VALUES(?,?)', (f'definition_text:{key}', json.dumps(dict(name=name))))
            db.commit()

    def test_absent_then_ready_then_stale_word_index(self):
        path = filled_store(self.folder / 'a.sqlite3')
        store, _ = self.one(path)
        self.assertEqual([store['indexes'][name]['state'] for name in ('word', 'vector')], ['missing', 'missing'])
        self.assertEqual(store['metrics']['word_index_records']['reason'], 'no_index')
        search_index.build_index(path)
        store, _ = self.one(path)
        self.assertEqual(store['indexes']['word']['state'], 'ready')
        self.assertEqual(self.value(store, 'word_index_records'), {'fact': 4, 'passage': 3})
        self.assertEqual(store['ratios']['word_index_coverage']['value'], 1)
        execute(path, "INSERT INTO kb_domain(domain_id,label) VALUES('more','More')")
        store, row = self.one(path)
        self.assertEqual((store['indexes']['word']['state'], row['state']), ('stale', 'complete'))

    def test_embeddings_and_parts_are_no_passages(self):
        path = filled_store(self.folder / 'a.sqlite3')
        self.vectors(path, sizes=(2, 4))
        store, _ = self.one(path)
        self.assertEqual(store['indexes']['vector']['state'], 'ready')
        self.assertEqual(self.value(store, 'embeddings'), {'small@1:2': 3, 'small@1:4': 3})
        self.assertEqual((self.value(store, 'vector_parts'), self.value(store, 'vector_records')),
                         ({'fact': 3, 'passage': 1}, {'fact': 2, 'passage': 1}))
        self.assertEqual((self.value(store, 'vector_texts'), self.value(store, 'passages')), (3, 3))
        self.assertEqual(self.value(store, 'embedding_bytes'), {'small@1:2': 12, 'small@1:4': 24})

    def test_missing_embedding_and_damaged_index(self):
        path = filled_store(self.folder / 'a.sqlite3')
        self.vectors(path, leave_out=1)
        store, _ = self.one(path)
        self.assertEqual(self.value(store, 'missing_embeddings'), {'small@1:2': 1})
        vector_index.index_path(path).write_bytes(b'damaged')
        store, row = self.one(path)
        self.assertEqual((store['indexes']['vector']['state'], store['indexes']['vector']['reason']),
                         ('unavailable', 'not_a_database'))
        self.assertEqual((row['state'], self.value(store, 'facts')), ('complete', 4))

    def test_leftover_files_names_each_file_of_an_unknown_database(self):
        cache = Path(os.environ['XDG_CACHE_HOME']) / 'engineering-skills'
        for name in ('kb-checks/' + 'a' * 24 + '.json', 'kb-search/' + 'b' * 24 + '.sqlite3', 'models/m.sqlite3'):
            (cache / name).parent.mkdir(parents=True, exist_ok=True)
            (cache / name).write_bytes(b'xy')
        found = {(row['folder'], row['path'].name[:24], row['bytes']) for row in kb_stats.leftover_files({'b' * 24})}
        self.assertIn(('kb-checks', 'a' * 24, 2), found)
        self.assertFalse([row for row in found if row[0] == 'models' or row[1] == 'b' * 24])

    def test_a_link_counts_with_the_bytes_of_its_target(self):
        folder = Path(os.environ['XDG_CACHE_HOME']) / 'engineering-skills/kb-search'
        folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / 'index.bin'
        target.write_bytes(b'i' * 40)
        before = kb_stats.index_leftovers([])['kb-search']
        link, broken = folder / ('c' * 24 + '.sqlite3'), folder / ('d' * 24 + '.sqlite3')
        link.symlink_to(target)
        broken.symlink_to(self.folder / 'absent')
        self.addCleanup(link.unlink)
        self.addCleanup(broken.unlink)
        self.assertEqual(kb_stats.index_leftovers([])['kb-search'], dict(files=before['files'] + 1, bytes=before['bytes'] + 40))

    def test_index_of_no_store_is_a_leftover(self):
        path = filled_store(self.folder / 'a.sqlite3')
        search_index.build_index(path)
        other = filled_store(self.folder / 'b.sqlite3')
        result = kb_stats.collect(paths=[other], as_of=DAY)
        self.assertEqual(result['index_leftovers']['kb-search']['files'], 1)

    def test_each_index_name_of_a_store_belongs_to_the_store(self):
        path = filled_store(self.folder / 'a.sqlite3')
        name = readers.local_models.vector_index_path(path)
        name.parent.mkdir(parents=True)
        for suffix in ('', '-' + 'a' * 32, '-rules', '-' + 'a' * 32 + '-rules'):
            (name.parent / f'{name.stem}{suffix}.sqlite3').write_bytes(b'')
        leftovers = lambda: kb_stats.collect(paths=[path], as_of=DAY)['index_leftovers']['kb-vectors']['files']
        self.assertEqual(leftovers(), 0)
        (name.parent / ('f' * 24 + '-' + 'a' * 32 + '.sqlite3')).write_bytes(b'')
        self.assertEqual(leftovers(), 1)

    def test_the_vector_file_of_a_choice_and_a_faulty_choice(self):
        path = filled_store(self.folder / 'a.sqlite3')
        self.vectors(path)
        (self.folder / 'kb.json').write_text('{"vectors": "own.json"}')
        store, _ = self.one(path)
        self.assertEqual((store['indexes']['vector']['state'], store['indexes']['vector']['reason']),
                         ('unavailable', 'vector_definition'))
        self.assertIn('kb.json', readers.REASONS['vector_definition'])
        self.assertTrue(kb_stats.markdown(kb_stats.collect(paths=[path], as_of=DAY, mode='exact')))
        files = [dict(path=name, bytes=1, sha256='a' * 64) for name in ('config.json', 'tokenizer.json', 'model.safetensors')]
        (self.folder / 'own.json').write_text(json.dumps(dict(
            version=1, name='invented', repository='example-org/invented', commit='1' * 40, license='Example-1.0',
            languages='English', type='transformer', pooling='cls', max_tokens=64, query_prefix='', passage_prefix='',
            sizes=[2], size=2, full_size=None, files=files)))
        store, _ = self.one(path)
        self.assertEqual(store['indexes']['vector']['state'], 'missing')
        record = readers.local_models.vector_model(readers.local_models.settings(), path)
        self.vectors(path, key=record['key'], name='invented')
        store, _ = self.one(path)
        self.assertEqual(store['indexes']['vector']['sets'],
                         [dict(model='invented', model_revision=record['key'], size=2, state='ready')])
        self.assertEqual(self.value(store, 'embeddings'), {f"{record['key']}:2": 3})
        (self.folder / 'kb.json').unlink()
        self.assertEqual(self.one(path)[0]['indexes']['vector']['sets'],
                         [dict(model='small', model_revision='1', size=2, state='ready')])


class States(Case):
    def test_failed_stores_leave_the_others_complete(self):
        good = filled_store(self.folder / 'good.sqlite3')
        (self.folder / 'text.sqlite3').write_text('no database ' * 20, encoding='utf-8')
        (self.folder / 'empty.sqlite3').write_bytes(b'')
        closed = filled_store(self.folder / 'closed.sqlite3')
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o600)
        (self.folder / 'folder.sqlite3').mkdir()
        names = ('text', 'empty', 'closed', 'absent', 'folder', 'good')
        result = kb_stats.collect(paths=[self.folder / f'{name}.sqlite3' for name in names], as_of=DAY, mode='exact')
        reasons = [row['reason'] for row in result['collections']]
        expected = ['not_a_database', 'empty_file', 'unreadable', 'missing', 'not_regular', None]
        if os.getuid() == 0:
            reasons[2] = expected[2]
        self.assertEqual(reasons, expected)
        self.assertEqual((result['state'], result['collections'][-1]['state']), ('partial', 'complete'))
        self.assertEqual(result['totals']['complete_stores'], 1)
        self.assertTrue(kb_stats.markdown(result))
        self.assertTrue(good.exists())

    def test_unknown_schema_gives_generic_counts_only(self):
        path = self.folder / 'other.sqlite3'
        execute(path, 'CREATE TABLE "odd ""name"(a,b)', 'INSERT INTO "odd ""name" VALUES(1,2)')
        store, row = self.one(path)
        self.assertEqual((row['state'], row['reason'], store['schema_state']), ('partial', 'unknown_schema', 'unknown'))
        self.assertEqual(self.value(store, 'table_rows'), {'odd "name': 1})
        self.assertEqual((store['metrics']['facts']['value'], store['metrics']['facts']['reason']), (None, 'unknown_schema'))

    def test_earlier_table_names_and_absent_columns(self):
        path = self.folder / 'old.sqlite3'
        execute(path, 'CREATE TABLE source_document(document_id TEXT PRIMARY KEY,title TEXT)',
                "INSERT INTO source_document VALUES('d','T')", 'CREATE TABLE entity(entity_id TEXT PRIMARY KEY,kind TEXT)',
                "INSERT INTO entity VALUES('a','class'),('b','individual')")
        store, row = self.one(path)
        self.assertEqual((row['state'], store['schema_state']), ('complete', 'earlier_schema'))
        self.assertTrue(store['layers_error'])
        self.assertEqual((self.value(store, 'entities'), self.value(store, 'concepts')), (2, 1))
        self.assertEqual(store['metrics']['issuers']['reason'], 'no_relation')
        self.assertEqual(store['metrics']['facts']['reason'], 'no_relation')

    def test_locked_store_then_recovery(self):
        path, other = filled_store(self.folder / 'a.sqlite3'), filled_store(self.folder / 'b.sqlite3')
        with closing(sqlite3.connect(path)) as writer, patch.object(readers, 'BUSY_SECONDS', 0.05):
            writer.execute('BEGIN EXCLUSIVE')
            script = ('import json,sys;sys.path[:0]=sys.argv[1:3];import kb_stats,kb_stats_readers as r;r.BUSY_SECONDS=0.05;'
                      'print(json.dumps(kb_stats.collect(paths=sys.argv[3:],mode="exact")))')
            done = subprocess.run([sys.executable, '-B', '-c', script, str(ROOT), str(ROOT / 'kb'), str(path), str(other)],
                                  capture_output=True, text=True, timeout=60)
            result = json.loads(done.stdout)
            writer.rollback()
        first, second = result['collections']
        self.assertEqual((first['state'], first['reason'], second['state']), ('partial', 'locked', 'complete'))
        locked = result['stores'][first['store']]
        self.assertEqual((locked['metrics']['main_bytes']['value'], locked['metrics']['facts']['reason']),
                         (path.stat().st_size, 'locked'))
        self.assertEqual(self.one(path)[1]['state'], 'complete')

    def change_during(self, path, times):
        """Change the store after one count, for the given number of observations."""
        real, seen = readers.read_metric, []

        def read(reader, item, mode, approximate):
            record = real(reader, item, mode, approximate)
            if item.id == 'facts' and len(seen) < times:
                seen.append(1)
                execute(path, f"INSERT INTO kb_domain(domain_id,label) VALUES('n{len(seen)}','n')")
            return record
        return patch.object(readers, 'read_metric', read)

    def test_one_change_gives_a_second_read(self):
        path = filled_store(self.folder / 'a.sqlite3')
        with self.change_during(path, 1):
            store, row = self.one(path)
        self.assertEqual((row['state'], store['consistent'], store['proof']['unchanged']), ('complete', True, False))
        self.assertEqual({record['revision'] for name, record in store['metrics'].items()
                          if 'revision_of' not in record}, {store['revision']})

    def test_repeated_change_gives_a_labelled_result(self):
        path, other = filled_store(self.folder / 'a.sqlite3'), filled_store(self.folder / 'b.sqlite3')
        with self.change_during(path, 9):
            result = kb_stats.collect(paths=[path, other], as_of=DAY, mode='exact')
        store = result['stores']['store-1']
        self.assertEqual((store['state'], store['reason'], store['consistent']), ('partial', 'changed', False))
        self.assertEqual(self.value(store, 'facts'), 4)
        self.assertEqual(result['collections'][1]['state'], 'complete')

    def test_reader_gives_way_to_a_waiting_writer(self):
        path = self.folder / 'a.sqlite3'
        execute(path, 'CREATE TABLE t(a)')
        with closing(sqlite3.connect(path)) as db:
            db.executemany('INSERT INTO t VALUES(?)', [(number,) for number in range(2000)])
            db.commit()
        script = ('import sqlite3,sys,time;d=sqlite3.connect(sys.argv[1],timeout=30);print("on",flush=True);'
                  'sys.stdin.readline();t=time.time();d.execute("BEGIN EXCLUSIVE");d.execute("INSERT INTO t VALUES(1)");'
                  'd.commit();print(time.time()-t)')
        writer = subprocess.Popen([sys.executable, '-B', '-c', script, str(path)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(writer.stdout.close)
        writer.stdout.readline()
        threading.Timer(0.3, lambda: (writer.stdin.write('go\n'), writer.stdin.close())).start()
        with closing(readers.Reader(path, as_of=DAY, deadline=time.monotonic() + 4)) as reader:
            with self.assertRaises(readers.StoreError) as raised:
                reader.rows('SELECT count(*) FROM t a,t b,t c WHERE a.a+b.a+c.a=5')
        self.assertEqual(raised.exception.code, 'budget')
        self.assertLess(float(writer.stdout.readline()), 3)
        self.assertEqual(writer.wait(10), 0)

    def test_budget_names_the_counts_that_are_left(self):
        path = filled_store(self.folder / 'a.sqlite3')
        store, row = self.one(path, seconds=1e-9)
        self.assertEqual((row['state'], row['reason'], store['metrics']['facts']['reason']), ('partial', 'budget', 'budget'))
        self.assertEqual(self.one(path)[1]['state'], 'complete')

    def test_interruption_keeps_the_observed_store(self):
        paths = [filled_store(self.folder / f'{name}.sqlite3') for name in 'ab']
        real = readers.observe

        def stop(path, **options):
            if path == paths[1]:
                raise KeyboardInterrupt
            return real(path, **options)
        with patch.object(readers, 'observe', stop):
            result = kb_stats.collect(paths=paths, as_of=DAY)
        self.assertEqual([row['reason'] for row in result['collections']], [None, 'interrupted'])
        self.assertTrue(kb_stats.markdown(result) and kb_stats.public_projection(result))


class WriteAheadLog(Case):
    def files(self):
        return sorted(item.name for item in self.folder.iterdir() if item.name.startswith('a.'))

    def test_closed_log_mode_store_gets_no_new_file(self):
        path = filled_store(self.folder / 'a.sqlite3')
        execute(path, 'PRAGMA journal_mode=WAL')
        store, row = self.one(path)
        self.assertEqual((row['state'], self.files(), store['identity']['journal_mode']), ('complete', ['a.sqlite3'], 'wal'))

    def test_live_log_shows_the_committed_rows(self):
        path = filled_store(self.folder / 'a.sqlite3')
        with closing(sqlite3.connect(path)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute("INSERT INTO kb_domain(domain_id,label) VALUES('n','n')")
            writer.commit()
            before = self.files()
            store, row = self.one(path)
            self.assertEqual((row['state'], self.value(store, 'table_rows')['kb_domain'], self.files()), ('complete', 2, before))

    def test_log_without_shared_memory_is_labelled(self):
        path = filled_store(self.folder / 'a.sqlite3')
        execute(path, 'PRAGMA journal_mode=WAL')
        Path(str(path) + '-wal').write_bytes(b'x' * 64)
        store, row = self.one(path)
        self.assertEqual((row['state'], row['reason'], self.files()), ('partial', 'journal', ['a.sqlite3', 'a.sqlite3-wal']))
        self.assertEqual(self.value(store, 'main_bytes'), path.stat().st_size)


class ReadOnly(Case):
    def test_bytes_times_and_folder_stay_equal(self):
        path = filled_store(self.folder / 'store' / 'a.sqlite3')
        search_index.build_index(path)
        index = search_index._cache_path(path)

        def state():
            return [(hashlib.sha256(item.read_bytes()).hexdigest(), item.stat().st_mtime_ns) for item in (path, index)], \
                sorted(item.name for item in path.parent.iterdir()), sorted(item.name for item in index.parent.iterdir())
        before = state()
        for mode in ('fast', 'exact'):
            store, _ = self.one(path, mode=mode, digest=True)
            self.assertTrue(store['proof']['unchanged'] and store['proof']['sha256_unchanged'])
            self.assertTrue(store['indexes']['word']['unchanged'])
        self.assertEqual(state(), before)

    def test_reader_refuses_a_write(self):
        path = filled_store(self.folder / 'a.sqlite3')
        with closing(readers.Reader(path, as_of=DAY)) as reader:
            for statement in ("DELETE FROM kb_fact", 'VACUUM', 'CREATE TABLE n(a)'):
                with self.assertRaises(readers.StoreError):
                    reader.rows(statement)


class Scope(Case):
    def project(self, **data):
        """A project whose catalog names two aliases, one absent file and one unregistered store."""
        project = self.folder / 'project ü'
        (project / '.engineering-skills').mkdir(parents=True)
        filled_store(project / 'kb' / 'found' / 'local.sqlite3')
        shared = filled_store(self.folder / 'shared.sqlite3')
        (project / 'catalog.json').write_text(json.dumps({'first': str(shared), 'gone': str(self.folder / 'gone.sqlite3')}),
                                              encoding='utf-8')
        (project / '.engineering-skills' / 'data.json').write_text(
            json.dumps({'catalog': 'catalog.json', **data}), encoding='utf-8')
        return project, shared

    def test_one_physical_store_counts_once(self):
        project, shared = self.project()
        os.link(shared, project / 'kb' / 'found' / 'second-name.sqlite3')
        result = kb_stats.collect(project=project, as_of=DAY, mode='exact')
        rows = {row['alias']: row for row in result['collections']}
        twin = next(row for name, row in rows.items() if 'second-name' in name)
        self.assertEqual(twin['store'], rows['first']['store'])
        self.assertEqual((result['totals']['physical_stores'], result['totals']['names_that_share_a_store']), (2, 1))
        self.assertEqual(result['totals']['main_bytes']['value'],
                         shared.stat().st_size + (project / 'kb/found/local.sqlite3').stat().st_size)
        self.assertEqual(rows['gone']['reason'], 'missing')
        self.assertEqual(rows['engineering']['reason'], 'missing')
        self.assertEqual((result['overlap']['sum_of_store_counts'], result['overlap']['distinct_originals'],
                          result['overlap']['originals_in_several_stores']), (2, 1, 1))

    def test_an_unknown_alias_beside_a_complete_one_gives_an_incomplete_result(self):
        project, _ = self.project()
        for names, code in ((['first'], kb_stats.OK), (['first', 'other'], kb_stats.INCOMPLETE)):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(kb_stats.main(['--project', str(project), '--no-save', *(part for name in names for part in ('--db', name))]), code)

    def test_private_store_needs_the_project_permission(self):
        project, _ = self.project()
        path = project / 'kb' / 'private.sqlite3'
        execute(path, 'CREATE TABLE private_record(record_id,revision,access_scope,kind,content)',
                'CREATE TABLE private_reference(record_id,revision,resource_id,resource_revision,snapshot)',
                "INSERT INTO private_record VALUES('secret-name',1,'s','note','words'),('secret-name',2,'s','note','words')")
        for bits, state, revisions in ((0o644, 'denied', None), (0o600, None, 2)):
            path.chmod(bits)
            result = kb_stats.collect(project=project, as_of=DAY, mode='exact')
            row = next(row for row in result['collections'] if 'private' in row['alias'])
            store = result['stores'][row['store']]
            self.assertEqual((row['reason'], store['metrics']['private_revisions']['value']), (state, revisions))
            self.assertNotIn('secret-name', json.dumps(result))
        self.assertNotIn('private.sqlite3', json.dumps(kb_stats.public_projection(result)))

    def test_unknown_alias_and_external_edition(self):
        project, _ = self.project(providers={'wikipedia': dict(
            path='dump.xml.bz2', edition='1', source_url='https://example.org', attribution='A')})
        (project / 'dump.xml.bz2').write_bytes(b'x')
        with checks.collected_warnings() as warnings:
            result = kb_stats.collect(project=project, db=['other', 'wikipedia'], as_of=DAY)
        self.assertIn('unknown alias: other', warnings[0])
        self.assertEqual([(row['group'], row['reason']) for row in result['collections']], [('external', 'adapter')])


class Compare(Case):
    def test_net_change_schema_and_status(self):
        path = filled_store(self.folder / 'a.sqlite3')
        old = kb_stats.collect(paths=[path], as_of=DAY, mode='exact')
        execute(path, "INSERT INTO source_document(document_id,issuer,title) VALUES('d3','New','New')",
                'ALTER TABLE kb_domain ADD COLUMN extra', "INSERT INTO kb_entity(entity_id,kind) VALUES('x:new','individual')")
        new = kb_stats.collect(paths=[path], as_of=DAY, mode='exact')
        item = kb_stats.compare(old, new)['collections']['path-1']
        changes = {row['metric']: (row['change'], row['percent']) for row in item['changes']}
        self.assertEqual((changes['documents'], changes['entities']), ((1, 50.0), (1, 25.0)))
        kinds = next(group for group in item['groups'] if group['metric'] == 'entities_by_kind')['rows']
        self.assertEqual([(row['key'], row['kind'], row['change']) for row in kinds], [('individual', 'added group', 1)])
        self.assertEqual((item['schema']['status'], item['schema']['columns']['kb_domain']['added']), ('added parts', ['extra']))
        back = kb_stats.compare(new, old)['collections']['path-1']
        self.assertEqual(back['schema']['status'], 'removed parts')
        self.assertEqual({row['metric']: row['change'] for row in back['changes']}['documents'], -1)
        self.assertIn('net change', kb_stats.markdown(kb_stats.compare(old, new)))

    def test_modes_definitions_and_absent_stores_are_no_change(self):
        path = filled_store(self.folder / 'a.sqlite3')
        exact = kb_stats.collect(paths=[path], as_of=DAY, mode='exact')
        fast = kb_stats.collect(paths=[path], as_of=DAY)
        item = kb_stats.compare(exact, fast)['collections']['path-1']
        self.assertEqual((item['changes'], item['same_revision']), ([], True))
        self.assertIn(dict(metric='aliases', reason='exact against unavailable'), item['incomparable'])
        other = json.loads(json.dumps(exact))
        other['definitions']['facts']['definition'] = 'Something else.'
        other['stores']['store-1']['ratios']['fact_evidence_coverage'].update(scope='other', value=0.1)
        change = kb_stats.compare(exact, other)
        self.assertEqual((change['changed_definitions'], change['collections']['path-1']['coverage']), (['facts'], []))
        self.assertIn('fact_evidence_coverage', [row['metric'] for row in change['collections']['path-1']['incomparable']])
        path.unlink()
        gone = kb_stats.compare(exact, kb_stats.collect(paths=[path], as_of=DAY))
        self.assertFalse(gone['collections']['path-1']['comparable'])
        self.assertTrue(kb_stats.markdown(gone))


class Public(Case):
    def canonical(self):
        """A data root with one canonical store."""
        root = self.folder / 'root'
        store = filled_store(root / 'kb' / 'engineering' / 'engineering.sqlite3')
        config = self.folder / 'more.json'
        config.write_text(json.dumps({'hospital-notes': str(filled_store(self.folder / 'notes.sqlite3'))}), encoding='utf-8')
        return store, kb_stats.collect(config=config, data_root=root, as_of=DAY, mode='exact')

    def test_only_approved_fields_leave(self):
        store, result = self.canonical()
        public = kb_stats.public_projection(result)
        text = json.dumps(public)
        for private in (str(self.folder), 'hospital', 'Machines', 'x:feeds', 'Office', 'store-1', 'inode', SHA['one']):
            self.assertNotIn(private, text)
        self.assertEqual((public['suppressed']['collections'], public['collections']['engineering']['counts']['facts']['value']),
                         (1, 4))
        self.assertNotIn('table_rows', public['collections']['engineering']['groups'])
        self.assertEqual(public['collections']['ontology-engineering'], dict(state='unavailable', reason='missing'))
        self.assertTrue(store.exists())

    def test_small_groups_and_new_counts_stay_out(self):
        _, result = self.canonical()
        store = result['stores'][next(row['store'] for row in result['collections'] if row['alias'] == 'engineering')]
        store['metrics']['new_count'] = dict(value=77123, status='exact', revision='x')
        store['metrics']['entities_by_kind'] = dict(status='exact', revision='x', rows=[
            dict(key='class', value=50), dict(key='concept', value=2), dict(key='A Person', value=90), dict(key='datatype', value=0)])
        public = kb_stats.public_projection(result)
        group = public['collections']['engineering']['groups']['entities_by_kind']
        self.assertEqual((group['rows'], group['suppressed_groups']),
                         ([dict(key='class', value=50), dict(key='datatype', value=0)], 2))
        self.assertNotIn('77123', json.dumps(public))
        self.assertNotIn('A Person', json.dumps(public))

    def test_approved_names_exist(self):
        self.assertLessEqual(kb_stats.PUBLIC_COUNTS | kb_stats.PUBLIC_GROUPS, readers.definitions().keys())
        self.assertFalse(kb_stats.PUBLIC_COUNTS & kb_stats.PUBLIC_GROUPS)


class Command(Case):
    def run_main(self, *arguments):
        out, error = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(error):
            try:
                code = kb_stats.main([str(item) for item in arguments])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), error.getvalue()

    def test_saved_files_and_comparison(self):
        path, output = filled_store(self.folder / 'a | b.sqlite3'), self.folder / 'out put'
        code, out, _ = self.run_main('--path', path, '--mode', 'exact', '--output', output, '--json')
        self.assertEqual((code, json.loads(out)['format']), (0, 'kb-stats'))
        first = next(output.iterdir())
        for line in (first / 'checksums.sha256').read_text().splitlines():
            digest, name = line.split('  ')
            self.assertEqual(hashlib.sha256((first / name).read_bytes()).hexdigest(), digest)
        self.assertIn('| facts | 4 | exact |', (first / 'summary.md').read_text())
        self.assertIn('path-1,store-1,facts,,4,exact', (first / 'collections.csv').read_text())
        self.assertEqual((first / 'statistics.json').stat().st_mode & 0o777, 0o600)
        execute(path, "INSERT INTO source_document(document_id,issuer,title) VALUES('d3','New','New')")
        self.assertEqual(self.run_main('--path', path, '--mode', 'exact', '--output', output)[0], 0)
        second = next(item for item in output.iterdir() if item != first)
        code, out, _ = self.run_main('--compare', first, second / 'statistics.json', '--no-save')
        self.assertEqual(code, 0)
        self.assertIn('| documents | 2 | 3 | +1 | +50.00 % |', out)
        self.assertEqual(len(list(output.iterdir())), 2)

    def test_exit_codes(self):
        text = self.folder / 'text.sqlite3'
        text.write_text('x' * 200, encoding='utf-8')
        self.assertEqual(self.run_main('--path', text, '--no-save')[0], kb_stats.INCOMPLETE)
        self.assertEqual(self.run_main('--compare', 'none', 'none', '--no-save')[0], kb_stats.USAGE)
        self.assertEqual(self.run_main('--seconds', '0')[0], kb_stats.USAGE)
        self.assertEqual(self.run_main('--compare', 'a', 'b', '--db', 'c')[0], kb_stats.USAGE)
        self.assertEqual(self.run_main('--db', 'unknown', '--data-root', self.folder, '--no-save')[0], kb_stats.USAGE)
        broken = self.folder / 'statistics.json'
        broken.write_text('{"format":"kb-stats","version":99}', encoding='utf-8')
        code, _, error = self.run_main('--compare', broken, broken, '--no-save')
        self.assertEqual(code, kb_stats.USAGE)
        self.assertIn('version 99', error)

    def test_scope_without_a_store(self):
        code, out, _ = self.run_main('--data-root', self.folder, '--no-save')
        self.assertEqual(code, 0)
        self.assertIn('the file is absent', out)


if __name__ == '__main__':
    unittest.main()
