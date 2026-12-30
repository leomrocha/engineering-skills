"""The passages that state one fact (src_fact_passage): load, correction, export and merge with invented records."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import ingest_loop  # noqa: E402
import load_sources  # noqa: E402
import mcp_catalog  # noqa: E402
import merge_entities  # noqa: E402
import merge_kbs  # noqa: E402
import ontology  # noqa: E402
import rdfimport  # noqa: E402
import reasoning  # noqa: E402
import row_write  # noqa: E402
import table_import  # noqa: E402
import update_kbs  # noqa: E402
import test_ingest_loop as loops  # noqa: E402
from test_ingest_loop import pid  # noqa: E402

DAY = '2026-12-24'
OLD, NEW = '2026-01-01T00:00:00.000000Z', '2026-07-01T00:00:00.000000Z'
# Passage -> document. PA1 and PA2 are two passages of one document; PE is a passage of the next edition of A.
PLACES = {'PA': 'A', 'PA2': 'A', 'PB': 'B', 'PC': 'C', 'PE': 'E'}
CRANE = ('ex:Crane', 'ex:limit', '5000')


def fact(passage, value='5000', subject='ex:Crane', **more):
    return dict(triple=[subject, 'ex:limit', value], object_kind='literal', passage_id=passage, **more)


def create(path, times=None):
    with closing(ontology.open_db(path, 'init')) as db:
        with db:
            for name in sorted(set(PLACES.values())):
                row_write.write(db, 'source_document', (name, 'Invented', 'Crane manual' if name in 'AE' else f'Report {name}'), times=times)
                row_write.write(db, 'document_edition', (f'ed:{name}', name, '1', 'manual', f'https://example.org/{name}'), times=times)
                row_write.write(db, 'document_section', (f'sec:{name}', f'ed:{name}', 'whole'), times=times)
        ontology.load(db, dict(
            passages=[dict(passage_id=p, section_id=f'sec:{d}', ordinal=n, locator=f'page {p}') for n, (p, d) in enumerate(PLACES.items())],
            domains=[dict(domain_id='general', label='General')],
            entities=[dict(entity_id=e, kind='class') for e in ('ex:Crane', 'ex:Lift')] + [dict(entity_id='ex:limit', kind='datatype_property')]))
    return path


class Facts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.path = create(self.dir / 'kb.sqlite3')

    def load(self, *facts, mode='load', path=None, **more):
        with closing(ontology.open_db(path or self.path, 'load' if mode is None else mode)) as db:
            db.write_mode = mode
            return ontology.load(db, dict(facts=list(facts), **more))

    def rows(self, sql, *values, path=None):
        with closing(sqlite3.connect(path or self.path)) as db:
            return db.execute(sql, values).fetchall()

    def execute(self, sql, *values, path=None):
        with closing(sqlite3.connect(path or self.path)) as db, db:
            db.execute(sql, values)

    def facts(self, path=None):
        return self.rows('SELECT object,passage_id,valid_from,valid_until FROM kb_fact ORDER BY object', path=path)

    def supports(self, path=None, value='5000'):
        with closing(sqlite3.connect(path or self.path)) as db:
            ident = reasoning.stored_fact_id(db, ('ex:Crane', 'ex:limit', value, 'literal', None, None))
            return [(s['passage_id'], s['status'], s['valid_until']) for s in reasoning.fact_supports(db, ident)]

    def command(self, *args, code=0):
        reply = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(self.path), '--as-of', DAY, *map(str, args)],
                               capture_output=True, text=True, env={**os.environ, 'XDG_CACHE_HOME': str(self.dir / 'cache')})
        self.assertEqual(reply.returncode, code, reply.stderr)
        return json.loads(reply.stdout or reply.stderr)

    def file(self, name, data):
        (self.dir / name).write_text(json.dumps(data))
        return self.dir / name


class Load(Facts):
    def test_each_mode_keeps_each_passage_and_a_repeated_load_adds_nothing(self):
        for mode in ('load', None, 'update'):
            with self.subTest(mode=mode):
                self.setUp()
                for passage in ('PA', 'PB', 'PC'):
                    self.load(fact(passage), mode=mode)
                self.assertEqual({p for p, *_ in self.supports()}, {'PA', 'PB', 'PC'})
                self.assertEqual(self.facts()[0][1], 'PC' if mode == 'update' else 'PA')
                before = self.rows('SELECT * FROM kb_fact'), self.rows('SELECT * FROM src_fact_passage')
                if mode != 'update':
                    self.assertEqual(self.load(*map(fact, ('PC', 'PA', 'PB')), mode=mode)['inserted'], {})
                    self.assertEqual((self.rows('SELECT * FROM kb_fact'), self.rows('SELECT * FROM src_fact_passage')), before)

    def test_a_single_passage_writes_no_row(self):
        self.load(fact('PA'))
        self.load(fact('PA', valid_until='2027-01-01', annotations=dict(confidence=.9)))
        self.assertEqual(self.rows('SELECT * FROM src_fact_passage'), [])
        self.assertEqual((self.facts(), self.supports()), ([('5000', 'PA', None, '2027-01-01')], [('PA', 'active', '2027-01-01')]))

    def test_the_dates_of_the_fact_follow_from_each_passage(self):
        cases = {'open and ended': ((None, None), (None, '2025-01-01'), ('PA', None, None)),
                 'ended, then open': ((None, '2025-01-01'), ('2024-01-01', None), ('PB', None, None)),
                 'overlap': (('2020-01-01', '2022-01-01'), ('2021-01-01', '2024-01-01'), ('PB', '2020-01-01', '2024-01-01')),
                 'touch': (('2020-01-01', '2022-01-01'), ('2022-01-01', '2024-01-01'), ('PB', '2020-01-01', '2024-01-01')),
                 'gap': (('2023-01-01', '2024-01-01'), ('2020-01-01', '2021-01-01'), ('PA', '2023-01-01', '2024-01-01'))}
        for name, (first, second, expected) in cases.items():
            with self.subTest(name):
                self.setUp()
                for passage, (start, end) in (('PA', first), ('PB', second)):
                    self.load(fact(passage, **{k: v for k, v in (('valid_from', start), ('valid_until', end)) if v}))
                self.assertEqual(self.facts(), [('5000', *expected)])
                self.assertEqual([s[2] for s in sorted(self.supports())], [first[1], second[1]])

    def current(self, day=None):
        with closing(ontology.open_db(self.path, 'read')) as db:
            ontology.use_as_of(db, day or ontology.present_day())
            return db.execute('SELECT object,passage_id FROM current_fact ORDER BY 1').fetchall()

    def test_a_later_interval_leaves_the_present_one(self):
        ended, later, last = (dict(valid_until='2990-01-01'), dict(valid_from='2992-01-01', valid_until='2993-01-01'),
                              dict(valid_from='2995-01-01'))
        for name, order in {'in order': 'ABC', 'later first': 'CBA', 'present between': 'BAC'}.items():
            with self.subTest(name):
                self.setUp()
                given = dict(A=ended, B=later, C=last)
                for source in order:
                    self.load(fact(f'P{source}', **given[source]))
                self.assertEqual(self.facts(), [('5000', 'PA', None, '2990-01-01')])
                self.assertEqual(self.current(), [('5000', 'PA')])
                self.assertEqual({s[0] for s in self.supports()}, {'PA', 'PB', 'PC'})

    def test_no_interval_holds_the_present_day(self):
        for name, first, second, expected in (
                ('two later ones', ('2995-01-01', None), ('2992-01-01', '2993-01-01'), ('PB', '2992-01-01', '2993-01-01')),
                ('an ended and a later one', ('2020-01-01', '2021-01-01'), ('2992-01-01', None), ('PB', '2992-01-01', None)),
                ('two ended ones', ('2020-01-01', '2021-01-01'), ('2010-01-01', '2011-01-01'), ('PA', '2020-01-01', '2021-01-01'))):
            with self.subTest(name):
                self.setUp()
                for passage, dates in (('PA', first), ('PB', second)):
                    self.load(fact(passage, **{k: v for k, v in zip(('valid_from', 'valid_until'), dates) if v}))
                self.assertEqual((self.facts(), self.current()), ([('5000', *expected)], []))

    def test_the_passage_of_the_fact_holds_the_present_day(self):
        self.load(fact('PA', valid_until='2992-01-01', annotations=dict(note='a')))
        self.load(fact('PB', valid_from='2990-01-01', annotations=dict(note='b')))
        self.assertEqual(self.facts(), [('5000', 'PA', None, None)])
        self.assertIn('"a"', self.rows('SELECT annotations FROM kb_fact')[0][0])

    def test_an_interval_starts_on_its_first_day_and_ends_before_its_last(self):
        self.load(fact('PA', valid_until='2990-01-01'), fact('PB', valid_from='2992-01-01'))
        for day, passage in (('2989-12-31', 'PA'), ('2990-01-01', 'PB'), ('2991-12-31', 'PB'), ('2992-01-01', 'PB')):
            with self.subTest(day), mock.patch.object(ontology, 'present_day', return_value=day), \
                    closing(ontology.open_db(self.path)) as db, db:
                ontology.settle_fact(db, self.rows('SELECT fact_id FROM kb_fact')[0][0])
                self.assertEqual(db.execute('SELECT passage_id FROM kb_fact').fetchone()[0], passage)

    def test_the_next_write_gives_the_interval_of_the_present_day(self):
        def per_record():
            with closing(ontology.open_db(self.path, 'load')) as db:
                ontology.load_per_record(db, dict(facts=[]), self.dir / 'log.jsonl')
        for name, write in {'load': self.load, 'per record': per_record}.items():
            with self.subTest(name):
                self.setUp()
                self.load(fact('PA', valid_until='2990-01-01'), fact('PB', valid_from='2992-01-01'))
                with mock.patch.object(ontology, 'present_day', return_value='2993-01-01'):
                    write()
                    self.assertEqual((self.facts(), self.current()), ([('5000', 'PB', '2992-01-01', None)], [('5000', 'PB')]))
                    before = self.rows('SELECT * FROM kb_fact')
                    write()
                    self.assertEqual(self.rows('SELECT * FROM kb_fact'), before)

    def test_reason_corrects_the_later_interval_of_an_earlier_version(self):
        self.load(fact('PA', valid_until='2990-01-01'), fact('PB', valid_from='2992-01-01'))
        self.execute("UPDATE kb_fact SET passage_id='PB',valid_from='2992-01-01',valid_until=NULL")
        self.assertEqual(self.facts(), [('5000', 'PB', '2992-01-01', None)])
        self.assertEqual(self.current(), [('5000', 'PA')])  # the view reads the interval of the date
        self.command('reason')
        self.assertEqual(self.facts(), [('5000', 'PA', None, '2990-01-01')])
        self.assertEqual(self.current(), [('5000', 'PA')])

    def test_the_end_of_one_source_ends_its_own_support(self):
        self.load(fact('PA'), fact('PB'))
        self.load(fact('PA', valid_until='2025-01-01'))
        self.assertEqual(self.facts(), [('5000', 'PB', None, None)])
        self.load(fact('PB', valid_until='2026-01-01'))
        self.assertEqual(self.facts(), [('5000', 'PB', None, '2026-01-01')])

    def test_a_wrong_record_leaves_the_other_records(self):
        self.load(fact('PA'))
        wrong = [fact('no passage'), fact('PB', status='draft'), fact('PB', status='withdrawn'), dict(fact('PB'), triple=['ex:Crane'])]
        reply = self.command('load', self.file('f.json', dict(facts=[*wrong, fact('PC')])), '--per-record', '--error-log',
                             self.dir / 'log.jsonl', code=1)
        # The wrong status and the absent object go in with a reason. PB then states the fact.
        self.assertEqual((reply['refused'], reply['incomplete'], reply['loaded']), (2, 2, dict(facts=3)))
        self.assertEqual([s[0] for s in self.supports()], ['PA', 'PB', 'PC'])
        self.assertIn('no passage', (self.dir / 'log.jsonl').read_text())
        with self.assertRaises(sqlite3.IntegrityError):
            self.load(fact('PD'), fact('no passage'))
        self.assertEqual([s[0] for s in self.supports()], ['PA', 'PB', 'PC'])

    def test_a_source_that_states_a_derived_fact_keeps_it_after_the_end_of_the_premise(self):
        premise = dict(triple=['ex:Lift', 'rdf:type', 'owl:Class'], passage_id='PA')
        rule = dict(rule_id='r', version=1, kind='kb', condition='c', action='a', passage_id='PA',
                    body=[['?x', 'rdf:type', 'owl:Class']], head=['?x', 'rdf:type', 'ex:Crane'])
        self.load(premise, rules=[rule])
        self.command('reason')
        self.load(dict(triple=['ex:Lift', 'rdf:type', 'ex:Crane'], passage_id='PB'))
        stated = "SELECT origin,passage_id FROM kb_fact WHERE object='ex:Crane'"
        self.assertEqual(self.rows(stated), [('asserted', 'PB')])
        self.assertEqual(self.rows('SELECT count(*) FROM kb_fact_trace'), [(0,)])
        self.load(dict(premise, valid_until='2025-01-01'))
        self.command('reason')
        self.assertEqual(self.rows(stated), [('asserted', 'PB')])

    def test_export_and_load_give_equal_rows(self):
        self.load(fact('PA', valid_until='2025-01-01'), fact('PB', annotations=dict(note='b')), fact('PC'), fact('PA', '700'))
        with closing(ontology.open_db(self.path)) as db, db:
            ontology.end_support(db, reasoning.stored_fact_id(db, (*CRANE, 'literal', None, None)), 'PC', DAY)
        copy = create(self.dir / 'copy.sqlite3')
        with closing(ontology.open_db(self.path, 'read')) as db:
            records, _ = ontology.export_records(db)
        self.assertEqual(len(records['facts']), 4)
        self.load(*records['facts'], path=copy)
        columns = 'fact_id,passage_id,status,valid_from,valid_until,annotations'
        for sql in (f'SELECT {columns} FROM src_fact_passage ORDER BY 1,2', 'SELECT fact_id,passage_id,valid_until,annotations FROM kb_fact ORDER BY 1'):
            self.assertEqual(self.rows(sql, path=copy), self.rows(sql))

    def test_explain_names_each_passage_and_counts_an_edition_once(self):
        self.load(fact('PA'), fact('PA2'), fact('PE'))
        ident, = self.rows('SELECT fact_id FROM kb_fact')[0]
        reply = self.command('explain', ident)
        self.assertEqual([s['passage_id'] for s in reply['steps'][0]['supports']], ['PA', 'PA2', 'PE'])
        self.assertEqual((reply['source_documents'], reply['original_documents']), (2, 1))
        self.load(fact('PB'))
        reply = self.command('explain', ident)
        self.assertEqual((reply['source_documents'], reply['original_documents']), (3, 2))


class EarlierDatabase(Facts):
    """A database without the table src_fact_passage."""
    def setUp(self):
        super().setUp()
        self.load(fact('PA'))
        with closing(sqlite3.connect(self.path)) as db:
            self.digest = ontology.rows_digest(db)
        self.execute('DROP TABLE src_fact_passage')

    def test_read_commands_work_and_change_nothing(self):
        before = self.path.read_bytes()
        ident, = self.rows('SELECT fact_id FROM kb_fact')[0]
        self.assertNotIn('supports', self.command('explain', ident)['steps'][0])
        self.command('counts')
        self.assertEqual(self.command('answer', *CRANE)['status'], 'holds')
        self.command('export-records', self.dir / 'r.json', self.dir / 'o.json')
        self.assertEqual(self.path.read_bytes(), before)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(ontology.rows_digest(db), self.digest)

    def test_the_first_write_keeps_the_first_passage_with_its_row_times(self):
        self.execute('UPDATE kb_fact SET _created_at=?,_last_updated_at=?', OLD, OLD)
        self.load(fact('PB'))
        self.assertEqual(self.supports(), [('PA', 'active', None), ('PB', 'active', None)])
        self.assertEqual(self.rows("SELECT _created_at,_last_updated_at FROM src_fact_passage WHERE passage_id='PA'"), [(OLD, OLD)])

    def test_a_writer_without_the_load_creates_the_table(self):
        self.load(dict(fact('PB'), triple=['ex:Lift', 'ex:limit', '5000']))
        self.execute('DROP TABLE src_fact_passage')
        with closing(ontology.open_db(self.path)) as db:
            merge_entities.merge_entities(db, [{'from': 'ex:Lift', 'to': 'ex:Crane', 'reason': 'same machine'}])
        self.assertEqual(self.supports(), [('PA', 'active', None), ('PB', 'active', None)])


class CorrectLiteral(Facts):
    def correct(self, passage='PA', after='500', code=0, before='5000', ident=None):
        ident = ident or self.rows('SELECT fact_id FROM kb_fact WHERE object=?', before)[0][0]
        return ident, self.command('correct-literal', self.file('c.json', dict(
            fact_id=ident, before=before, after=after, passage_id=passage, reason='misread', source_evidence='page 1')), code=code)

    def test_the_value_of_another_source_stays_with_its_id(self):
        self.load(fact('PA'), fact('PB'))
        ident, reply = self.correct()
        self.assertEqual((reply['status'], reply['kept_fact_id']), ('corrected', ident))
        self.assertEqual(self.facts(), [('500', 'PA', None, None), ('5000', 'PB', None, None)])
        self.assertEqual(self.correct()[1]['status'], 'already_corrected')
        self.load(fact('PA', '500'), fact('PB'))         # the corrected record and the record of the other source load
        self.load(fact('PA'))                            # the earlier record reopens nothing
        self.assertEqual(self.supports(), [('PB', 'active', None), ('PA', 'withdrawn', DAY)])

    def test_the_same_correction_of_the_second_source_joins_the_corrected_fact(self):
        self.load(fact('PA'), fact('PB'))
        ident, _ = self.correct()
        _, reply = self.correct('PB')
        self.assertNotIn('kept_fact_id', reply)
        self.assertEqual([(row[0], row[3]) for row in self.facts()], [('500', None), ('5000', DAY)])
        self.assertEqual([s[0] for s in self.supports(value='500')], ['PA', 'PB'])
        self.assertEqual(self.correct('PB', ident=ident)[1]['status'], 'already_corrected')

    def test_a_further_passage_of_the_fact_can_get_the_correction(self):
        self.load(fact('PA'), fact('PB'))
        self.correct('PB')
        self.assertEqual(self.facts(), [('500', 'PB', None, None), ('5000', 'PA', None, None)])

    def test_wrong_passages_and_a_single_support(self):
        self.load(fact('PA'), fact('PB', '700'))
        self.assertIn('citation', self.correct('PC', code=2)[1]['error'])
        self.assertIn('conflicts', self.correct('PA', '700', code=2)[1]['error'])
        ident, reply = self.correct()
        self.assertNotIn('kept_fact_id', reply)
        self.assertEqual(self.rows("SELECT object FROM kb_fact WHERE fact_id=?", ident), [('500',)])
        self.assertEqual(self.rows('SELECT * FROM src_fact_passage'), [])


class Correction(loops.LoopCase):
    """A corrected records file ends the support of its own source."""
    def data(self, source, *values, page=1, **more):
        return dict(entities=[dict(entity_id='ex:Crane', kind='class'), dict(entity_id='ex:limit', kind='datatype_property')],
                    facts=[fact(pid(source, n), v) for v, n in (v if isinstance(v, tuple) else (v, page) for v in values)], **more)

    def load(self, source, *values, **more):
        self.pages(source, loops.page(source), loops.page(source, 2))
        self.give(source, self.data(source, *values, **more), pages=False)
        self.run_loop()

    def by_command(self, *facts):
        with closing(ontology.open_db(self.db_path)) as db:
            return ontology.load(db, dict(facts=list(facts)))

    def current(self):
        return self.rows('SELECT object,passage_id FROM kb_fact WHERE valid_until IS NULL ORDER BY 1')

    def prepare(self, *sources):
        for source in sources:
            self.pages(source)
        self.run_loop()

    def test_a_source_of_the_load_command_keeps_the_fact(self):
        self.prepare('S1')
        self.load('S0', '5000')
        self.by_command(fact(pid('S1')))
        self.load('S0', '500')
        self.assertEqual(self.current(), [('500', pid('S0')), ('5000', pid('S1'))])
        self.assertEqual([line['status'] for line in self.error_lines()], ['note'])

    def test_a_correction_leaves_the_support_of_the_present_day_before_a_later_one(self):
        self.prepare('S1', 'S2')
        self.load('S0', '5000')
        self.by_command(fact(pid('S1'), valid_until='2990-01-01'), fact(pid('S2'), valid_from='2992-01-01'))
        self.load('S0', '500')
        self.assertEqual(self.rows("SELECT passage_id,valid_from,valid_until FROM kb_fact WHERE object='5000'"),
                         [(pid('S1'), None, '2990-01-01')])
        line, = self.error_lines()
        self.assertEqual(line['status'], 'note')
        self.assertIn(pid('S1'), line['error'])

    def test_the_log_names_a_passage_that_states_the_fact_from_a_later_day(self):
        self.prepare('S1')
        self.load('S0', '5000')
        self.by_command(fact(pid('S1'), valid_from='2992-01-01'))
        self.load('S0', '500')
        self.assertEqual(self.rows("SELECT passage_id,valid_from FROM kb_fact WHERE object='5000'"), [(pid('S1'), '2992-01-01')])
        self.assertEqual([line['status'] for line in self.error_lines()], ['replaced', 'note'])
        self.assertIn(f"{pid('S1')} states this fact from 2992-01-01", self.error_lines()[1]['error'])

    def test_the_start_of_the_loop_corrects_the_later_interval_of_an_earlier_version(self):
        self.prepare('S1')
        self.load('S0', '5000')
        self.by_command(fact(pid('S0'), valid_until='2990-01-01'), fact(pid('S1'), valid_from='2992-01-01'))
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE kb_fact SET passage_id=?,valid_from='2992-01-01',valid_until=NULL", (pid('S1'),))
        self.run_loop()
        self.assertEqual(self.rows('SELECT passage_id,valid_until FROM kb_fact'), [(pid('S0'), '2990-01-01')])

    def test_a_source_of_another_work_folder_keeps_the_fact(self):
        self.load('S0', '5000')
        first, self.work = self.work, self.dir / 'second'
        for name in ('pages', 'records'):
            (self.work / name).mkdir(parents=True)
        self.load('S1', '5000')
        self.work = first
        self.load('S0', '500')
        self.assertEqual(self.current(), [('500', pid('S0')), ('5000', pid('S1'))])

    def test_a_work_folder_of_an_earlier_version_holds_the_other_source(self):
        self.load('S0', '5000')
        self.load('S1', '5000')
        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute('DROP TABLE src_fact_passage')
        self.load('S0', '500')
        self.assertEqual(self.current(), [('500', pid('S0')), ('5000', pid('S1'))])

    def test_three_sources_end_one_after_the_other(self):
        for source in ('S0', 'S1', 'S2'):
            self.load(source, '5000')
        for source, left in (('S0', 'S1'), ('S1', 'S2')):
            self.load(source, '500')
            self.assertEqual(self.current()[1:], [('5000', pid(left))])
        self.load('S2', '500')
        self.assertEqual(self.current(), [('500', pid('S0'))])
        self.assertEqual(self.rows("SELECT count(*) FROM src_fact_passage WHERE status='active'"), [(3,)])

    def test_two_passages_of_one_source(self):
        self.load('S0', '5000', ('5000', 2))
        self.assertEqual(self.rows('SELECT count(*) FROM src_fact_passage'), [(2,)])
        self.load('S0', '500', ('5000', 2))
        self.assertEqual(self.current(), [('500', pid('S0')), ('5000', pid('S0', 2))])
        self.load('S0', '500', ('500', 2))
        self.assertEqual(self.current(), [('500', pid('S0'))])

    def test_a_corrected_passage_takes_the_place_of_the_earlier_passage(self):
        self.load('S0', '5000')
        self.load('S0', '5000', page=2)
        self.assertEqual(self.current(), [('5000', pid('S0', 2))])
        self.assertEqual(self.rows("SELECT passage_id FROM src_fact_passage WHERE status='withdrawn'"), [(pid('S0'),)])
        self.load('S0', '5000')
        self.assertEqual(self.current(), [('5000', pid('S0'))])

    def test_a_return_to_the_first_value_reopens_the_support_of_this_source_only(self):
        self.load('S0', '5000')
        self.load('S1', '5000')
        self.load('S1', '500')
        for value in ('500', '5000'):
            self.load('S0', value)
        self.assertEqual(self.current(), [('500', pid('S1')), ('5000', pid('S0'))])

    def test_a_correction_that_does_not_load_ends_no_support(self):
        self.load('S0', '5000')
        self.load('S1', '5000')
        self.load('S0', ('500', 9))
        self.assertEqual(self.current(), [('5000', pid('S0'))])
        self.load('S0', '500', ('5000', 9))         # the file still states the fact, in a record that did not load
        self.assertIn('5000', [value for value, _ in self.current()])
        self.assertEqual(self.rows("SELECT count(*) FROM src_fact_passage WHERE status='withdrawn'"), [(0,)])

    def test_a_stop_between_the_load_and_the_correction(self):
        self.load('S0', '5000')
        self.load('S1', '5000')
        self.give('S0', self.data('S0', '500'), pages=False)
        with mock.patch.object(ingest_loop.Loop, 'replace_corrected', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_loop()
        self.run_loop()
        self.assertEqual(self.current(), [('500', pid('S0')), ('5000', pid('S1'))])

    def test_a_new_source_makes_a_fact_current_that_an_earlier_version_ended(self):
        self.load('S0', '5000')
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE kb_fact SET valid_until='2026-01-01'")
        self.load('S1', '5000')
        self.assertEqual(self.current(), [('5000', pid('S1'))])


class Batches(Facts):
    def batch(self, source, records=None):
        listing = self.dir / f'{source}.jsonl'
        (self.dir / f'{source}.txt').write_text(f'Manual {source}. The crane carries 5000 kg.\n')
        listing.write_text(json.dumps(dict(id=source, path=f'{source}.txt', title=f'Manual {source}', edition='1', language='en')) + '\n')
        out = self.dir / f'batch-{source}'
        load_sources.prepare_batch(listing, source, out, 'r1')
        (out / 'records.json').write_text(json.dumps(dict(facts=records or [fact(f'psg:{source}:0001')])))
        load_sources.mark_batch_ready(out)
        return out

    def run_batch(self, batch):
        return load_sources.import_batch(batch, self.path, 'r1')['status']

    def test_two_batches_state_one_fact_and_repeat(self):
        batches = [self.batch(source) for source in ('T1', 'T2', 'T3')]
        for batch in batches * 2:
            self.assertEqual(self.run_batch(batch), 'complete')
        self.assertEqual([s[0] for s in self.supports()], [f'psg:T{n}:0001' for n in (1, 2, 3)])
        with closing(ontology.open_db(self.path)) as db, db:
            ontology.end_support(db, self.rows('SELECT fact_id FROM kb_fact')[0][0], 'psg:T1:0001', DAY)
        for batch in batches[1:]:
            self.assertEqual(self.run_batch(batch), 'complete')
        with self.assertRaisesRegex(ValueError, 'target_invalid'):
            self.run_batch(batches[0])
        self.assertEqual(self.facts(), [('5000', 'psg:T2:0001', None, None)])

    def test_a_batch_loads_a_record_with_an_error_and_a_later_load_completes_it(self):
        good = fact('psg:T1:0001')
        absent = {k: v for k, v in fact('', value='carries').items() if k != 'passage_id'}
        batch = self.batch('T1', [good, absent, dict(good, object_kind='text'), dict(good, passage_id='psg:T2:0001')])
        found = load_sources.inspect_batch(batch)
        self.assertEqual([(row['index'], row['field']) for row in found['incomplete_records']], [(1, None), (2, 'object_kind')])
        self.assertEqual([row['index'] for row in found['refused_records']], [3])
        self.assertEqual([self.run_batch(batch), self.run_batch(batch)], ['complete_with_refusals'] * 2)
        wrong = "SELECT count(*) FROM kb_fact WHERE check_errors IS NOT NULL"
        self.assertEqual((len(self.facts()), self.rows(wrong)), (3, [(2,)]))
        self.load(dict(absent, passage_id='psg:T1:0001'))
        self.assertEqual(self.rows(wrong), [(1,)])
        self.assertEqual(self.run_batch(batch), 'complete_with_refusals')

    def test_the_receipt_of_the_first_batch_keeps_its_digest(self):
        first = self.batch('T1')
        self.run_batch(first)
        before = json.loads((first / 'batch.json').read_text())['import_targets']
        self.execute('DROP TABLE src_fact_passage')                     # the database and the receipt of an earlier version
        self.run_batch(self.batch('T2'))
        self.run_batch(first)
        self.assertEqual(json.loads((first / 'batch.json').read_text())['import_targets'], before)


class Merges(Facts):
    def setUp(self):
        super().setUp()
        self.other = create(self.dir / 'other.sqlite3')

    def update(self, installed='2026-06-01T00:00:00Z'):
        return update_kbs.update(self.path, self.other, installed, now='2026-08-01T10:20:30.400000Z')

    def times(self, path, time=OLD, table='kb_fact', where='1'):
        self.execute(f'UPDATE {table} SET _created_at=?,_last_updated_at=? WHERE {where}', OLD, time, path=path)

    def test_update_kbs_keeps_the_passage_of_the_user_and_of_the_package(self):
        self.load(fact('PA'))
        self.load(fact('PB'), path=self.other)
        self.times(self.path)
        self.times(self.other, NEW)
        for path in (self.path, self.other):
            self.execute('DROP TABLE src_fact_passage', path=path)
        result = self.update()
        self.assertEqual((self.supports(), result['conflicts']), ([('PA', 'active', None), ('PB', 'active', None)], []))
        before = self.rows('SELECT * FROM kb_fact'), self.rows('SELECT * FROM src_fact_passage')
        result = self.update(result['next_installed_at'])
        self.assertEqual((self.rows('SELECT * FROM kb_fact'), self.rows('SELECT * FROM src_fact_passage')), before)
        self.assertEqual((result['totals']['added'], result['totals']['updated'], result['conflicts']), (0, 0, []))

    def test_update_kbs_takes_the_correction_of_the_package_and_keeps_the_user_passage(self):
        for path in (self.path, self.other):
            self.load(fact('PA'), path=path)
        self.load(fact('PC'))
        with closing(ontology.open_db(self.other)) as db, db:
            ontology.end_support(db, self.rows('SELECT fact_id FROM kb_fact')[0][0], 'PA', DAY)
        for path in (self.path, self.other):
            self.times(path)
        self.times(self.path, table='src_fact_passage')
        self.times(self.other, NEW, 'src_fact_passage')
        self.update()
        self.assertEqual(self.supports(), [('PC', 'active', None), ('PA', 'withdrawn', DAY)])
        self.assertEqual(self.facts(), [('5000', 'PC', None, None)])

    def test_update_kbs_keeps_the_correction_of_the_user(self):
        for path in (self.path, self.other):
            self.load(fact('PA'), fact('PB'), path=path)
            self.times(path)
            self.times(path, table='src_fact_passage')
        with closing(ontology.open_db(self.path)) as db, db:
            ontology.end_support(db, self.rows('SELECT fact_id FROM kb_fact')[0][0], 'PA', DAY)
        result = self.update()
        self.assertEqual(self.supports(), [('PB', 'active', None), ('PA', 'withdrawn', DAY)])
        self.assertEqual([c['table'] for c in result['conflicts']], ['src_fact_passage'])

    def test_update_kbs_leaves_out_a_support_whose_passage_the_user_lacks(self):
        self.load(fact('PA'))
        self.load(fact('PA'), fact('PB'), path=self.other)
        self.execute("DELETE FROM src_source_passage WHERE passage_id='PB'")
        self.times(self.other, table='src_source_passage')
        result = self.update()
        self.assertEqual([s[0] for s in self.supports()], ['PA'])
        self.assertEqual((result['tables']['src_fact_passage']['deleted_by_user'], result['foreign_key_problems']), (1, []))

    def test_merge_kbs_keeps_the_passages_of_both_files(self):
        self.load(fact('PA', valid_from='2020-01-01'), fact('PB', '700'))
        self.load(fact('PB', valid_until='2025-01-01'), fact('PC'), fact('PB', '700'), path=self.other)
        output = self.path
        result = merge_kbs.merge(self.path, self.other)
        self.assertEqual([c for c in result['conflicts'] if 'fact' in c['table']], [])
        self.assertEqual(sorted(self.supports(output)), [('PA', 'active', None), ('PB', 'active', '2025-01-01'), ('PC', 'active', None)])
        self.assertEqual(self.facts(output), [('5000', 'PA', None, None), ('700', 'PB', None, None)])
        self.assertEqual(result['foreign_key_problems'], [])

    def test_merge_kbs_does_not_end_an_active_support_with_a_withdrawn_one(self):
        self.load(fact('PA'), fact('PB'))
        self.load(fact('PA'), fact('PB'), path=self.other)
        with closing(ontology.open_db(self.other)) as db, db:
            ontology.end_support(db, self.rows('SELECT fact_id FROM kb_fact')[0][0], 'PB', DAY)
        output = self.path
        result = merge_kbs.merge(self.path, self.other)
        self.assertEqual(self.supports(output), [('PA', 'active', None), ('PB', 'active', None)])
        self.assertEqual([c['table'] for c in result['conflicts']], ['src_fact_passage'])

    def test_merge_entities_moves_each_support(self):
        lift = [dict(fact(p, value), triple=['ex:Lift', 'ex:limit', value]) for p, value in (('PB', '5000'), ('PC', '5000'), ('PB', '80'), ('PC', '80'))]
        self.load(fact('PA'), *lift)
        with closing(ontology.open_db(self.path)) as db:
            total, skipped = merge_entities.merge_entities(db, [{'from': 'ex:Lift', 'to': 'ex:Crane', 'reason': 'same machine'}])
        self.assertEqual((total['moved'], total['withdrawn'], skipped), (1, 1, []))
        self.assertEqual([s[0] for s in self.supports()], ['PA', 'PB', 'PC'])
        self.assertEqual([s[0] for s in self.supports(value='80')], ['PB', 'PC'])
        self.assertEqual(self.rows('PRAGMA foreign_key_check'), [])


class FileCheck(loops.LoopCase):
    """load, reason and the ingest loop keep the passed file check of the database for the server."""
    def setUp(self):
        super().setUp()
        self.cache = self.dir / 'cache'
        change = mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.cache))
        change.start()
        self.addCleanup(change.stop)

    def command(self, script, *args, code=0):
        reply = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / script), '--db', str(self.db_path), *map(str, args)],
                               capture_output=True, text=True)
        self.assertEqual(reply.returncode, code, reply.stderr)
        return reply

    def records(self, *facts):
        path = self.dir / 'records.json'
        path.write_text(json.dumps(dict(entities=[dict(entity_id='ex:Crane', kind='class')], facts=list(facts))))
        return path

    def loop(self):
        return self.command('ingest_loop.py', '--work', self.work, '--source-list', self.list, '--error-log', self.errors, '--once')

    def is_kept(self):
        return mcp_catalog.read_passed_check(self.db_path) == mcp_catalog.passed_check(mcp_catalog.catalog_file_stamp(self.db_path))

    def test_load_reason_and_the_loop_keep_the_check(self):
        self.assertFalse(self.is_kept())
        self.assertIs(json.loads(self.command('ontology.py', 'load', self.records()).stdout)['file_checked'], True)
        self.assertTrue(self.is_kept())
        self.assertIs(json.loads(self.command('ontology.py', '--as-of', DAY, 'reason').stdout)['file_checked'], True)
        self.assertTrue(self.is_kept())
        for source in ('S0', 'S1', 'S2'):
            self.give(source, loops.records(source))
        self.assertEqual(self.loop().stdout.count('"file_checked": true'), 1)
        self.assertTrue(self.is_kept())

    def test_one_loop_run_with_several_files_checks_one_time_and_an_unchanged_file_no_time(self):
        for source in ('S0', 'S1', 'S2'):
            self.give(source, loops.records(source))
        args = ['--db', self.db_path, '--work', self.work, '--source-list', self.list, '--error-log', self.errors, '--once']
        with mock.patch.object(mcp_catalog, 'store_file_check', wraps=mcp_catalog.store_file_check) as store, \
                mock.patch('builtins.print'):
            ingest_loop.main(list(map(str, args)))
            self.assertEqual(store.call_count, 1)
            self.assertIs(ontology.keep_file_check(self.db_path), True)
            self.assertEqual(store.call_count, 1)

    def test_a_restart_repeats_no_check_and_another_change_time_does(self):
        self.command('ontology.py', 'load', self.records())
        target = mcp_catalog.passed_check_file(self.db_path)
        good = json.loads(target.read_text())
        for part, checks in ((0, 0), (-1, 1)):      # the device number, and the change time of the inode
            row = json.loads(json.dumps(good))
            row['stamp'][0][part] += 1
            target.write_text(json.dumps(row))
            with self.subTest(part=part), mock.patch.object(mcp_catalog, 'store_file_check', wraps=mcp_catalog.store_file_check) as store:
                self.assertIs(ontology.keep_file_check(self.db_path), True)
                self.assertEqual(store.call_count, checks)

    def test_a_refused_record_leaves_the_check_of_the_loaded_records(self):
        reply = self.command('ontology.py', 'load', self.records(fact('no passage')), '--per-record', '--error-log', self.errors, code=1)
        self.assertIs(json.loads(reply.stdout)['file_checked'], True)
        self.assertTrue(self.is_kept())

    def test_a_failed_load_keeps_no_check(self):
        self.command('ontology.py', 'load', self.records(fact('no passage')), code=2)
        self.assertFalse(self.cache.exists())

    def test_a_cache_folder_without_access_fails_no_load(self):
        self.cache.write_text('a file in the place of the folder')
        reply = self.command('ontology.py', 'load', self.records())
        self.assertIs(json.loads(reply.stdout)['file_checked'], False)
        self.assertEqual(reply.stderr.count('file_check'), 1)
        self.assertEqual(self.rows("SELECT count(*) FROM kb_entity WHERE entity_id='ex:Crane'"), [(1,)])

    def test_a_broken_reference_fails_no_load(self):
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('f','ex:a','ex:b','ex:c','entity','asserted','absent')")
        reply = self.command('ontology.py', 'load', self.records())
        self.assertIs(json.loads(reply.stdout)['file_checked'], False)
        self.assertIn('broken source or KB reference', reply.stderr)
        self.assertFalse(self.is_kept())


class Imports(Facts):
    TABLE = 'subject_id\tpredicate_id\tobject_id\tmapping_justification\n{}'
    ROW = 'q:A\tskos:exactMatch\tx:9\tsemapv:ManualMappingCuration\n'

    def import_table(self, name, rows):
        path = self.dir / f'{name}.tsv'
        path.write_text(self.TABLE.format(rows))
        return table_import.import_source(self.path, self.dir / 'out', *self.entry(name, path))

    def test_the_new_import_of_one_table_ends_its_own_support(self):
        section = "SELECT fact_id,passage_id FROM kb_fact WHERE predicate='skos:exactMatch'"
        with closing(ontology.open_db(self.path)) as db:
            for name in 'AB':
                staged = [dict(triple=['q:A', 'skos:exactMatch', 'x:9'], passage_id=f'P{name}')]
                ontology.load(db, dict(facts=staged))
            for statement in table_import.STAGING:
                db.execute(statement)
            self.assertEqual(table_import.close_stale(db, 'sec:A', DAY, {})[0], 1)
            self.assertEqual(table_import.close_stale(db, 'sec:A', DAY, {})[0], 0)
            self.assertEqual([row[1] for row in db.execute(section)], ['PB'])
            ident = db.execute(section).fetchone()[0]
            self.assertEqual(table_import.update_annotations(db, 'sec:B', [(ident, dict(annotations=dict(confidence=.5)))])[0][0], 'page PB')
            self.assertEqual(table_import.close_stale(db, 'sec:B', DAY, {})[0], 1)
        self.assertEqual(self.rows('SELECT valid_until,annotations FROM kb_fact'), [(DAY, '{"confidence":0.5}')])

    def test_two_rdf_files_state_one_fact(self):
        text = '@prefix ex: <http://example.org/> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\nex:Bolt rdfs:subClassOf ex:Part .\n'
        for name in 'AB':
            (self.dir / f'{name}.ttl').write_text(text)
            for _ in range(2):
                rdfimport.write(self.path, self.dir / f'{name}.ttl', f'sec:{name}')
        self.assertEqual(self.rows("SELECT count(*),count(DISTINCT s.section_id) FROM src_fact_passage f JOIN src_source_passage s USING(passage_id) "
                                   "JOIN kb_fact k USING(fact_id) WHERE k.predicate='rdfs:subClassOf'"), [(2, 2)])

    def test_the_language_of_one_rdf_file_closes_its_own_support(self):
        with closing(ontology.open_db(self.path)) as db, db:
            ontology.load(db, dict(facts=[fact('PA'), fact('PB')]))
            self.assertEqual(rdfimport._close_untagged_facts(db, [fact('PA', language='en')], 'sec:A', DAY), 1)
        self.assertEqual(self.facts(), [('5000', 'PB', None, None)])


if __name__ == '__main__':
    unittest.main()
