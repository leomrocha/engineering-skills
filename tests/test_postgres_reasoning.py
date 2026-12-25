"""A collection on a PostgreSQL server gives the search, the records, the rules and the conclusions of its file.

The tests use the invented collections of benchmarks/cases/storage/questions.json and a disposable server (postgres_fixture)."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'benchmarks'), str(ROOT / 'tests'), str(ROOT / 'kb'), str(ROOT)]
import postgres_fixture as fixture  # noqa: E402
import server_search  # noqa: E402
from server_search import DRIVER, EL, ME, QUESTIONS, SE, plain, place_of  # noqa: E402

REASON = fixture.server_reason()
ids = lambda reply: [row['id'] for row in reply['matches']]
search = lambda alias, term, **more: ('search_kbs', dict(sources=[alias], term=term, page_size=0, **more))


class PlaceCase(unittest.TestCase):
    """One place for each class. files: the replies of the files come before the move."""
    maxDiff, more, moved = None, 0, tuple(server_search.ALIASES.values())

    @classmethod
    def setUpClass(cls):
        if REASON:
            raise unittest.SkipTest(REASON)
        cls.place = place = server_search.Place(cls.more)
        cls.addClassCleanup(place.close)
        cls.kept = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.kept)
        for alias, path in place.files.items():
            shutil.copy(path, cls.kept / f'{alias}.sqlite3')
        cls.before()
        place.move(*cls.moved)

    @classmethod
    def before(cls):
        pass

    def both(self, calls):
        """The replies of the files and of the server for the same calls."""
        settings = self.place.project.root / '.engineering-skills/storage.json'
        text = settings.read_text()
        settings.unlink()
        for alias, path in self.place.files.items():
            shutil.copy(self.kept / f'{alias}.sqlite3', path) if not path.exists() else None
        try:
            file, _ = self.place.ask(calls)
        finally:
            settings.write_text(text)
        return file, self.place.ask(calls)[0]

    def assert_equal(self, calls):
        file, server = self.both(calls)
        for (name, args), one, other in zip(calls, file, server):
            with self.subTest(name=name, args=args):
                self.assertEqual(plain(one), plain(other))
                if isinstance(other, dict):
                    self.assertIn('postgresql', json.dumps(other.get('copy') or other.get('sources')))
        return file, server


@unittest.skipIf(REASON, REASON)
class Equal(PlaceCase):
    def test_each_question_has_the_order_and_the_values_of_the_file(self):
        self.assertGreaterEqual(len(QUESTIONS), 30)
        file, server = self.assert_equal(server_search.questions())
        self.assertEqual([[row['bm25'] for row in reply['matches']] for reply in file], [[row['bm25'] for row in reply['matches']] for reply in server])
        for (_, text, key), reply in zip(QUESTIONS, server):
            self.assertIn(place_of(reply, key), (1, 2, 3), text)

    def test_each_other_tool_and_mode_gives_the_reply_of_the_file(self):
        _, server = self.assert_equal([(name, args) for _, name, args in server_search.CALLS])
        found = dict(zip((title for title, *_ in server_search.CALLS), server))
        self.assertEqual(ids(found['typing error in mode auto'])[:1], ['st-snub'])
        self.assertTrue(found['autocomplete']['suggestions'])
        self.assertTrue(found['facts with proof']['result'][0]['derivation'])
        self.assertTrue(found['answer_goal']['result']['why'])
        self.assertTrue(found['consult_case']['result']['conclusions'])
        self.assertEqual(found['kind rule']['page']['total'], 2)

    def test_the_boundaries_of_a_request(self):
        self.assert_equal([
            search(EL, ''), search(EL, '%'), search(EL, 'a'), search(EL, '5 mΩ'), search(EL, '5 MΩ'), search(EL, '"signal cable"'), search(EL, '"signal'),
            search(EL, 'el:Coil'), search(EL, 'st-coil', mode='exact'), search(EL, 'x' * 3000), search(EL, 'câble'), search(EL, 'the of a'),
            search(EL, 'zyx* wvu*', mode='wildcard'), search(EL, 'f?se', mode='wildcard'), search(EL, 'of a', mode='phrase'), search(EL, '', mode='exact'),
            search(EL, 'fuse', language='de'), search(EL, 'fuse', language='not a language'), search(EL, 'fuse', kinds=['passage', 'fact']),
            search(EL, 'fuse', annotation_filters={'x': 'y'}), search(EL, 'fuse', mode='no-mode'),
            ('search_kbs', dict(sources=[EL, ME, SE], term='cable fuse pump', page_size=4)), ('search_kbs', dict(sources=[EL], term='cable', page_size=2, offset=2)),
            ('statements', dict(kb=EL, term='absent')), ('statements', dict(kb=EL, limit=0)), ('facts', dict(kb=EL, term='bobine')), ('facts', dict(kb=EL, limit=2, offset=2)),
            ('meanings', dict(kb=EL, term='absent')), ('meanings', dict(kb=EL, term='fuse', language='fr')),
            ('impact', dict(kb=EL, kind='fact', id='absent')), ('answer_goal', dict(kb=EL, triple=['el:F1', 'rdf:type', 'el:Absent'])),
            ('consult_case', dict(kb=EL, observations=[])), ('find_rules', dict(kb=EL, task='zyx')),
            ('search_autocomplete', dict(sources=[EL], term='')), ('search_autocomplete', dict(sources=[EL, SE], term='c'))])

    def test_two_calls_of_one_process_and_a_new_process_give_one_reply(self):
        calls = [('consult_case', dict(kb=EL, observations=[dict(id='o', triple=['el:F2', 'rdf:type', 'el:Fuse'], origin='log', evidence_id='l')])),
                 search(EL, 'fuse'), ('facts', dict(kb=EL))]
        first, _ = self.place.ask(calls * 2)
        self.assertEqual(plain(first[:3]), plain(first[3:]))
        self.assertEqual(plain(self.place.ask(calls[::-1])[0]), plain(first[:3][::-1]))

    def test_a_page_of_the_file_does_not_continue_on_the_server(self):
        calls = [('search_kbs', dict(sources=[EL], term='cable', page_size=1))]
        (file,), (server,) = self.both(calls)
        self.assertNotEqual(file['page']['snapshot'], server['page']['snapshot'])
        going = lambda reply: self.place.ask([('search_kbs', dict(sources=[EL], term='cable', page_size=1, offset=1, snapshot=reply['page']['snapshot']))])[0][0]
        self.assertIn('snapshot', going(file))
        self.assertEqual(going(server)['page']['total'], server['page']['total'])

    def test_a_refused_operation_names_the_way_that_works_and_the_others_answer(self):
        replies, _ = self.place.ask([('get', dict(kb=EL, id='x')), search(EL, 'fuse', kinds=['media']), search(EL, 'fuse')])
        self.assertIn('the copy postgresql gives', replies[0])
        self.assertIn('The route sqlite and an offline copy', replies[0])
        self.assertEqual((replies[1]['outcome'], replies[1]['sources'][0]['kinds_not_supported']), ('incomplete', ['media']))
        self.assertEqual(replies[2]['outcome'], 'complete')

    def test_the_vector_search_is_off_and_the_word_search_answers(self):
        semantic, hybrid = self.place.ask([search(EL, 'noise of a drive', mode=mode) for mode in ('semantic', 'hybrid')])[0]
        self.assertEqual((semantic['outcome'], semantic['page']['total']), ('incomplete', 0))
        self.assertIn('vector search is OFF', semantic['sources'][0]['reason'])
        self.assertTrue(hybrid['matches'])


@unittest.skipIf(REASON, REASON)
class Larger(PlaceCase):
    """The totals of the word index count each visible document, and the index in memory holds the candidates only."""
    more, moved = 3000, (EL,)

    def test_the_order_among_many_other_records(self):
        calls = [call for call in server_search.questions() if call[1]['sources'] == [EL]]
        calls += [('search_kbs', dict(sources=[EL], page_size=30, **args)) for args in (
            dict(term='note value'), dict(term='notee'), dict(term='note 12'), dict(term='nvent', mode='substring'), dict(term='valu', mode='prefix'),
            dict(term='nite', mode='typo'), dict(term='5 mΩ'), dict(term='note', kinds=['passage'], offset=2990))]
        self.assert_equal([*calls, ('statements', dict(kb=EL, term='value 9', limit=7)), ('search_autocomplete', dict(sources=[EL], term='no'))])

    def test_a_short_time_limit_ends_and_the_next_calls_go_on(self):
        with self.place.project.session(**DRIVER) as call:
            ask = lambda **limit: call('search_kbs', sources=[EL], term='note value', page_size=5, **limit)
            replies = []
            while len(replies) < 60 and (not replies or replies[-1]['outcome'] != 'complete'):
                replies.append(ask(time_limit=0.4))
            self.assertEqual((replies[-1]['outcome'], replies[-1]['page']['total']), ('complete', ask()['page']['total']))


HIDDEN = dict(source_statement="statement_id='st-coil'", src_source_passage="passage_id='psg-coil'", kb_meaning="entity_id='el:Coil'",
              kb_meaning_form="meaning_id='m-el:Coil'", kb_lexical_form="written_form IN ('relay coil','bobine')",
              kb_fact="passage_id='psg-coil'")


@unittest.skipIf(REASON, REASON)
class Restricted(PlaceCase):
    """A role that cannot open some records gets the replies of a file without these records."""
    moved = (EL, SE)

    def restrict(self, alias, hidden, reader=None):
        db, schema = self.place.server.db, self.place.schema(alias)
        for table, rule in hidden.items():
            db.execute(f'ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY; DROP POLICY IF EXISTS seen ON {schema}.{table}; '
                       f'CREATE POLICY seen ON {schema}.{table} FOR SELECT TO {reader or self.place.reader} USING (({rule}) IS NOT TRUE)')
        self.addCleanup(lambda: [db.execute(f'ALTER TABLE {schema}.{table} DISABLE ROW LEVEL SECURITY') for table in hidden])

    def without(self, alias, hidden):
        """The kept file without the hidden records and without the links to them."""
        path = self.kept / f'less-{alias}.sqlite3'
        shutil.copy(self.kept / f'{alias}.sqlite3', path)
        with closing(sqlite3.connect(path)) as db, db:
            for table, rule in hidden.items():
                db.execute(f'DELETE FROM {table} WHERE {rule}')
            db.execute('DELETE FROM kb_meaning_form WHERE meaning_id NOT IN (SELECT meaning_id FROM kb_meaning) OR form_id NOT IN (SELECT form_id FROM kb_lexical_form)')
        built = self.place.project.run('kb/search_index.py', 'build', '--db', str(path))
        self.assertEqual(built.returncode, 0, built.stderr)
        return path

    def replies(self, alias, hidden, calls):
        path, settings = self.without(alias, hidden), self.place.project.root / '.engineering-skills/storage.json'
        kept, text = self.kept / 'kept.sqlite3', settings.read_text()
        place = self.place.files[alias]
        place.chmod(0o644)
        shutil.copy(place, kept)
        settings.unlink()
        try:
            shutil.copy(path, place)
            built = self.place.project.run('kb/search_index.py', 'build', '--db', str(place))
            self.assertEqual(built.returncode, 0, built.stderr)
            file, _ = self.place.ask(calls)
        finally:
            shutil.copy(kept, place)
            settings.write_text(text)
        self.restrict(alias, hidden)
        return file, self.place.ask(calls)[0]

    def test_a_hidden_record_changes_no_total_no_rank_and_no_suggestion(self):
        calls = [search(EL, text) for alias, text, _ in QUESTIONS if alias == EL]
        calls += [search(EL, term) for term in ('bobine', 'relay coil', 'st-coil', '5 mΩ', '5 MΩ', 'four wires', 'bobinne', 'coil', '')]
        calls += [search(EL, 'bobi', mode='prefix'), search(EL, 'bobinne', mode='typo'), search(EL, 'obin', mode='substring'), search(EL, 'relay coil', mode='exact'),
                  search(EL, 'fuse', language='en'),
                  *(('search_autocomplete', dict(sources=[EL], term=term)) for term in ('bob', 'co', 'fo')),
                  *((tool, dict(kb=EL, **args)) for tool in ('statements', 'passages', 'facts') for args in ({}, dict(term='bobine'), dict(term='coil'))),
                  ('statement_source', dict(kb=EL, id='st-coil')), ('passage_source', dict(kb=EL, id='psg-coil')), ('meanings', dict(kb=EL, term='bobine')),
                  ('impact', dict(kb=EL, kind='passage', id='psg-coil'))]
        file, server = self.replies(EL, HIDDEN, calls)
        # The file knows each fact of the stored run. A role with a row rule does not, so its reply calls the freshness unknown.
        same = lambda reply: json.loads(json.dumps(plain(reply)).replace('"freshness": "current"', '"freshness": "unknown"'))
        for call, one, other in zip(calls, file, server):
            with self.subTest(call=call):
                self.assertEqual(same(one), plain(other))
        self.assertEqual([server[len(calls) - 4 + n] for n in (0, 1)], ['unknown source ID'] * 2)

    def test_a_hidden_premise_leaves_a_mark_without_its_identity(self):
        with closing(sqlite3.connect(self.kept / f'{SE}.sqlite3')) as db:
            fact, premise = db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise ORDER BY 1,2').fetchone()
        full = self.place.ask([('fact_record', dict(kb=SE, id=fact))])[0][0]
        self.assertIn(premise, json.dumps(full))
        self.restrict(SE, dict(kb_fact=f"fact_id='{premise}'"))
        less = self.place.ask([('fact_record', dict(kb=SE, id=fact)), ('fact_record', dict(kb=SE, id=premise))])[0]
        self.assertNotIn(premise, json.dumps(less[0]))
        self.assertIn('the identity cannot open each step of this proof', json.dumps(less[0]))
        self.assertEqual(less[1], 'exact fact identity unavailable or ambiguous')

    def test_a_hidden_rule_gives_no_proof_step_no_conclusion_and_no_identity(self):
        goal = ('answer_goal', dict(kb=SE, triple=['se:Queue', 'se:needs', 'se:Notes']))
        with closing(sqlite3.connect(self.kept / f'{SE}.sqlite3')) as db:
            fact, rule = db.execute('SELECT fact_id,rule_id FROM kb_fact_trace ORDER BY 1').fetchone()
        calls = [('fact_record', dict(kb=SE, id=fact)), search(SE, fact), ('impact', dict(kb=SE, kind='fact', id=fact)), ('find_rules', dict(kb=SE, task='incident')), goal]
        self.assertIn(rule, json.dumps(self.place.ask(calls)[0][0]))
        self.restrict(SE, dict(kb_inference_rule=f"rule_id='{rule}'"))
        less = self.place.ask(calls)[0]
        for reply in less:
            self.assertIsInstance(reply, dict)
            self.assertNotIn(rule, json.dumps(reply))
        self.assertIn('the identity cannot open each step of this proof', json.dumps(less[0]))

    def test_a_row_rule_that_changes_without_a_revision_acts_at_the_next_call(self):
        with self.place.project.session(**DRIVER) as call:
            name, args = search(EL, 'ferrite')
            self.assertTrue(call(name, **args)['matches'])
            self.restrict(EL, dict(source_statement="statement_id='st-ferrite'", src_source_passage="passage_id='psg-ferrite'"))
            self.assertEqual(call(name, **args)['page']['total'], 0)
            self.assertEqual(call('statement_source', kb=EL, id='st-ferrite'), 'unknown source ID')
            self.restrict(EL, dict(source_statement='false', src_source_passage="passage_id='psg-ferrite'"))
            self.assertEqual(ids(call(name, **args)), ['st-ferrite'])

    def test_a_role_with_a_row_rule_reads_the_tables_once_while_its_rows_stay(self):
        db, schema = self.place.server.db, self.place.schema(EL)
        db.execute('CREATE TABLE IF NOT EXISTS public.hidden_ids(id text)')
        db.execute(f'GRANT SELECT ON public.hidden_ids TO {self.place.reader}')
        self.restrict(EL, dict(source_statement='statement_id IN (SELECT id FROM public.hidden_ids)'))
        with self.place.project.session(**DRIVER) as call:
            ask = lambda: call('search_kbs', sources=[EL], term='ferrite', page_size=0)
            first, second = ask(), ask()
            self.assertEqual(plain(first), plain(second))
            requests = [reply['sources'][0]['copy']['requests'] for reply in (first, second)]
            self.assertLess(requests[1], requests[0] - 5)
            db.execute("INSERT INTO public.hidden_ids VALUES('st-ferrite')")        # no revision and no rule changes
            self.addCleanup(db.execute, 'DELETE FROM public.hidden_ids')
            self.assertEqual(ids(ask()), [ident for ident in ids(first) if ident != 'st-ferrite'])

    def test_a_table_without_a_right_stays_absent_and_the_rest_answers(self):
        db, schema, reader = self.place.server.db, self.place.schema(EL), self.place.reader
        db.execute(f'REVOKE SELECT ON {schema}.kb_lexical_form FROM {reader}')
        self.addCleanup(db.execute, f'GRANT SELECT ON {schema}.kb_lexical_form TO {reader}')
        found, meanings, fact = self.place.ask([search(EL, 'bobine'), ('meanings', dict(kb=EL, term='fuse')), search(EL, 'fuse')])[0]
        self.assertEqual((found['page']['total'], found['outcome']), (0, 'complete'))
        self.assertIn('does not support meanings', meanings)
        self.assertIn('st-fuse', ids(fact))


MODEL = '''
import json, math, sys
from pathlib import Path
root, *words = sys.argv[1:]
sys.path[:0] = [root, root + '/kb']
from harness import local_models
RECORD = dict(key='invented', digest='d1', size=3, full_size=3, name='invented model', label='invented model', model='invented model')
AXES = ('noise', 'fuse', 'motor')
def vector(text):
    values = [text.lower().count(word) + 0.01 for word in AXES]
    length = math.sqrt(sum(value * value for value in values))
    return [value / length for value in values]
settings = local_models.settings
local_models.settings = lambda *a, **k: dict(settings(*a, **k), vectors=True)
local_models.vector_model = lambda *a, **k: dict(RECORD, index=Path('/absent'))
local_models.missing_files = lambda *a: []
local_models.request = lambda name, *a, texts=(), **k: dict(vectors=[vector(text) for text in texts])
import resources
sys.argv = ['resources.py', *words]
raise SystemExit(resources.main())
'''


@unittest.skipIf(REASON, REASON)
class Vectors(PlaceCase):
    """The search by meaning with an invented model that counts three words. No model runs and no file of vectors exists."""
    moved = (EL,)

    def setUp(self):
        db = self.place.server.db
        if not db.execute("SELECT 1 FROM pg_available_extensions WHERE name='vector'").fetchone():
            self.skipTest('the test server has no extension vector')
        db.execute('CREATE EXTENSION IF NOT EXISTS vector')
        import vector_index
        self.schema = self.place.schema(EL)
        db.execute(f'DELETE FROM {self.schema}.kb_text_vector; DELETE FROM {self.schema}.kb_text_part')
        import hashlib
        self.parts = {}
        with closing(sqlite3.connect(self.kept / f'{EL}.sqlite3')) as source:
            source.row_factory = sqlite3.Row
            for kind, ident, _, title, body in vector_index.record_texts(source, ('statement', 'passage'), 'complete'):
                for number, one in enumerate(body if isinstance(body, tuple) else (body,)):
                    for part in vector_index.text_parts(title, one):
                        self.parts.setdefault((kind, ident), []).append(part)
                        digest = hashlib.sha256(part.encode()).digest()[:16]
                        db.execute(f'INSERT INTO {self.schema}.kb_text_vector VALUES(%s,%s,3,%s,%s)', ('invented', 'd1', digest, self.values(part)))
                        db.execute(f'INSERT INTO {self.schema}.kb_text_part VALUES(%s,%s,%s,%s,%s,%s)', (kind, ident, 0, number, digest, 'complete'))

    @staticmethod
    def values(text):
        found = [text.lower().count(word) + 0.01 for word in ('noise', 'fuse', 'motor')]
        length = sum(value * value for value in found) ** 0.5
        return [value / length for value in found]

    def ask(self, **args):
        project = self.place.project
        lines = [dict(jsonrpc='2.0', id=1, method='initialize', params=dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='test', version='1'))),
                 dict(jsonrpc='2.0', method='notifications/initialized'),
                 dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name='search_kbs', arguments=dict(dict(sources=[EL], page_size=0), **args)))]
        done = subprocess.run([sys.executable, '-B', '-c', MODEL, str(ROOT), 'mcp', *project.places()], cwd=project.root, env=project.environment(**DRIVER), text=True,
                              input=''.join(json.dumps(line) + '\n' for line in lines), capture_output=True, timeout=120)
        reply = json.loads(done.stdout.splitlines()[-1])['result']
        self.assertIn('structuredContent', reply, [reply, done.stderr[-2000:]])
        body = reply['structuredContent']
        return body['result'] if body.keys() == {'result'} else body

    def test_the_order_is_the_exact_similarity(self):
        found = self.ask(term='noise', mode='semantic')
        self.assertEqual(found['outcome'], 'complete', found['sources'])
        asked = self.values('noise')
        near = {key: max(round(sum(a * b for a, b in zip(asked, self.values(part))), 6) for part in parts) for key, parts in self.parts.items()}
        self.assertEqual([(row['kind'], row['id']) for row in found['matches']], sorted(near, key=lambda key: (-near[key], key)))
        self.assertEqual(found['page']['total'], 24)
        self.assertIn('st-fuse', ids(self.ask(term='fuse', mode='hybrid')))

    def test_a_hidden_record_and_a_record_without_a_vector(self):
        db = self.place.server.db
        db.execute(f"ALTER TABLE {self.schema}.source_statement ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {self.schema}.source_statement USING (statement_id<>'st-ferrite')")
        self.addCleanup(db.execute, f'DROP POLICY seen ON {self.schema}.source_statement; ALTER TABLE {self.schema}.source_statement DISABLE ROW LEVEL SECURITY')
        db.execute(f"DELETE FROM {self.schema}.kb_text_part WHERE id='psg-shield'")
        found = self.ask(term='noise', mode='semantic')
        self.assertFalse({'st-ferrite', 'psg-shield'} & set(ids(found)))
        self.assertNotIn('A ferrite on the cable', json.dumps(found))
        self.assertRegex(json.dumps(found['sources']), r'\d+ visible records have no vector')

    def test_an_absent_extension_or_model_names_itself_and_the_words_answer(self):
        db = self.place.server.db
        db.execute(f"UPDATE {self.schema}.kb_text_vector SET definition='other'")
        self.assertIn('no vectors of the model invented model', self.ask(term='fuse', mode='semantic')['sources'][0]['reason'])
        db.execute('DROP EXTENSION vector')
        found = self.ask(term='fuse', mode='hybrid')
        self.assertIn('CREATE EXTENSION vector', json.dumps(found['sources']))
        self.assertIn('st-fuse', ids(found))
        self.assertEqual(found['outcome'], 'incomplete')


class WithoutServer(unittest.TestCase):
    def test_the_cases_name_a_known_record_for_each_question(self):
        self.assertGreaterEqual(len(QUESTIONS), 30)
        for subject, item in server_search.CASES.items():
            self.assertLessEqual({key for _, key in item['questions']}, {row[0] for row in item['rows']}, subject)

    def test_the_totals_of_an_index_with_a_part_of_the_documents_give_the_values_of_the_complete_index(self):
        from postgres_store import varint
        rows = [(n, f'word{n % 7} alpha{n % 50} ' * (n % 5 + 1)) for n in range(1, 2001)]
        def index(part):
            db = sqlite3.connect(':memory:')
            db.execute("CREATE VIRTUAL TABLE t USING fts5(body, tokenize='unicode61')")
            db.executemany('INSERT INTO t(rowid,body) VALUES(?,?)', part)
            db.commit()
            return db
        ask = lambda db: db.execute("SELECT rowid,bm25(t) FROM t WHERE t MATCH 'alpha3' ORDER BY 1").fetchall()
        with closing(index(rows)) as full, closing(index([row for row in rows if 'alpha3 ' in row[1]])) as part:
            self.assertNotEqual(ask(full), ask(part))
            part.execute('UPDATE t_data SET block=? WHERE id=1', (varint(len(rows)) + varint(sum(len(row[1].split()) for row in rows)),))
            part.commit()
            self.assertEqual(ask(full), ask(part))


if __name__ == '__main__':
    unittest.main()
