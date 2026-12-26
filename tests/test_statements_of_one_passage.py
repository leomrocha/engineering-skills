"""Several statements of one fact in one passage: load, correction, merge of files and merge of entities. Invented records."""
from contextlib import closing
import json
import sqlite3
import unittest

from test_fact_sources import DAY, Facts, create, fact
import consult
import explain
import merge_entities
import merge_kbs
import ontology
import reasoning
import update_kbs

A = {'applicability': {'medium': 'water'}}
B = {'applicability': {'medium': 'oil'}}


class Statements(Facts):
    def rows_of(self, path=None):
        with closing(sqlite3.connect(path or self.path)) as db:
            ident = reasoning.stored_fact_id(db, ('ex:Crane', 'ex:limit', '5000', 'literal', None, None))
            return [(s['passage_id'], s['status'], s['valid_from'], s['valid_until'], json.loads(s['annotations'] or '{}').get('applicability'))
                    for s in reasoning.fact_supports(db, ident)]

    def store(self, *facts, mode='load'):
        with closing(ontology.open_db(self.path, mode)) as db:
            return ontology.load(db, dict(facts=list(facts)))

    def current(self, day):
        with closing(ontology.open_db(self.path)) as db:
            ontology.use_as_of(db, day)
            return db.execute("SELECT passage_id,valid_from,valid_until FROM current_fact WHERE object='5000'").fetchall()

    def test_a_renewed_interval_of_the_same_passage_is_a_further_statement(self):
        first = fact('PA', valid_from='2010-01-01', valid_until='2015-01-01')
        for mode in ('load', None):
            with self.subTest(mode=mode):
                self.path.unlink()
                create(self.path)
                self.store(first)
                if mode:
                    reply = self.store(fact('PA', valid_from='2020-01-01'))
                    self.assertEqual((reply['inserted'], reply['skipped']), ({'src_fact_passage': 2}, {}))
                else:
                    with closing(sqlite3.connect(self.path)) as db:
                        ontology.load(db, dict(facts=[fact('PA', valid_from='2020-01-01')]))
                self.assertEqual({r[2:4] for r in self.rows_of()}, {('2010-01-01', '2015-01-01'), ('2020-01-01', None)})
                self.assertEqual([self.current(day) for day in ('2012-01-01', '2017-01-01', '2021-01-01')],
                                 [[('PA', '2010-01-01', '2015-01-01')], [], [('PA', '2020-01-01', None)]])

    def test_a_later_end_from_the_same_start_is_a_further_statement(self):
        self.store(fact('PA', valid_from='2010-01-01', valid_until='2015-01-01'))
        reply = self.store(fact('PA', valid_from='2010-01-01', valid_until='2020-01-01'))
        self.assertNotIn('skipped_dates', reply)
        self.assertEqual({r[3] for r in self.rows_of()}, {'2015-01-01', '2020-01-01'})
        self.assertEqual(len(self.current('2018-01-01')), 1)

    def test_the_reply_names_the_dates_that_a_stored_statement_does_not_take(self):
        self.store(fact('PA', valid_from='2010-01-01', valid_until='2020-01-01'))
        reply = self.store(fact('PA', valid_from='2014-01-01', valid_until='2020-01-01'))
        row, = reply['skipped_dates']
        self.assertEqual((row['passage_id'], row['stored']['valid_from'], row['record']['valid_from']), ('PA', '2010-01-01', '2014-01-01'))
        self.assertEqual(len(self.rows_of()), 1)

    def test_a_repeated_load_adds_nothing(self):
        records = fact('PA', valid_from='2010-01-01', valid_until='2015-01-01'), fact('PA', valid_from='2020-01-01'), fact('PA', valid_from='2015-01-01', valid_until='2016-01-01')
        self.store(*records)
        before = self.rows_of()
        self.assertEqual(len(before), 3)
        reply = self.store(*records)
        self.assertEqual((reply['inserted'], reply['skipped']['kb_fact'], self.rows_of()), ({}, 3, before))

    def test_two_conditions_of_one_passage_stay_two_statements(self):
        self.store(fact('PA', annotations=A))
        self.store(fact('PA', annotations=B))
        self.assertEqual([r[4] for r in self.rows_of()], [A['applicability'], B['applicability']])
        # Another note is no other condition: the stored statement stays.
        self.store(fact('PA', annotations={**A, 'note': 'x'}))
        self.assertEqual(len(self.rows_of()), 2)

    def test_a_value_stated_for_two_conditions_keeps_the_conflict_and_names_both(self):
        with closing(ontology.open_db(self.path, 'load')) as db:
            ontology.load(db, dict(facts=[
                dict(triple=['ex:limit', 'rdf:type', 'owl:FunctionalProperty'], passage_id='PA'),
                fact('PA', annotations=A), fact('PA', annotations=B), fact('PB', value='7000', annotations=B)], rules=[dict(
                    rule_id='has', version=1, kind='kb', condition='c', action='a', passage_id='PA', stratum=0, priority=0,
                    body=[['?c', 'ex:limit', '5000', 'literal']], head=['?c', 'ex:state', 'ex:Limited'])]))
        for day in (None, DAY):
            with self.subTest(day=day), closing(ontology.open_db(self.path)) as db:
                with consult.Case(db, day, proofs=True) as case:
                    conflicts = reasoning.find_value_conflicts(case.db, dict.fromkeys(reasoning.ONE_VALUE, 1))
                    reply = explain.answer(case, ['ex:Crane', 'ex:state', 'ex:Limited'])
                stated, = [f for f in reply['facts'].values() if f['triple'][1] == 'ex:limit' and f['triple'][2] == '5000']
                self.assertEqual(stated['applicability'], {'medium': ['water', 'oil']})
                self.assertEqual([s['applicability']['medium'] for s in stated['supports']], ['water', 'oil'])
                self.assertEqual((sorted(v['object'] for v in conflicts[0]['values']), reply['why'][0]['conditions_state']),
                                 (['5000', '7000'], 'MIXED'))

    def test_an_answer_counts_the_documents_of_every_passage_of_a_fact(self):
        self.store(fact('PA'), fact('PB'), fact('PC', valid_until='2020-01-01'))
        for day, documents in ((None, ['A', 'B', 'C']), (DAY, ['A', 'B'])):
            with self.subTest(day=day), closing(ontology.open_db(self.path)) as db, consult.Case(db, day, proofs=True) as case:
                reply = explain.answer(case, ['ex:Crane', 'ex:limit', '5000'])
                self.assertEqual((reply['documents'], reply['source_documents']), (documents, len(documents)))

    def test_a_record_without_an_end_opens_no_ended_statement_and_the_reply_names_it(self):
        self.store(fact('PA', valid_until='2015-01-01'))
        reply = self.store(fact('PA'))
        self.assertEqual(self.rows_of(), [('PA', 'active', None, '2015-01-01', None)])
        closed, = reply['closed_statements']
        self.assertEqual((closed['passage_id'], closed['valid_from'], closed['valid_until']), ('PA', None, '2015-01-01'))
        self.assertNotIn('closed_statements', self.store(fact('PB')))

    def test_a_withdrawn_statement_takes_no_record(self):
        self.store(fact('PA'), fact('PB'))
        self.store(fact('PA', status='withdrawn', valid_until='2020-01-01'), mode='update')
        self.store(fact('PA', valid_from='2021-01-01'))
        self.assertEqual([r[:2] for r in self.rows_of()], [('PB', 'active'), ('PA', 'withdrawn')])

    def test_the_end_of_a_passage_ends_each_open_statement(self):
        self.store(fact('PA', valid_from='2010-01-01', valid_until='2015-01-01'), fact('PA', valid_from='2020-01-01'))
        with closing(ontology.open_db(self.path, 'load')) as db, db:
            ident = db.execute('SELECT fact_id FROM kb_fact').fetchone()[0]
            self.assertIsNone(ontology.end_support(db, ident, 'PA', '2024-01-01', status='active'))
        self.assertEqual(sorted(r[2:4] for r in self.rows_of()), [('2010-01-01', '2015-01-01'), ('2020-01-01', '2024-01-01')])
        self.assertEqual(self.current('2025-01-01'), [])

    def test_a_database_with_the_earlier_key_keeps_its_rows(self):
        self.store(fact('PA'), fact('PB', valid_until='2030-01-01'))
        with closing(sqlite3.connect(self.path)) as db, db:
            rows = db.execute('SELECT fact_id,passage_id,status,valid_from,valid_until,annotations,_created_at,_last_updated_at FROM src_fact_passage').fetchall()
            db.execute('DROP TABLE src_fact_passage')
            db.execute('CREATE TABLE src_fact_passage(fact_id TEXT NOT NULL,passage_id TEXT NOT NULL,status TEXT NOT NULL,valid_from TEXT,'
                       'valid_until TEXT,annotations TEXT,_created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(fact_id,passage_id))')
            db.executemany('INSERT INTO src_fact_passage VALUES(?,?,?,?,?,?,?,?)', rows)
        before = self.rows_of()
        self.assertEqual(len(before), 2)
        self.store(fact('PB', valid_from='2031-01-01'))
        self.assertEqual([r for r in self.rows_of() if r in before], before)
        self.assertEqual(len(self.rows_of()), 3)

    def test_both_merges_of_files_keep_each_statement(self):
        self.store(fact('PA', valid_from='2010-01-01', valid_until='2015-01-01'), fact('PB'))
        for name in ('merge', 'update'):
            with self.subTest(name):
                other, into = self.dir / f'{name}.sqlite3', self.dir / f'{name}-into.sqlite3'
                into.write_bytes(self.path.read_bytes())
                create(other)
                with closing(ontology.open_db(other, 'load')) as db:
                    ontology.load(db, dict(facts=[fact('PA', valid_from='2010-01-01', valid_until='2015-01-01'), fact('PA', valid_from='2020-01-01')]))
                if name == 'merge':
                    result = merge_kbs.merge(into, other)
                else:
                    result = update_kbs.update(into, other, '2020-01-01T00:00:00Z')
                self.assertEqual({r[:1] + r[2:4] for r in self.rows_of(into)},
                                 {('PA', '2010-01-01', '2015-01-01'), ('PA', '2020-01-01', None), ('PB', None, None)}, result)


class MergeEntities(Facts):
    def merge(self, **more):
        with closing(ontology.open_db(self.path, 'load')) as db:
            return merge_entities.merge_entities(db, [{'from': 'ex:Lift', 'to': 'ex:Crane', 'reason': 'same machine', **more}])

    def current(self):
        with closing(ontology.open_db(self.path)) as db:
            ontology.use_as_of(db, DAY)
            return db.execute('SELECT subject,predicate,object FROM current_fact ORDER BY 1,2,3').fetchall()

    def test_the_current_claim_of_the_same_passage_stays_after_an_ended_one(self):
        for ended, open_ in (('ex:Crane', 'ex:Lift'), ('ex:Lift', 'ex:Crane')):
            with self.subTest(ended=ended):
                self.path.unlink()
                create(self.path)
                self.load(fact('PA', subject=ended, valid_until='2020-01-01'), fact('PA', subject=open_))
                total, skipped = self.merge()
                self.assertEqual((total['withdrawn'], total['joined'], skipped), (1, 1, []))
                self.assertEqual(self.current(), [('ex:Crane', 'ex:limit', '5000')])

    def test_an_equal_statement_joins_nothing(self):
        self.load(fact('PA'), fact('PA', subject='ex:Lift'))
        total, _ = self.merge()
        self.assertEqual((total['withdrawn'], total['joined']), (1, 0))

    def link(self, predicate, first='ex:Lift', second='ex:Crane'):
        return dict(triple=[first, predicate, second], passage_id='PB')

    def test_a_statement_that_the_two_differ_stops_the_item(self):
        for predicate in ('owl:differentFrom', 'owl:disjointWith'):
            for pair in (('ex:Lift', 'ex:Crane'), ('ex:Crane', 'ex:Lift')):
                with self.subTest(predicate=predicate, pair=pair):
                    self.path.unlink()
                    create(self.path)
                    self.load(self.link(predicate, *pair))
                    total, (item,) = self.merge()
                    self.assertEqual(total['merged'], 0)
                    self.assertIn(f'the passage PB states {pair[0]} {predicate} {pair[1]}', item['error'])
                    total, skipped = self.merge(despite='the source compares two editions')
                    self.assertEqual((total['merged'], total['self_facts'], skipped), (1, [[pair[0], predicate, pair[1]]], []))
                    self.assertEqual(self.current(), [])
                    reasons = self.rows("SELECT reason FROM hist_record_withdrawal WHERE table_name='kb_fact'")
                    self.assertEqual(reasons, [('merge of ex:Lift into ex:Crane: same machine (despite: the source compares two editions)',)])

    def test_a_list_of_different_members_stops_the_item(self):
        chain = [('ex:all', 'rdf:type', 'owl:AllDifferent'), ('ex:all', 'owl:distinctMembers', 'ex:l1'), ('ex:l1', 'rdf:first', 'ex:Lift'),
                 ('ex:l1', 'rdf:rest', 'ex:l2'), ('ex:l2', 'rdf:first', 'ex:Crane'), ('ex:l2', 'rdf:rest', 'rdf:nil')]
        self.load(*(self.link(p, s, o) for s, p, o in chain))
        for more in ({}, dict(despite='a reason')):
            total, (item,) = self.merge(**more)
            self.assertEqual(total['merged'], 0)
            self.assertIn('ex:all', item['error'])

    def test_a_link_between_the_two_leaves_and_an_earlier_self_fact_moves(self):
        self.load(self.link('rdfs:subClassOf'), self.link('ex:near', 'ex:Lift', 'ex:Lift'))
        total, _ = self.merge()
        self.assertEqual((total['self_facts'], total['moved']), ([['ex:Lift', 'rdfs:subClassOf', 'ex:Crane']], 1))
        self.assertEqual(self.current(), [('ex:Crane', 'ex:near', 'ex:Crane')])

    def test_a_withdrawn_statement_of_a_difference_stops_nothing(self):
        self.load(self.link('owl:differentFrom'))
        self.load(dict(self.link('owl:differentFrom'), status='withdrawn', valid_until='2020-01-01'), mode='update')
        self.assertEqual(self.merge()[0]['merged'], 1)


if __name__ == '__main__':
    unittest.main()
