"""OWL 2 RL reasoner of the build on fixture facts: one test for each kind of rule, the marks of the derived facts
that depend on an incomplete record, and the stored proof that the catalog readers return.

Fixture: tests/fixtures/reasoner_cases.json. Each test database is a new file of kb/ontology.py open_db (mode init)
in a temporary folder, with a checks.json that holds the key as_of. The tests run the build steps load-owl2rl and
reason of kb/build.py (run_step) on that file."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import build  # noqa: E402
from mcp_catalog import catalog_dispatch  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402

FIXTURE = json.loads((ROOT / 'tests' / 'fixtures' / 'reasoner_cases.json').read_text(encoding='utf-8'))
AS_OF = FIXTURE['as_of']
PASSAGE = FIXTURE['passage_id']


def facts(triples):
    """Fact records of ontology.load for triples with an entity object, each with the fixture passage."""
    return [dict(triple=list(t[:3]), object_kind='entity', passage_id=PASSAGE) for t in triples]


def new_kb(folder):
    """A new database file in folder, with checks.json (key as_of) and the build step load-owl2rl. Result: the path."""
    folder = Path(folder)
    (folder / 'checks.json').write_text(json.dumps({'as_of': AS_OF}), encoding='utf-8')
    db = folder / 'kb.sqlite3'
    build.run_step('init', db, None, folder, None)
    build.run_step('load-owl2rl', db, None, folder, None)
    return db


def load(db, records):
    with closing(ontology.open_db(db, 'load')) as connection:
        ontology.load(connection, records)


def trace(connection, subject, predicate, obj):
    """The rule of the trace of the derived fact (subject, predicate, obj), or None. The object of kb:violates is a
    literal; each other object is an entity."""
    kind = 'literal' if predicate == reasoning.VIOLATION else 'entity'
    row = connection.execute(
        "SELECT t.rule_id FROM kb_fact f JOIN kb_fact_trace t USING(fact_id) WHERE f.subject=? AND f.predicate=? "
        "AND f.object=? AND f.object_kind=? AND f.origin='derived'", (subject, predicate, obj, kind)).fetchone()
    return row and row[0]


class RuleKindTests(unittest.TestCase):
    """One database with the asserted facts of each case and one run of the build step reason."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.db = new_kb(folder.name)
        load(cls.db, {'facts': facts([t for case in FIXTURE['cases'].values() for t in case['asserted']])})
        cls.summary = build.run_step('reason', cls.db, None, folder.name, None)
        cls.connection = ontology.open_db(cls.db, 'read')
        cls.addClassCleanup(cls.connection.close)

    def check_case(self, name):
        for subject, predicate, obj, rule in FIXTURE['cases'][name]['derived']:
            with self.subTest(fact=(subject, predicate, obj)):
                self.assertEqual(trace(self.connection, subject, predicate, obj), rule)

    def test_subclass_chain(self):
        self.check_case('subclass_chain')

    def test_subproperty_chain(self):
        self.check_case('subproperty_chain')

    def test_domain_and_range_types(self):
        self.check_case('domain_and_range')

    def test_inverse_property(self):
        self.check_case('inverse')

    def test_transitive_property(self):
        self.check_case('transitive')

    def test_symmetric_property(self):
        self.check_case('symmetric')

    def test_equivalent_classes(self):
        self.check_case('equivalent_classes')

    def test_inconsistency_detection(self):
        self.check_case('inconsistency')
        self.assertEqual(self.summary['inconsistencies'], len(FIXTURE['cases']['inconsistency']['derived']))
        self.assertEqual(self.summary['as_of'], AS_OF)
        self.assertEqual(self.connection.execute('SELECT as_of,inconsistencies FROM kb_reasoning_run').fetchall(),
                         [(AS_OF, self.summary['inconsistencies'])])


class DerivedFactMarkTests(unittest.TestCase):
    """View derived_fact_mark of kb/ontology.sql: a derived fact that depends on a meaning with the definition ""."""

    def build_kb(self, with_term):
        """A database with the fixture records of marks, and the term obo:IAO_0000123 when with_term is true."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = new_kb(folder.name)
        spec = FIXTURE['marks']
        entities = spec['entities'] + ([spec['term']] if with_term else [])
        meanings = [dict(meaning, domain_id='general', authority='domain_passage', passage_id=PASSAGE)
                    for meaning in spec['meanings']]
        load(db, {'domains': [{'domain_id': 'general', 'label': 'General'}], 'entities': entities,
                  'meanings': meanings, 'facts': facts(spec['asserted'])})
        build.run_step('reason', db, None, folder.name, None)
        connection = ontology.open_db(db, 'read')
        self.addCleanup(connection.close)
        ontology.use_as_of(connection, AS_OF)
        return connection

    def marks(self, connection, triple):
        """The rows (entity_id, meaning_id, definition_mark, case_id) of derived_fact_mark for the fact triple."""
        return sorted(set(connection.execute(
            'SELECT m.entity_id,m.meaning_id,m.definition_mark,m.case_id FROM derived_fact_mark m JOIN kb_fact f '
            'USING(fact_id) WHERE f.subject=? AND f.predicate=? AND f.object=?', triple).fetchall()))

    def test_derived_fact_of_an_incomplete_record_holds_the_mark_of_the_term(self):
        connection = self.build_kb(with_term=True)
        self.assertEqual(self.marks(connection, FIXTURE['marks']['marked']),
                         [('sc2:Pump', 'mng:sc2-pump', 'obo:IAO_0000123', None)])

    def test_derived_fact_of_an_incomplete_record_without_term_holds_the_case_of_the_gap(self):
        connection = self.build_kb(with_term=False)
        self.assertEqual(self.marks(connection, FIXTURE['marks']['marked']),
                         [('sc2:Pump', 'mng:sc2-pump', None, 'definition_missing')])

    def test_one_read_of_the_marked_meanings_gives_the_marks_of_each_derived_fact(self):
        for with_term in (True, False):
            connection = self.build_kb(with_term)
            connection.execute('PRAGMA query_only=1')
            reader, marked = reasoning.ProofReader(connection), 0
            facts_with_trace = [row[0] for row in connection.execute('SELECT fact_id FROM kb_fact_trace ORDER BY 1')]
            statements = []
            connection.set_trace_callback(statements.append)
            for date in (AS_OF, '1900-01-01', '9999-01-01'):
                for fact in facts_with_trace:
                    rows = [tuple(row) for row in connection.execute(reasoning.DERIVED_MARKS, (fact, date))]
                    marked += len(rows)
                    self.assertEqual(reader.definition_marks(fact, date), rows)
            connection.set_trace_callback(None)
            self.assertGreater(marked, 0)
            self.assertEqual(sum(text.startswith(reasoning.MARKED_MEANINGS[:60]) for text in statements), 3)

    def test_derived_fact_without_an_incomplete_record_has_no_mark(self):
        connection = self.build_kb(with_term=True)
        self.assertIsNotNone(trace(connection, *FIXTURE['marks']['unmarked']))
        self.assertEqual(self.marks(connection, FIXTURE['marks']['unmarked']), [])


SUBCLASS = 'rdfs:subClassOf'
CATALOG = {'fixture': {'kb': 'fixture', 'tools': ['statements', 'statement_source', 'facts', 'passages', 'passage_source']}}


class CurrentDerivationTests(unittest.TestCase):
    """What the catalog readers return for a fact with a stored proof. Each assertion cites its own passage.

    Document original has the editions first and second. Document other has one edition."""

    PASSAGES = {'p:ab': 'first', 'p:bc': 'second', 'p:old': 'third', 'p:control': 'third', 'p:rule': 'first',
                'p:rule-2': 'second', 'p:exception': 'second', 'p:against': 'third', 'p:ad': 'third', 'p:dc': 'third'}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = new_kb(folder.name)
        with closing(ontology.open_db(self.path, 'load')) as db, db:
            for document, edition in (('original', 'first'), ('original', 'second'), ('other', 'third')):
                db.execute('INSERT OR IGNORE INTO source_document(document_id,issuer,title) VALUES(?,?,?)',
                           (document, 'Fixture', document))
                db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) '
                           "VALUES(?,?,?,'fixture','')", (edition, document, edition))
                db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,'1')",
                           ('section-' + edition, edition))
        load(self.path, {'passages': [dict(passage_id=name, section_id='section-' + edition, ordinal=i, locator=name,
                                           summary='Fixture passage ' + name)
                                      for i, (name, edition) in enumerate(self.PASSAGES.items(), 1)]})

    def fact(self, subject, predicate, obj, passage, kind='entity', **dates):
        return dict(triple=[subject, predicate, obj], object_kind=kind, passage_id=passage, **dates)

    def reason(self, **data):
        if data:
            load(self.path, data)
        return build.run_step('reason', self.path, None, self.folder, None)

    def read(self, tool, **args):
        """One call of the catalog on a read-only connection. The call must leave the file unchanged."""
        before = self.path.read_bytes()
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            reply = catalog_dispatch(CATALOG, None)({'fixture': db}, tool, args)
        self.assertEqual(self.path.read_bytes(), before)
        return reply

    def record(self, *triple):
        return self.read('fact_record', kb='fixture', id=reasoning.fact_id(*triple))['result']

    def explain(self, *triple):
        with closing(ontology.open_db(self.path, 'read')) as db:
            return reasoning.explain(db, reasoning.fact_id(*triple))

    def dependents(self, kind, ident, **args):
        result = self.read('impact', kb='fixture', kind=kind, id=ident, **args)['result']
        return {row['id']: row for row in result['dependents']}

    def load_chain(self, *more):
        self.reason(facts=[self.fact('rc:A', SUBCLASS, 'rc:B', 'p:ab'), self.fact('rc:B', SUBCLASS, 'rc:C', 'p:bc'),
                           self.fact('rc:A', SUBCLASS, 'rc:C', 'p:old', valid_until='2020-01-01'),
                           self.fact('rc:Q', SUBCLASS, 'rc:C', 'p:control'), *more])

    def test_consultation_uses_current_assertions_without_writing_the_database(self):
        import consult
        self.reason(facts=[self.fact('rc:B', SUBCLASS, 'rc:C', 'p:bc')])
        before = self.path.read_bytes()
        with closing(ontology.open_db(self.path, 'read')) as db:
            for origin, entity in [('document', 'rc:Manual'), ('measurement', 'rc:Sample'),
                                   ('log', 'rc:Event'), ('assumption', 'rc:Trial')]:
                row = dict(id='step', triple=[entity, SUBCLASS, 'rc:B'], origin=origin, evidence_id='receipt')
                result = consult.consult(db, [row])
                proof = next(x for x in result['conclusions'] if x['triple'] == [entity, SUBCLASS, 'rc:C'])
                self.assertEqual(proof['assumptions'], ['step'] if origin == 'assumption' else [])
                self.assertFalse(result['stored_conclusions_used'])
            for bad, cause in (([], 'at least one observation'), ([dict(row, id=' ')], 'unique text id'), ([row, row], 'unique text id'),
                               ([dict(row, triple=['?x', 'p', 'o'])], 'marks a variable'),
                               ([dict(row, origin='log', evidence_id=' ')], 'an evidence_id except')):
                with self.subTest(cause=cause, observations=len(bad)), self.assertRaisesRegex(ValueError, cause):
                    consult.consult(db, bad)
        self.assertEqual(self.path.read_bytes(), before)

    def test_expired_premise_cannot_survive_through_an_intermediate_conclusion(self):
        import consult
        self.reason(facts=[self.fact('rc:A', SUBCLASS, 'rc:B', 'p:ab'),
                           self.fact('rc:B', SUBCLASS, 'rc:C', 'p:bc')])
        with closing(ontology.open_db(self.path, 'load')) as db, db:
            db.execute("UPDATE kb_fact SET valid_until='2019-01-01' WHERE passage_id='p:bc'")
        with closing(ontology.open_db(self.path, 'read')) as db:
            case = [dict(id='case', triple=['rc:X', SUBCLASS, 'rc:A'], origin='assumption')]
            result = consult.consult(db, case, AS_OF)
            triples = [x['triple'] for x in result['conclusions']]
            self.assertIn(['rc:X', SUBCLASS, 'rc:B'], triples)
            self.assertNotIn(['rc:X', SUBCLASS, 'rc:C'], triples)
            # A question without a date uses the ended fact and names its dates.
            result = consult.consult(db, case)
            self.assertIn(['rc:X', SUBCLASS, 'rc:C'], [x['triple'] for x in result['conclusions']])
            self.assertEqual((result['as_of'], result['ended'], [(r['triple'], r['valid_until'], r['validity'], r['used_by']) for r in result['dated']]),
                             (None, [], [(['rc:B', SUBCLASS, 'rc:C'], '2019-01-01', 'NO_DATE_IN_QUESTION', [['rc:X', SUBCLASS, 'rc:C']])]))
            self.assertIn('names no date', result['note'])
        target = reasoning.fact_id('rc:A', SUBCLASS, 'rc:C')
        self.assertEqual(self.view('SELECT 1 FROM current_fact WHERE fact_id=?', target), [])

    def test_absence_after_positive_rules_does_not_activate_negation(self):
        for depth in (0, 1, 2, 4):
            def unless(name, head, absent, level):
                return self.gate_rule(rule_id=name, stratum=level, body=[['?m', 'ct:is', 'ct:Pump']],
                    head=['?m', head, 'ct:On'], negated=[[['?m', absent, 'ct:On']]],
                    exceptions=[dict(negated_predicate=absent, description='exception', passage_id='p:exception')])
            rules = [unless('ct:bad', 'ct:p0', 'ct:p0', 0),
                     unless('ct:alarm', 'ct:alarm', f'ct:p{depth}', 3)]
            for i in range(depth):
                rules.append(self.gate_rule(rule_id=f'ct:r{i}', stratum=1, negated=[], exceptions=[],
                    body=[['?m', f'ct:p{i}', 'ct:On']], head=['?m', f'ct:p{i+1}', 'ct:On']))
            with tempfile.TemporaryDirectory() as folder:
                path = new_kb(folder)
                for rule in rules:
                    rule['passage_id'] = PASSAGE
                    for ex in rule['exceptions']:
                        ex['passage_id'] = PASSAGE
                load(path, dict(rules=rules, facts=facts([('ct:x', 'ct:is', 'ct:Pump')])))
                result = build.run_step('reason', path, None, folder, None)
                self.assertEqual({e['rule_id'] for e in result['excluded_rules']}, {'ct:bad','ct:alarm'})

    def test_gap_search_reaches_all_candidates(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute("CREATE TABLE active_fact(fact_id,subject,predicate,object,object_kind DEFAULT 'entity',datatype)")
            for size in (1, 199, 200, 201, 230):
                db.execute('DELETE FROM active_fact')
                db.executemany("INSERT INTO active_fact(fact_id,subject,predicate,object) VALUES(?,?,'p',?)", [(i,i,i) for i in range(size)])
                db.execute("INSERT INTO active_fact(fact_id,subject,predicate,object) VALUES(999,?,'q','yes')", (size-1,))
                result = reasoning.smallest_gap(db, [['?s','p','?o'], ['?o','q','?a']], {})
                self.assertFalse(result[0])

    def test_the_current_views_read_the_dates_at_the_date_of_the_read(self):
        target = reasoning.fact_id('rc:A', SUBCLASS, 'rc:C')
        self.reason(facts=[self.fact('rc:A', SUBCLASS, 'rc:B', 'p:ab'),
                           self.fact('rc:B', SUBCLASS, 'rc:C', 'p:bc', valid_until='2027-01-01'),
                           self.fact('rc:A', SUBCLASS, 'rc:C', 'p:old', valid_until='2020-01-01')])
        current = 'SELECT origin,passage_id FROM current_fact WHERE fact_id=?'
        support = 'SELECT passage_id FROM fact_source_passage WHERE fact_id=? ORDER BY 1'
        self.assertEqual(self.view(current, target), [('derived', None)])
        # The assertion is current: its own passage supports it.
        self.assertEqual(self.view(current, target, as_of='2019-01-01'), [('asserted', 'p:old')])
        self.assertIn(('p:old',), self.view(support, target, as_of='2019-01-01'))
        self.assertNotIn(('p:old',), self.view(support, target))
        # A premise of the trace ends before the date of the read.
        self.assertEqual(self.view(current, target, as_of='2028-01-01'), [])

    def test_an_expired_assertion_keeps_its_dates_and_shows_its_current_proof(self):
        self.load_chain()
        target = reasoning.fact_id('rc:A', SUBCLASS, 'rc:C')
        premises = [reasoning.fact_id('rc:A', SUBCLASS, 'rc:B'), reasoning.fact_id('rc:B', SUBCLASS, 'rc:C')]
        support = ['p:ab', 'p:bc', 'psg:W3C-OWL2-RL-T9']
        record = self.record('rc:A', SUBCLASS, 'rc:C')
        self.assertEqual((record['fact_id'], record['origin'], record['passage_id'], record['valid_until']),
                         (target, 'asserted', 'p:old', '2020-01-01'))
        self.assertEqual([cite['passage_id'] for cite in record['inferred_support']], support)
        proof = record['derivation']
        self.assertEqual((proof['rule_id'], proof['version'], proof['as_of'], proof['premise_fact_ids'],
                          proof['assertion_active']), ('owl2rl:scm-sco', 1, AS_OF, premises, False))
        trace = self.explain('rc:A', SUBCLASS, 'rc:C')
        self.assertEqual((trace['source_passages'], trace['historical_passages']), (support, ['p:old']))
        self.assertEqual((trace['steps'][0]['premises'], trace['derivation']), (premises, proof))
        self.assertEqual((trace['steps'][0]['valid_until'], trace['steps'][0]['assertion_active']), ('2020-01-01', False))
        found = self.read('search_kbs', sources=['fixture'], term=target)
        links = {(link['relation'], link['target'][2]) for link in found['links'] if link['source'][2] == target}
        self.assertEqual(links, {('asserted-passage', 'p:old'), ('proof-premise-0', premises[0]),
                                 ('proof-premise-1', premises[1]), *(('inferred_support', p) for p in support)})
        self.assertEqual(self.dependents('passage', 'p:ab', relations=['inferred_support'])[target]['path'][0]['relation'],
                         'inferred_support')
        self.assertEqual(self.dependents('passage', 'p:old', relations=['inferred_support']), {})
        self.assertIn(target, self.dependents('passage', 'p:old'))
        control = self.record('rc:Q', SUBCLASS, 'rc:C')
        self.assertEqual((control['passage_id'], control['inferred_support']), ('p:control', []))
        self.assertNotIn('derivation', control)

    def view(self, sql, *params, as_of=AS_OF):
        with closing(ontology.open_db(self.path, 'read')) as db:
            ontology.use_as_of(db, as_of)
            return db.execute(sql, params).fetchall()

    def test_the_current_views_show_the_derivation_of_an_expired_assertion_until_its_premise_ends(self):
        self.load_chain()
        with closing(ontology.open_db(self.path, 'load')) as db, db:
            db.execute("UPDATE kb_fact SET annotations='{\"confidence\":1}' WHERE passage_id IN ('p:old','p:control')")
        target = reasoning.fact_id('rc:A', SUBCLASS, 'rc:C')
        columns = 'origin,passage_id,run_id,valid_from,valid_until,annotations'
        current = f'SELECT {columns} FROM current_fact WHERE fact_id=?'
        run_id, = self.view('SELECT run_id FROM kb_reasoning_run')[0]
        self.assertEqual(self.view(current, target), [('derived', None, run_id, None, None, None)])
        # The assertion is current at a date inside its validity dates, so the view shows the assertion.
        self.assertEqual(self.view(current, target, as_of='2019-01-01'),
                         [('asserted', 'p:old', None, None, '2020-01-01', '{"confidence":1}')])
        self.assertEqual(self.view('SELECT count(*) FROM fact_unknown_term WHERE fact_id=?', target), [(2,)])
        support = 'SELECT passage_id FROM fact_source_passage WHERE fact_id=? ORDER BY 1'
        self.assertEqual(self.view(support, target), [('p:ab',), ('p:bc',), ('psg:W3C-OWL2-RL-T9',)])
        history = 'SELECT passage_id FROM fact_explanation WHERE root_id=? AND fact_id=root_id'
        self.assertEqual(self.view(history, target), [('p:old',)])
        stored = 'SELECT origin,passage_id,valid_until FROM kb_fact WHERE fact_id=?'
        self.assertEqual(self.view(stored, target), [('asserted', 'p:old', '2020-01-01')])
        control = reasoning.fact_id('rc:Q', SUBCLASS, 'rc:C')
        shown = [('asserted', 'p:control', None, None, None, '{"confidence":1}')]
        self.assertEqual((self.view(current, control), self.view(support, control)), (shown, [('p:control',)]))
        self.reason(facts=[self.fact('rc:B', SUBCLASS, 'rc:C', 'p:bc', valid_until='2026-01-01')])
        self.assertEqual(self.view(current, target), [])
        self.assertEqual(self.view(support, target), [('p:old',)])
        self.assertEqual(self.view(stored, target), [('asserted', 'p:old', '2020-01-01')])
        self.assertEqual(self.view(current, control), shown)

    def test_a_trace_of_an_earlier_run_does_not_show_an_expired_assertion(self):
        self.load_chain()
        target = reasoning.fact_id('rc:A', SUBCLASS, 'rc:C')
        with closing(ontology.open_db(self.path, 'load')) as db, db:
            db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('later',?,'fixture')", (AS_OF,))
        self.assertEqual(self.view('SELECT 1 FROM current_fact WHERE fact_id=?', target), [])

    def test_a_load_without_records_stores_changed_views_and_keeps_the_rows(self):
        self.load_chain()
        with closing(ontology.open_db(self.path, 'load')) as db:
            stored = dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE type='view'"))
            before = ontology.table_digests(db)
            db.execute('DROP VIEW current_fact')
            db.execute('CREATE VIEW current_fact AS SELECT * FROM kb_fact WHERE valid_until IS NULL')
        load(self.path, {})
        with closing(ontology.open_db(self.path, 'read')) as db:
            self.assertEqual(dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE type='view'")), stored)
            self.assertEqual(ontology.table_digests(db), before)

    def test_a_compact_reference_shows_the_current_proof_of_an_expired_assertion(self):
        self.load_chain()
        target = reasoning.fact_id('rc:A', SUBCLASS, 'rc:C')
        row = self.dependents('passage', 'p:ab', relations=['inferred_support'], detail='references')[target]
        self.assertEqual(row['metadata']['valid_until'], '2020-01-01')
        self.assertEqual(row['metadata']['derivation'], dict(rule_id='owl2rl:scm-sco', version=1, as_of=AS_OF,
                                                             freshness='current', assertion_active=False))
        self.assertEqual(row['expand']['tool'], 'fact_record')

    def test_an_expired_premise_marks_the_proof_stale_until_the_next_run_removes_it(self):
        self.load_chain()
        premise = reasoning.fact_id('rc:B', SUBCLASS, 'rc:C')
        load(self.path, {'facts': [self.fact('rc:B', SUBCLASS, 'rc:C', 'p:bc', valid_until='2026-01-01')]})
        stale = self.record('rc:A', SUBCLASS, 'rc:C')['derivation']
        self.assertEqual((stale['freshness'], [(m['reason'], m['premise_fact_id'], m['valid_until'])
                                               for m in stale['mismatches']]),
                         ('stale', [('premise outside its validity dates', premise, '2026-01-01')]))
        control = self.record('rc:Q', SUBCLASS, 'rc:C')
        self.reason()
        record = self.record('rc:A', SUBCLASS, 'rc:C')
        self.assertEqual((record['passage_id'], record['valid_until'], record['inferred_support']),
                         ('p:old', '2020-01-01', []))
        self.assertNotIn('derivation', record)
        self.assertEqual(self.explain('rc:A', SUBCLASS, 'rc:C')['steps'][0]['rule'], None)
        self.assertEqual(self.record('rc:Q', SUBCLASS, 'rc:C'), control)

    def test_a_marked_premise_limits_its_conclusion_and_a_definition_corrects_it(self):
        spec = FIXTURE['marks']
        meanings = [dict(m, domain_id='general', authority='domain_passage', passage_id=PASSAGE) for m in spec['meanings']]
        self.reason(domains=[dict(domain_id='general', label='General')], entities=spec['entities'] + [spec['term']],
                    meanings=meanings, facts=facts(spec['asserted']))
        proof = self.record(*spec['marked'])['derivation']
        self.assertEqual({(m['missing'], m['entity_id'], m['meaning_id'], m['mark']) for m in proof['incomplete']},
                         {('definition', 'sc2:Pump', 'mng:sc2-pump', 'obo:IAO_0000123')})
        self.assertTrue({m['premise_fact_id'] for m in proof['incomplete']}
                        >= {reasoning.fact_id('sc2:p1', 'rdf:type', 'sc2:Pump')})
        self.assertEqual(self.explain(*spec['marked'])['derivation'], proof)
        self.assertNotIn('incomplete', self.record(*spec['unmarked'])['derivation'])
        empty = next(m for m in meanings if m['meaning_id'] == 'mng:sc2-pump')
        load(self.path, {'meanings': [dict(empty, valid_until='2026-01-01'),
                                      dict(empty, meaning_id='mng:sc2-pump-2', definition='A machine that moves a fluid.')]})
        self.assertNotIn('incomplete', self.record(*spec['marked'])['derivation'])

    def test_a_record_names_each_of_many_conflicts(self):
        self.reason(facts=[self.fact('cf:A', 'owl:disjointWith', 'cf:B', 'p:ab'),
                           *(self.fact(f'cf:x{number}', 'rdf:type', name, 'p:against')
                             for number in range(25) for name in ('cf:A', 'cf:B'))])
        record = self.record('cf:A', 'owl:disjointWith', 'cf:B')
        self.assertGreaterEqual(record['conflict_count'], 25)
        self.assertEqual(len(record['conflicts']), record['conflict_count'])

    def test_a_conflict_names_both_sides_and_leaves_an_unrelated_answer_unchanged(self):
        self.reason(facts=[self.fact('cf:A', 'owl:disjointWith', 'cf:B', 'p:ab'), self.fact('cf:A', SUBCLASS, 'cf:C', 'p:bc'),
                           self.fact('cf:x', 'rdf:type', 'cf:A', 'p:old'), self.fact('cf:x', 'rdf:type', 'cf:B', 'p:against'),
                           self.fact('cf:y', 'rdf:type', 'cf:A', 'p:control')])
        side, other = (reasoning.fact_id('cf:x', 'rdf:type', name) for name in ('cf:A', 'cf:B'))
        record = self.record('cf:x', 'rdf:type', 'cf:C')
        self.assertEqual(record['conflict_count'], 1)
        conflict, = record['conflicts']
        self.assertEqual((conflict['subject'], conflict['rule_id'], conflict['shared_premise_fact_ids']),
                         ('cf:x', 'owl2rl:cax-dw', [side]))
        self.assertTrue({side, other} <= set(conflict['premise_fact_ids']))
        self.assertEqual(self.explain('cf:x', 'rdf:type', 'cf:C')['conflicts'], [conflict])
        for name in ('cf:A', 'cf:B'):
            self.assertEqual(self.record('cf:x', 'rdf:type', name)['conflict_count'], 1)
        unrelated = self.record('cf:y', 'rdf:type', 'cf:C')
        self.assertNotIn('conflicts', unrelated)
        self.assertEqual(unrelated['derivation']['rule_id'], 'owl2rl:cax-sco')
        self.assertEqual((conflict['freshness'], conflict['as_of']), ('current', unrelated['derivation']['as_of']))
        load(self.path, {'facts': [self.fact('cf:x', 'rdf:type', 'cf:B', 'p:against', valid_until='2020-01-01')]})
        stale, = self.record('cf:x', 'rdf:type', 'cf:A')['conflicts']
        self.assertEqual((stale['freshness'], stale['mismatch_count'], stale['mismatches'][0]['premise_fact_id']),
                         ('stale', 1, other))

    def gate_rule(self, version=1, passage='p:rule', **extra):
        """A message needs an acknowledgement when its channel is durable, except a message with a stated exemption."""
        return dict(dict(rule_id='kb:fixture-acknowledge', version=version, kind='kb', stratum=1,
                         condition='The channel of the message is durable.', action='Require an acknowledgement.',
                         passage_id=passage, head=['?m', 'ct:requires', 'ct:Acknowledgement'],
                         body=[['?m', 'ct:sentOn', '?c'], ['?c', 'ct:mode', 'ct:Durable']],
                         negated=[[['?m', 'ct:exempt', 'true', 'literal']]],
                         exceptions=[dict(negated_predicate='ct:exempt', description='The contract exempts the message.',
                                          passage_id='p:exception')]), **extra)

    def test_a_reviewed_rule_reaches_its_answers_and_a_new_version_names_them(self):
        conclusion = ('ct:requires', 'ct:Acknowledgement')
        self.reason(rules=[self.gate_rule()], facts=[
            self.fact('ct:order', 'ct:sentOn', 'ct:queue', 'p:ab'), self.fact('ct:queue', 'ct:mode', 'ct:Durable', 'p:bc'),
            self.fact('ct:ping', 'ct:sentOn', 'ct:queue', 'p:ab'), self.fact('ct:ping', 'ct:exempt', 'true', 'p:exception', 'literal'),
            self.fact('ct:log', 'ct:sentOn', 'ct:topic', 'p:ab'), self.fact('ct:other', SUBCLASS, 'ct:Mid', 'p:control'),
            self.fact('ct:Mid', SUBCLASS, 'ct:Top', 'p:control')])
        applied = reasoning.fact_id('ct:order', *conclusion)
        for blocked in ('ct:ping', 'ct:log'):
            with self.subTest(subject=blocked), self.assertRaisesRegex(ValueError, 'unavailable'):
                self.record(blocked, *conclusion)
        record = self.record('ct:order', *conclusion)
        proof = record['derivation']
        self.assertEqual((proof['rule_id'], proof['version'], proof['rule_passage_id']),
                         ('kb:fixture-acknowledge', 1, 'p:rule'))
        self.assertEqual(proof['exceptions'], [dict(negated_predicate='ct:exempt', passage_id='p:exception',
                                                    description='The contract exempts the message.')])
        self.assertEqual([c['passage_id'] for c in record['inferred_support']], ['p:ab', 'p:bc', 'p:rule'])
        self.assertEqual(set(self.dependents('passage', 'p:rule')), {applied})
        self.assertEqual(set(self.dependents('fact', reasoning.fact_id('ct:queue', 'ct:mode', 'ct:Durable'))), {applied})
        unrelated = self.record('ct:other', SUBCLASS, 'ct:Top')
        load(self.path, {'rules': [self.gate_rule(2, 'p:rule-2', valid_from='2026-06-01')]})
        stale = self.record('ct:order', *conclusion)['derivation']
        self.assertEqual((stale['version'], stale['freshness'], stale['mismatches']),
                         (1, 'stale', [dict(reason='rule version differs', rule_id='kb:fixture-acknowledge', version=1,
                                            selected_version=2)]))
        self.assertEqual(self.record('ct:other', SUBCLASS, 'ct:Top'), unrelated)
        self.reason()
        current = self.record('ct:order', *conclusion)
        self.assertEqual((current['derivation']['version'], current['derivation']['freshness']), (2, 'current'))
        self.assertEqual([c['passage_id'] for c in current['inferred_support']], ['p:ab', 'p:bc', 'p:rule-2'])
        with closing(ontology.open_db(self.path, 'read')) as db:
            self.assertEqual(db.execute("SELECT version,passage_id,valid_until FROM kb_inference_rule WHERE "
                                        "rule_id='kb:fixture-acknowledge' ORDER BY version").fetchall(),
                             [(1, 'p:rule', '2026-06-01'), (2, 'p:rule-2', None)])

    def test_two_paths_store_one_proof_and_the_surviving_path_keeps_the_claim(self):
        more = [self.fact('rc:A', SUBCLASS, 'rc:D', 'p:ad'), self.fact('rc:D', SUBCLASS, 'rc:C', 'p:dc')]
        self.load_chain(*more)
        target = ('rc:A', SUBCLASS, 'rc:C')
        record = self.record(*target)
        self.assertEqual(record['derivation']['proof_scope'], reasoning.PROOF_SCOPE)
        self.assertIn('other derivations can exist', reasoning.PROOF_SCOPE)
        paths = {'p:ab': ('rc:B', 'p:bc', {'original'}), 'p:ad': ('rc:D', 'p:dc', {'other'})}
        used, = {c['passage_id'] for c in record['inferred_support']} & set(paths)
        middle, second, documents = paths.pop(used)
        domain = [c for c in record['inferred_support'] if c['issuer'] == 'Fixture']
        self.assertEqual({c['passage_id'] for c in domain}, {used, second})
        self.assertEqual({c['document_id'] for c in domain}, documents)
        self.assertIn(record['fact_id'], self.dependents('passage', second))
        control = self.record('rc:Q', SUBCLASS, 'rc:C')
        self.reason(facts=[self.fact(middle, SUBCLASS, 'rc:C', second, valid_until='2026-01-01')])
        (first, (_, last, survivors)), = paths.items()
        kept = self.record(*target)
        domain = [c for c in kept['inferred_support'] if c['issuer'] == 'Fixture']
        self.assertEqual(({c['passage_id'] for c in domain}, {c['document_id'] for c in domain}), ({first, last}, survivors))
        self.assertEqual(self.record('rc:Q', SUBCLASS, 'rc:C'), control)

    def test_an_older_layer_without_trace_tables_keeps_its_fact_records(self):
        self.load_chain()
        with closing(sqlite3.connect(self.path)) as db, db:
            for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='view'").fetchall():
                db.execute(f'DROP VIEW "{name}"')
            db.execute('DROP TABLE kb_fact_premise')
            db.execute('DROP TABLE kb_fact_trace')
        record = self.record('rc:A', SUBCLASS, 'rc:C')
        self.assertEqual((record['passage_id'], record['inferred_support']), ('p:old', []))
        self.assertNotIn('derivation', record)


if __name__ == '__main__':
    unittest.main()
