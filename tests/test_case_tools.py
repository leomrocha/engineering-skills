"""The MCP tools answer_goal and consult_case in a fresh server process. Every database is new and holds invented rows."""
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
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
from catalog_search import catalog_revision
import consult
import explain
from mcp_catalog import CATALOG_TOOLS
import reasoning
from resource_mcp import CASE_ROWS, CASE_TOOLS, case_query, case_tables, tools_list, validate_arguments
from resource_store import dbopen
from test_consult import P, rule, seen
from test_consult_fresh import kb, record

RUN, DAY = '2026-06-01', '2026-10-01'
# Four subjects: a pump, a software import, an electrical supply, and a press with two measured forces.
RULES = [
    rule('pump-balance', [['?x', 'ex:shows', 'ex:Vibration']], ['?x', 'ex:needs', 'ex:Balance']),
    rule('import-review', [['?f', 'ex:hasColumn', 'ex:Tab'], ['?f', 'ex:readBy', '?r']], ['?r', 'ex:needs', 'ex:Review']),
    rule('supply-stop', [['?s', 'ex:voltage', '?v', 'literal']], ['?s', 'ex:needs', 'ex:Stop'],
         [[['?s', 'ex:has', 'ex:Permit']]], filters=[['?v', '>', 60]]),
    rule('press-guard', [['?p', 'ex:force', '?v', 'literal']], ['?p', 'ex:needs', 'ex:Guard'], filters=[['?v', '>', 100]]),
    rule('certified', [['?x', 'ex:certifiedBy', '?c'], ['?c', 'ex:covers', 'ex:Overspeed']], ['?x', 'ex:mayRun', 'ex:Overspeed']),
    rule('old-grease', [['?x', 'ex:shows', 'ex:Vibration']], ['?x', 'ex:needs', 'ex:Grease'], valid_until='2026-01-01'),
    rule('candidate', [['?x', 'ex:shows', 'ex:Vibration']], ['?x', 'ex:needs', 'ex:Paint'], status='withdrawn'),
]
FACTS = [
    record('ex:pump', 'ex:shows', 'ex:Vibration'), record('ex:pump', 'ex:certifiedBy', 'ex:cert', valid_from='2026-01-01', valid_until='2026-09-01'),
    record('ex:cert', 'ex:covers', 'ex:Overspeed'), record('ex:force', 'rdf:type', 'owl:FunctionalProperty'),
    record('ex:press', 'ex:force', '90', datatype='xsd:decimal'), record('ex:press', 'ex:force', '120', datatype='xsd:decimal'),
]
VIBRATION = seen('o1', 'my:fan', 'ex:shows', 'ex:Vibration')
IMPORT = [seen('o1', 'my:orders', 'ex:hasColumn', 'ex:Tab'), seen('o2', 'my:orders', 'ex:readBy', 'my:reader')]
SUPPLY = seen('o1', 'my:supply', 'ex:voltage', '80', kind='literal', datatype='xsd:decimal')

# The server of the tools alone: the process, the protocol and the file are those of the catalog server.
SERVER = """import sys
sys.path.insert(0, sys.argv[1])
from catalog_search import catalog_revision
from resource_mcp import CASE_TOOLS, case_query, serve
from resource_store import dbopen
db = dbopen(sys.argv[2])
serve(db, lambda db, name, args: case_query(db, name, args, lambda: catalog_revision(db, {})[0]), schemas=CASE_TOOLS)
"""


def write(path, facts=FACTS, rules=RULES, run=RUN):
    db = kb(facts, rules, run=False)
    if run:
        reasoning.reason(db, run)
    db.commit()
    with closing(sqlite3.connect(path)) as out:
        db.backup(out)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exchange(command, calls, cwd=None):
    """The replies of a new server process to the calls [(tool, arguments)]."""
    lines = [dict(id=0, method='initialize', params=dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='t', version='1'))),
             dict(method='notifications/initialized')]
    lines += [dict(id=i, method='tools/call', params=dict(name=name, arguments=args)) for i, (name, args) in enumerate(calls, 1)]
    done = subprocess.run([sys.executable, '-B', *map(str, command)], cwd=cwd, capture_output=True, text=True, timeout=100,
                          input=''.join(json.dumps(dict(line, jsonrpc='2.0')) + '\n' for line in lines))
    if done.returncode:
        raise AssertionError(done.stderr)
    replies = [json.loads(line) for line in done.stdout.splitlines()][1:]
    return [reply.get('result') or dict(isError=True, content=[dict(text=reply['error']['message'])]) for reply in replies]


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / 'kb.sqlite3'


class ServerTests(Folder):
    def setUp(self):
        super().setUp()
        write(self.path)

    def ask(self, *calls):
        return exchange(['-c', SERVER, ROOT / 'kb', self.path], calls)

    def results(self, *calls):
        replies = self.ask(*calls)
        for reply in replies:
            self.assertFalse(reply['isError'], reply['content'])
        return [reply['structuredContent']['result'] for reply in replies]

    def refused(self, *calls):
        replies = self.ask(*calls)
        self.assertTrue(all(reply['isError'] for reply in replies), replies)
        return [reply['content'][0]['text'] for reply in replies]

    def test_conclusions_of_three_subjects_name_rule_passage_and_observation(self):
        before = digest(self.path)
        found = self.results(*[('consult_case', dict(observations=rows, as_of=DAY)) for rows in ([VIBRATION], IMPORT, [SUPPLY])])
        self.assertEqual([[(r['triple'], r['rule_id'], r['passage_id'], r['observations']) for r in one['conclusions']] for one in found], [
            [(['my:fan', 'ex:needs', 'ex:Balance'], 'kb:pump-balance', P, ['o1'])],
            [(['my:reader', 'ex:needs', 'ex:Review'], 'kb:import-review', P, ['o1', 'o2'])],
            [(['my:supply', 'ex:needs', 'ex:Stop'], 'kb:supply-stop', P, ['o1'])]])
        # The stored conclusion of the ended certificate is withdrawn, and the date of the run is named.
        for one in found:
            self.assertEqual((one['as_of'], one['stored_as_of'], [r['triple'] for r in one['withdrawn']]),
                             (DAY, RUN, [['ex:pump', 'ex:mayRun', 'ex:Overspeed']]))
        self.assertEqual(digest(self.path), before)

    def test_goals_of_three_subjects(self):
        press, pump, supply, blocked = self.results(
            ('answer_goal', dict(triple=['ex:press', 'ex:needs', 'ex:Guard'], as_of=DAY)),
            ('answer_goal', dict(triple=['ex:pump', 'ex:needs', 'ex:Balance'], as_of=DAY)),
            ('answer_goal', dict(triple=['my:supply', 'ex:needs', 'ex:Stop'], observations=[SUPPLY], as_of=DAY)),
            ('answer_goal', dict(triple=['my:supply', 'ex:needs', 'ex:Stop'], as_of=DAY,
                                 observations=[SUPPLY, seen('o2', 'my:supply', 'ex:has', 'ex:Permit')])))
        self.assertEqual([one['status'] for one in (press, pump, supply, blocked)], ['contested', 'holds', 'holds', 'does_not_hold'])
        self.assertEqual(sorted(value['triple'][2] for value in press['claims'][0]['values']), ['120', '90'])
        self.assertEqual(pump['stored'], dict(as_of=RUN, holds=True, agrees=True))
        self.assertEqual(blocked['why_not'][0]['reasons'][0]['kind'], 'exception_met')

    def test_ended_statement_and_inactive_rules_are_no_evidence_at_a_date(self):
        ended, grease, paint = self.results(*[('answer_goal', dict(triple=goal, as_of=DAY)) for goal in (
            ['ex:pump', 'ex:mayRun', 'ex:Overspeed'], ['ex:pump', 'ex:needs', 'ex:Grease'], ['ex:pump', 'ex:needs', 'ex:Paint'])])
        # The date stands after the end of the certificate.
        self.assertEqual((ended['status'], ended['stored']), ('does_not_hold', dict(as_of=RUN, holds=True, agrees=False)))
        reason, = ended['why_not'][0]['reasons']
        self.assertEqual([(r['triple'], r['valid_until']) for r in reason['ended']], [(['ex:pump', 'ex:certifiedBy', 'ex:cert'], '2026-09-01')])
        self.assertEqual([(r['rule_id'], r['status'], r['valid_until']) for r in grease['inactive_rules'] + paint['inactive_rules']],
                         [('kb:old-grease', 'active', '2026-01-01'), ('kb:candidate', 'withdrawn', None)])
        self.assertEqual([one['status'] for one in (grease, paint)], ['does_not_hold'] * 2)

    def test_a_call_without_a_date_uses_each_record_and_names_its_dates(self):
        goal, case, dated = self.results(('answer_goal', dict(triple=['ex:pump', 'ex:mayRun', 'ex:Overspeed'])),
                                         ('consult_case', dict(observations=[seen('o1', 'my:unit', 'ex:certifiedBy', 'ex:cert')])),
                                         ('answer_goal', dict(triple=['ex:pump', 'ex:mayRun', 'ex:Overspeed'], as_of=RUN)))
        self.assertEqual((goal['status'], goal['as_of'], goal['ended']), ('holds', None, []))
        self.assertEqual([(row['valid_from'], row['valid_until']) for row in goal['dated']], [('2026-01-01', '2026-09-01')])
        for text in ('The question names no date.', '2026-09-01', 'validity for this question is unknown'):
            self.assertIn(text, goal['note'])
        self.assertEqual((case['as_of'], [row['triple'] for row in case['conclusions']]), (None, [['my:unit', 'ex:mayRun', 'ex:Overspeed']]))
        self.assertIn('The question names no date.', case['note'])
        self.assertEqual((dated['as_of'], dated['note']), (RUN, None))

    def test_an_earlier_date_names_what_ended_since(self):
        unit = seen('o1', 'my:unit', 'ex:certifiedBy', 'ex:cert')
        cover = record('ex:cert', 'ex:covers', 'ex:Overspeed', valid_until='2026-09-01')
        write(self.path, [*[row for row in FACTS if row['triple'][0] != 'ex:cert'], cover])
        old, now, goal = self.results(('consult_case', dict(observations=[unit], as_of=RUN)), ('consult_case', dict(observations=[unit], as_of=DAY)),
                                      ('answer_goal', dict(triple=cover['triple'], as_of=DAY)))
        may = ['my:unit', 'ex:mayRun', 'ex:Overspeed']
        self.assertEqual([r['triple'] for r in old['conclusions']], [may])
        self.assertEqual([(r['triple'], r['valid_until'], r['used_by']) for r in old['ended']], [(cover['triple'], '2026-09-01', [may])])
        self.assertEqual((now['conclusions'], now['ended']), ([], []))
        self.assertEqual((goal['status'], [r['valid_until'] for r in goal['outside_dates']], goal['unknown_terms']), ('does_not_hold', ['2026-09-01'], []))

    def test_refused_input_names_its_cause(self):
        goal = ['ex:pump', 'ex:needs', 'ex:Balance']
        texts = self.refused(
            ('consult_case', dict(observations=[VIBRATION, VIBRATION])),
            ('consult_case', dict(observations=[seen('o1', 'my:fan', 'ex:shows', 'ex:Vibration', evidence_id=None)])),
            ('consult_case', dict(observations=[])), ('consult_case', {}),
            ('answer_goal', dict(triple=['?x', *goal[1:]])), ('answer_goal', dict(triple=goal[:2])),
            ('answer_goal', dict(triple=goal, as_of='2026-13-01')), ('answer_goal', dict(triple=goal, as_of='')),
            ('answer_goal', dict(triple=goal, limit=0)), ('answer_goal', dict(triple=goal, offset=-1)),
            ('answer_goal', dict(triple=goal, offset=1)), ('answer_goal', dict(triple=goal, snapshot='0' * 64)))
        for text, part in zip(texts, ('unique text id', 'evidence_id', 'at least one observation', 'missing argument: observations',
                                      'without a variable', 'a subject, a predicate and an object', 'not a date', 'not a date',
                                      'limit must be positive', 'limit must be positive', 'restart at offset 0', 'restart at offset 0')):
            self.assertIn(part, text)

    def test_a_wrong_observation_stays_out_and_the_reply_names_it(self):
        wrong = dict(id='o2', triple=['my:fan', 'ex:shows', 'ex:Noise'])
        good, goal = [VIBRATION, seen('o3', 'my:unit', 'ex:certifiedBy', 'ex:cert')], ['my:fan', 'ex:needs', 'ex:Balance']
        case, plain, proof, alone = self.results(
            ('consult_case', dict(observations=[good[0], wrong, good[1]], as_of=DAY)), ('consult_case', dict(observations=good, as_of=DAY)),
            ('answer_goal', dict(triple=goal, observations=[wrong, VIBRATION], as_of=DAY)),
            ('answer_goal', dict(triple=goal, observations=[wrong], as_of=DAY)))
        self.assertEqual(case['conclusions'], plain['conclusions'])
        self.assertTrue(plain['conclusions'])
        self.assertEqual((case['information'], [row['field'] for row in case['missing']]), ('INCOMPLETE', ['observations[1]']))
        self.assertIn('observation o2: an origin is required', case['missing'][0]['reason'])
        self.assertNotIn('information', plain)
        self.assertEqual([(row['status'], row['information'], len(row['missing'])) for row in (proof, alone)],
                         [('holds', 'INCOMPLETE', 1), ('does_not_hold', 'INCOMPLETE', 1)])

    def test_a_field_with_a_wrong_type_or_character_names_its_observation(self):
        wrong = [dict(SUPPLY, id='o2', **fields) for fields in (dict(datatype=['x']), dict(datatype={'a': 1}), dict(datatype=5),
                                                                dict(language=['en']), dict(applicability={'a': '\ud800'}), dict(unit='\ud800'))]
        for observation, found in zip(wrong, self.results(*[('consult_case', dict(observations=[VIBRATION, row], as_of=DAY)) for row in wrong])):
            with self.subTest(observation=ascii(observation)):
                self.assertEqual([row['triple'] for row in found['conclusions']], [['my:fan', 'ex:needs', 'ex:Balance']])
                self.assertEqual([row['field'] for row in found['missing']], ['observations[1]'])
                self.assertRegex(found['missing'][0]['reason'], "observation '?o2'?: (datatype|language) is no text|UTF-8 cannot store")

    def test_server_answers_after_a_refused_call(self):
        bad, good = self.ask(('consult_case', dict(observations=[VIBRATION, VIBRATION])), ('consult_case', dict(observations=[VIBRATION])))
        self.assertEqual((bad['isError'], good['isError']), (True, False))


class PageTests(Folder):
    """case_query against the unpaged functions, on the connection of the server."""

    def setUp(self):
        super().setUp()
        facts = [record('ex:pump', 'ex:shows', f'ex:sign{i}') for i in range(7)] + FACTS
        rules = RULES + [rule(f'sign-{i}', [['?x', 'ex:shows', f'ex:sign{i}']], ['?x', 'ex:needs', 'ex:Balance']) for i in range(7)]
        write(self.path, facts, rules)
        self.db = dbopen(self.path)
        self.addCleanup(self.db.close)

    def call(self, name, today=DAY, **args):
        args = dict(as_of=DAY) | args
        validate_arguments(name, args, CASE_TOOLS)
        return case_query(self.db, name, args, lambda: catalog_revision(self.db, {})[0], today)

    def full(self, name, **args):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            if name == 'consult_case':
                return consult.consult(db, args['observations'], DAY, DAY)
            with consult.Case(db, DAY, args.get('observations'), proofs=True) as case:
                return explain.answer(case, args['triple'], DAY)

    def test_every_page_together_gives_every_row_once(self):
        calls = [('answer_goal', dict(triple=['ex:pump', 'ex:needs', 'ex:Balance'])),
                 ('answer_goal', dict(triple=['my:x', 'ex:needs', 'ex:Balance'])),
                 ('consult_case', dict(observations=[VIBRATION, *[seen(f's{i}', 'my:fan', 'ex:shows', f'ex:sign{i}') for i in range(4)],
                                                     seen('o3', 'my:orders', 'ex:hasColumn', 'ex:Tab')]))]
        for name, args in calls:
            full, names = self.full(name, **args), CASE_ROWS[name]
            count = sum(len(full[key]) for key in names)
            self.assertGreater(count, 2)
            for limit in (1, 3, count - 1, count, count + 1, 10 ** 30):
                with self.subTest(name=name, args=str(args)[:50], limit=limit):
                    joined, page, pages = {key: type(full[key])() for key in names}, None, 0
                    while page is None or page['has_more']:
                        more = dict(offset=page['next_offset'], snapshot=page['snapshot']) if page else {}
                        result = self.call(name, **args, limit=limit, **more)
                        page, pages = result['page'], pages + 1
                        self.assertEqual(result['totals'], {key: len(full[key]) for key in names})
                        self.assertEqual({k: v for k, v in result.items() if k not in (*names, 'totals', 'page')},
                                         {k: v for k, v in full.items() if k not in names})
                        for key in names:
                            joined[key].update(result[key]) if isinstance(joined[key], dict) else joined[key].extend(result[key])
                    self.assertEqual(json.dumps(joined), json.dumps({key: full[key] for key in names}))
                    self.assertEqual((pages, page['total'], page['next_offset']), (-(-count // limit), count, None))

    def test_default_page_states_its_size_and_the_total(self):
        page = self.call('answer_goal', triple=['ex:pump', 'ex:needs', 'ex:Balance'])['page']
        self.assertEqual((page['limit'], page['has_more'], page['total'] > 2), (1000, False, True))

    def test_page_after_the_last_row_is_empty(self):
        args = dict(triple=['ex:pump', 'ex:needs', 'ex:Balance'])
        first = self.call('answer_goal', **args)
        last = self.call('answer_goal', **args, offset=first['page']['total'], snapshot=first['page']['snapshot'])
        self.assertEqual((last['why'], last['facts'], last['page']['has_more'], last['status']), ([], {}, False, 'holds'))

    def test_continuation_of_another_question_date_or_file_is_refused(self):
        args = dict(triple=['ex:pump', 'ex:needs', 'ex:Balance'])
        page = self.call('answer_goal', **args, limit=2)['page']
        go = dict(offset=2, snapshot=page['snapshot'])
        self.assertEqual(self.call('answer_goal', **args, **go, limit=5)['page']['offset'], 2)
        self.assertEqual(self.call('answer_goal', **args, **go, as_of=DAY)['page']['offset'], 2)  # the same date, stated
        for changed, today in ((dict(triple=['ex:pump', 'ex:needs', 'ex:Stop']), DAY), (dict(args, as_of='2026-07-01'), DAY),
                               (dict(args, observations=[VIBRATION]), DAY), (args, '2026-10-02')):
            with self.subTest(changed=changed, today=today), self.assertRaisesRegex(ValueError, 'restart at offset 0'):
                self.call('answer_goal', today, **changed, **go)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE kb_fact SET valid_until='2026-09-15' WHERE valid_until='2026-09-01'")
        with self.assertRaisesRegex(ValueError, 'restart at offset 0'):
            self.call('answer_goal', **args, **go)

    def test_file_that_changes_during_the_call_is_refused(self):
        revisions = iter(['a', 'b'])
        with self.assertRaisesRegex(ValueError, 'database changed during the call'):
            case_query(self.db, 'answer_goal', dict(triple=['ex:pump', 'ex:needs', 'ex:Balance']), lambda: next(revisions), DAY)

    def test_connection_of_the_server_stays_read_only(self):
        before = digest(self.path)
        for observations in ([VIBRATION], [VIBRATION, VIBRATION]):
            try:
                self.call('consult_case', observations=observations)
            except ValueError:
                pass
            self.assertEqual(self.db.execute('PRAGMA query_only').fetchone()[0], 1)
            self.assertEqual(self.db.execute('SELECT count(*) FROM temp.sqlite_schema').fetchone()[0], 0)
        self.assertEqual((digest(self.path), [p.name for p in self.root.iterdir()]), (before, ['kb.sqlite3']))

    def test_database_without_a_run_answers_for_the_stated_date(self):
        path = self.root / 'fresh.sqlite3'
        write(path, run=None)
        with closing(dbopen(path)) as db:
            result = case_query(db, 'answer_goal', dict(triple=['ex:pump', 'ex:needs', 'ex:Balance']), lambda: 'r', DAY)
            case = case_query(db, 'consult_case', dict(observations=[VIBRATION]), lambda: 'r', DAY)
        self.assertEqual((result['status'], result['stored'], case['stored_as_of'], case['withdrawn']), ('holds', None, None, []))


class DefinitionTests(unittest.TestCase):
    def test_tools_need_the_rule_tables(self):
        with closing(kb([], run=False)) as db:
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.assertTrue(case_tables(names))
        self.assertFalse(case_tables(names - {'kb_inference_rule'}))

    def test_each_argument_has_a_type_and_an_example(self):
        for tool in tools_list(CASE_TOOLS):
            for key, value in tool['inputSchema']['properties'].items():
                self.assertIn('Example:', value['description'], key)
                self.assertEqual('items' in value, value['type'] == 'array', key)


@unittest.skipUnless(CASE_TOOLS.keys() <= CATALOG_TOOLS.keys(), 'kb/mcp_catalog.py does not offer the case tools')
class CatalogServerTests(Folder):
    def test_catalog_server_offers_the_tools_for_a_database_with_rules_only(self):
        write(self.path)
        plain = self.root / 'plain.sqlite3'
        with closing(sqlite3.connect(plain)) as db:
            db.executescript((ROOT / 'kb/schema.sql').read_text(encoding='utf-8'))
        config = self.root / 'catalog.json'
        config.write_text(json.dumps(dict(rules=str(self.path), plain=str(plain))), encoding='utf-8')
        goal = ['ex:pump', 'ex:needs', 'ex:Balance']
        listed, answer, case, none = exchange([ROOT / 'kb/resources.py', 'mcp', '--config', config], [
            ('list_kbs', {}), ('answer_goal', dict(kb='rules', triple=goal, limit=1)), ('consult_case', dict(kb='rules', observations=[VIBRATION])),
            ('answer_goal', dict(kb='plain', triple=goal))], cwd=self.root)
        tools = {row['kb']: set(row['tools']) & CASE_TOOLS.keys() for row in listed['structuredContent']['result'] if row['kb'] in ('rules', 'plain')}
        self.assertEqual(tools, dict(rules=set(CASE_TOOLS), plain=set()))
        answer, case = (reply['structuredContent']['result'] for reply in (answer, case))
        self.assertEqual((answer['kb'], answer['result']['status'], answer['result']['page']['has_more']), ('rules', 'holds', True))
        # The call names no date: the ended rule counts too, and dated gives its end.
        self.assertEqual(sorted(row['triple'][2] for row in case['result']['conclusions']), ['ex:Balance', 'ex:Grease'])
        self.assertIn(('kb:old-grease', '2026-01-01'), [(row.get('rule_id'), row['valid_until']) for row in case['result']['dated']])
        self.assertIn('does not support answer_goal', none['content'][0]['text'])


if __name__ == '__main__':
    unittest.main()
