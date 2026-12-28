"""Steps of the recursive statements of kb/ at two sizes, with and without planner statistics. All records are invented.

A step is one step of the SQLite virtual machine. It does not depend on the load of the computer."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb')]
import catalog_search  # noqa: E402
import controlled_language  # noqa: E402
import improve  # noqa: E402
import index_structures  # noqa: E402
import merge_entities  # noqa: E402
import reasoning  # noqa: E402
import resource_rules  # noqa: E402
import rule_evaluation  # noqa: E402

DATE = '2020-01-01'
SMALL, LARGE = 200, 2000


def steps(db, call):
    """(steps of all statements of call, its result)."""
    count = [0]

    def tick():
        count[0] += 10
        return 0
    db.set_progress_handler(tick, 10)
    try:
        result = call()
    finally:
        db.set_progress_handler(None, 0)
    return count[0], result


def rows(db, sql, *params):
    return [tuple(row) for row in db.execute(sql, params)]


def ontology_layer(size, statistics):
    """A proof of three facts beside size facts and size lists that it does not use."""
    db = sqlite3.connect(':memory:')
    reasoning.register(db)
    db.executescript((ROOT / 'kb/schema.sql').read_text() + (ROOT / 'kb/ontology.sql').read_text())
    db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('run',?,'d')", (DATE,))
    db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id,run_id) VALUES(?,?,?,?,?,?,?)", [
        *((f'x{i}', f's{i}', 'ex:near', f's{i + 1}', 'asserted', 'p:other', None) for i in range(size)),
        *((f'r{i}', f'n{i}', 'rdf:rest', f'n{i + 1}' if i % 9 else 'rdf:nil', 'asserted', 'p:other', None) for i in range(size)),
        ('a', 'ex:A', 'ex:part', 'ex:B', 'asserted', 'p:a', None), ('b', 'ex:B', 'ex:part', 'ex:C', 'asserted', 'p:b', None),
        ('c', 'ex:A', 'ex:part', 'ex:C', 'derived', None, 'run'), ('v', 'ex:A', 'kb:violates', 'rule#ex:part', 'derived', None, 'run'),
        ('l1', 'loop1', 'rdf:rest', 'loop2', 'asserted', 'p:a', None), ('l2', 'loop2', 'rdf:rest', 'loop1', 'asserted', 'p:a', None)])
    db.executemany("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,body_sql,passage_id) VALUES(?,1,'kb','c','a','s',?)",
                   [('rule', 'p:rule'), *((f'rule{i}', 'p:other') for i in range(size))])
    db.executemany("INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES(?,?,1,'run',1)",
                   [('c', 'rule'), ('v', 'rule'), *((f'x{i}', f'rule{i}') for i in range(0, size, 2))])
    db.executemany('INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES(?,?,?)', [
        ('c', 0, 'a'), ('c', 1, 'b'), ('v', 0, 'a'), ('v', 1, 'c')])
    db.commit()
    if statistics:
        db.execute('ANALYZE')
    return db


class ClassCycles(unittest.TestCase):
    def test_the_check_of_class_cycles_follows_the_class_links_by_key(self):
        """Each class has the class of the half number as its superclass, and one link closes a cycle of three classes."""
        check = next(item for item in json.loads((ROOT / 'kb/checks.json').read_text())['checks'] if item.get('id') == 'oops.P06')
        with closing(ontology_layer(SMALL, False)) as db:
            db.create_function('as_of_date', 0, lambda: None, deterministic=True)
            links = [(f'ex:{i}', f'ex:{i // 2}') for i in range(1, 400)] + [('ex:1', 'ex:4')]
            db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) "
                           "VALUES(?,?,'rdfs:subClassOf',?,'asserted','p')", [(f'{a} {b}', a, b) for a, b in links])
            count, result = steps(db, lambda: sorted(db.execute(check['sql']).fetchall()))
        self.assertEqual(result, [('ex:1',), ('ex:2',), ('ex:4',)])
        self.assertLess(count, 1_500_000)


class ProofPlans(unittest.TestCase):
    """The steps of a proof do not grow with the facts that the proof does not use."""

    def check(self, call, expected, limit, prepare=None):
        for statistics in (False, True):
            counts = []
            for size in (SMALL, LARGE):
                with closing(ontology_layer(size, statistics)) as db:
                    if prepare:
                        prepare(db)
                    count, result = steps(db, lambda: call(db))
                    self.assertEqual(result, expected)
                    counts.append(count)
            with self.subTest(statistics=statistics, counts=counts):
                self.assertLess(counts[1], limit)
                self.assertLess(counts[1], counts[0] * 2)

    def test_passages_of_a_proof(self):
        self.check(lambda db: rows(db, reasoning.SUPPORT_PASSAGES, 'c'), [('p:a',), ('p:b',), ('p:rule',)], 1500)

    def test_views_of_one_fact(self):
        def prepare(db):
            index_structures.add(db)
            db.create_function('as_of_date', 0, lambda: None, deterministic=True)
            db.execute("INSERT INTO kb_entity(entity_id,kind,status) VALUES('ex:part','object_property','active')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES('m','ex:part','d','','domain_passage','p:a')")
            db.execute("INSERT INTO kb_vocabulary_gap(case_id,record_table,record_id,case_text) VALUES('gap','kb_meaning','m','no text')")
        for view, key, columns, expected in (
                ('fact_explanation', 'root_id', 'fact_id,passage_id,rule_id,rule_passage_id',
                 [('a', 'p:a', None, None), ('b', 'p:b', None, None), ('c', None, 'rule', 'p:rule')]),
                ('fact_source_passage', 'fact_id', 'passage_id', [('p:a',), ('p:b',), ('p:rule',)]),
                ('derived_fact_mark', 'fact_id', 'premise_fact_id,entity_id,meaning_id,case_id',
                 [(fact, 'ex:part', 'm', 'gap') for fact in 'abc'])):
            with self.subTest(view):
                self.check(lambda db: rows(db, f'SELECT {columns} FROM {view} WHERE {key}=? ORDER BY 1', 'c'), expected, 5000, prepare)

    def test_the_definitions_of_one_entity_read_the_citations_by_key(self):
        def prepare(db):
            count = db.execute("SELECT count(*) FROM kb_fact WHERE fact_id LIKE 'x%'").fetchone()[0]
            index_structures.add(db)
            db.create_function('as_of_date', 0, lambda: None, deterministic=True)
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','i','Book')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','d','2','book','urn:e')")
            db.executemany("INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,'e','s')", [(f's{i}',) for i in range(count)])
            db.executemany("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES(?,?,0,?)",
                           [(f'p{i}', f's{i}', f'page {i}') for i in range(count)])
            db.executemany("INSERT INTO kb_entity(entity_id,kind,status) VALUES(?,'class','active')", [(f'e{i}',) for i in range(count)])
            db.executemany("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,reference_title,reference_uri,reference_edition,reference_locator) "
                           "VALUES(?,?,'g','text','general_reference',?,'Other','urn:o','1','l')", [(f'm{i}', f'e{i}', f'p{i}' if i % 2 else None) for i in range(count)])
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='sqlite_stat1'").fetchone():
                db.execute('ANALYZE')
        sql = 'SELECT source_title,source_uri,source_edition,source_locator FROM entity_definition WHERE entity_id=?'
        self.check(lambda db: rows(db, sql, 'e1') + rows(db, sql, 'e2'), [('Book', 'urn:e', '2', 'page 1'), ('Other', 'urn:o', '1', 'l')], 3000, prepare)

    def test_facts_that_use_one_passage(self):
        query = catalog_search._facts_of_proofs({'kb_inference_rule'})
        def indexes(db):
            index_structures.add(db)
        self.check(lambda db: rows(db, query, 'p:a'), [('a',), ('c',), ('l1',), ('l2',), ('v',)], 3000, indexes)
        for statistics in (False, True):
            for indexed in (False, True):       # a database without the index of the premises keeps the order too
                with self.subTest(statistics=statistics, indexed=indexed), closing(ontology_layer(SMALL, statistics)) as db:
                    if indexed:
                        indexes(db)
                    plan = [row[3] for row in db.execute('EXPLAIN QUERY PLAN ' + query, ('p:a',))]
                    place = plan.index('RECURSIVE STEP')
                    self.assertEqual(plan[place + 1], 'SCAN uses')
                    if indexed:
                        self.assertRegex(plan[place + 2], r'SEARCH p USING .*\(premise_fact_id=\?\)')

    def test_rule_versions_of_a_proof(self):
        self.check(lambda db: rows(db, reasoning.RULE_CHANGES, 'c', DATE), [], 1000)

    def test_premises_outside_their_dates(self):
        def end(db):
            db.execute("UPDATE kb_fact SET valid_until='2019-01-01' WHERE fact_id='b'")
        self.check(lambda db: rows(db, reasoning.INACTIVE_PREMISES, 'c', DATE), [('b', None, '2019-01-01')], 1000, end)

    def test_marks_of_a_proof(self):
        def mark(db):
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:B','class'),('ex:gap','individual')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,definition_mark) "
                       "VALUES('m','ex:B','d','','domain_passage','p:a','ex:gap')")
        self.check(lambda db: rows(db, reasoning.DERIVED_MARKS, 'c', DATE),
                   [('a', 'ex:B', 'm', 'ex:gap', None), ('b', 'ex:B', 'm', 'ex:gap', None)], 2000, mark)

    def test_freshness_without_a_date(self):
        def withdraw(db):
            db.execute("INSERT INTO src_fact_passage(fact_id,passage_id,status) VALUES('b','p:b','withdrawn')")

        def read(db):
            reader = reasoning.ProofReader(db)
            reader._change = dict(state='current')      # changed_since_run reads all facts one time for each state of the file
            return reader.staleness('c', None)
        self.check(read, dict(freshness='stale', mismatches=[dict(reason='premise withdrawn', premise_fact_id='b')], mismatch_count=1),
                   3000, withdraw)

    def test_conclusions_that_use_a_claim(self):
        def read(db):
            return [(value['fact_id'], value['dependent_facts']) for row in reasoning.stored_value_conflicts(db) for value in row['values']]
        # The list of the violations and the claims reads by key. Each claim counts its conclusions without a read of kb_fact.
        self.check(read, [('a', 1), ('c', 0)], 3000)

    def test_cycle_of_a_list(self):
        def temporary(db):
            rule_evaluation.open_facts(db, None)
        self.check(lambda db: rows(db, rule_evaluation.LIST_CYCLE, 'loop1'), [(1,)], 500, temporary)

    def test_members_of_two_lists_that_differ(self):
        def lists(db):
            db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES(?,?,?,?,'asserted','p:a')",
                           [('t', 'group', 'rdf:type', 'owl:AllDifferent'), ('g1', 'group', 'owl:members', 'ex:A'),
                            ('g2', 'group', 'owl:members', 'ex:B')])
        with closing(ontology_layer(SMALL, False)) as db:
            lists(db)
            with self.assertRaisesRegex(ValueError, 'owl:AllDifferent'):
                merge_entities.check_different(db, 'ex:A', 'ex:B', '')
            merge_entities.check_different(db, 'ex:A', 'ex:C', '')


class ResourceRulePlans(unittest.TestCase):
    def test_a_rule_resource_reads_its_dependencies_by_key(self):
        counts = []
        for size in (SMALL, LARGE):
            with closing(sqlite3.connect(':memory:')) as db:
                db.row_factory = sqlite3.Row
                db.executescript((ROOT / 'kb/schema.sql').read_text() + (ROOT / 'kb/resources.sql').read_text())
                db.execute('PRAGMA foreign_keys=OFF')
                names = ['top', 'low', *(f'o{i}' for i in range(size))]
                db.executemany('INSERT INTO resource_rule(resource_id,revision,rule_id,rule_version) VALUES(?,1,?,1)', [(n, 'r:' + n) for n in names])
                db.executemany("INSERT INTO rule_version(rule_id,version,scope,conclusion_predicate,cited_statement_id) VALUES(?,1,'s',?,'st')",
                               [('r:' + n, 'p:' + n) for n in names])
                db.execute("INSERT INTO resource_link(resource_id,revision,relation,target_id,target_revision) VALUES('top',1,'depends_on','low',1)")
                db.executemany('INSERT INTO rule_premise(rule_id,version,position,predicate) VALUES(?,1,0,?)', [('r:top', 'p:low'), ('r:low', 'given')])
                # contract also lists each derived predicate one time, so the test counts the recursive statement only.
                found = []
                db.set_trace_callback(found.append)
                result = resource_rules.contract(db, dict(id='top', rev=1))
                db.set_trace_callback(None)
                self.assertEqual(([rule['id'] for rule in result['rules']], result['primitive_inputs']), (['r:low', 'r:top'], ['given']))
                statement = next(text for text in found if 'RECURSIVE' in text)
                counts.append(steps(db, lambda: db.execute(statement).fetchall())[0])
        self.assertLess(counts[1], 1000, counts)


class SnapshotPlans(unittest.TestCase):
    def test_a_unit_and_its_forms_are_found_by_key(self):
        with tempfile.TemporaryDirectory() as folder:
            root, counts = Path(folder).resolve(), []
            path = root / controlled_language.FILE
            path.touch(0o600)
            for size in (SMALL, LARGE):
                with closing(sqlite3.connect(path)) as db, db:
                    db.executescript((ROOT / 'kb/controlled_language.sql').read_text())
                    # A second snapshot holds unit u1 with another parent.
                    pins = [controlled_language.store_snapshot(db, dict(
                        metadata=[('size', str(size))], reference=[(f'u{i}', 'see', 'x') for i in range(size)],
                        term=[(f'word {i}', f'u{i}') for i in range(size)],
                        unit=[(f'u{i}', 'sense', 'here', parent if i == 1 else 'u1' if i == 2 else None, '{}', '1') for i in range(size)]))
                        for parent in ('u0', 'u5')]
                for pin, tree in zip(pins, (['u0', 'u1', 'u2'], ['u0'])):
                    with controlled_language.open_snapshot(root, pin) as db:
                        count, found = steps(db, lambda: (
                            [row[0] for row in db.execute(controlled_language.UNIT_TREE, ('u0',))],
                            rows(db, 'SELECT parent FROM unit WHERE id=?', 'u2'), rows(db, 'SELECT id FROM term WHERE label=?', 'word 7'),
                            rows(db, 'SELECT relation,target FROM reference WHERE src=?', 'u7')))
                    self.assertEqual(found, (tree, [('u1',)], [('u7',)], [('see', 'x')]))
                    counts.append(count)
            self.assertLess(max(counts), 1500, counts)


class PassagesOfASource(unittest.TestCase):
    def test_the_passages_of_a_source_are_a_range_of_the_key(self):
        counts = []
        for size in (SMALL, LARGE):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'kb.sqlite3'
                with closing(sqlite3.connect(path)) as db, db:
                    db.executescript((ROOT / 'kb/schema.sql').read_text() + (ROOT / 'kb/ontology.sql').read_text())
                    db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc:a','i','t')")
                    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','doc:a','1','t','u')")
                    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec:a','e','l')")
                    db.executemany("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES(?,'sec:a',?,?)", [
                        (ident, number, f'text p.{number}') for number, ident in enumerate(
                            ['psg:a:1', 'psg:a:é', 'psg:a', 'psg:a;', 'psg:ab:1', 'PSG:a:1', *(f'psg:z{i}:1' for i in range(size))])])
                index = improve.RecordIndex(path)
                self.addCleanup(index.close)
                count, found = steps(index.con, lambda: (index.page_passages('a', [[0, 9]]), index.source_documents('a')))
                self.assertEqual(found, ({'psg:a:1', 'psg:a:é'}, {'doc:a'}))
                counts.append(count)
        self.assertLess(counts[1], 1000, counts)


if __name__ == '__main__':
    unittest.main()
