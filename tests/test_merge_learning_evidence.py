"""Independent merge regressions. SQLite operations below use a single in-memory DB."""
import json
from contextlib import closing
from dataclasses import asdict, replace
import hashlib
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools/kb-identity'), str(ROOT/'kb')]
from comparison_inputs import Destination, CommittedView, _read_transaction, Input, PolicyVersion, comparisons, affected_references, changed_locators
from merge_evidence import selected_trace_supported, CitationScope, Derivation, PassageLink, exact_passage_link, finite_proofs, independent_citation, scoped_triples
from row_differences import record_receipt, record_order, row_difference
from row_write import write


POLICY = PolicyVersion('schema-1','keys-1','roles-1','codec-1','rules-1')
class FixtureView:
    """Fixture digest. The integration reader must provide its own production evidence."""
    digest: str

    def __init__(self):
        raise TypeError('construct a view from synthetic rows')

    @classmethod
    def from_text_rows(cls, rows, *, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL):
        """Hash committed rows in a private database created and closed within this call."""
        if type(rows) is not tuple or any(type(value) is not str for value in rows):
            raise TypeError('expected a tuple of synthetic text values')
        if autocommit is not True and autocommit != sqlite3.LEGACY_TRANSACTION_CONTROL:
            raise ValueError('expected legacy transaction control or autocommit=True')
        with closing(sqlite3.connect(':memory:', uri=False, autocommit=autocommit)) as db:
            with db:
                db.execute('CREATE TABLE data(v TEXT)')
                db.executemany('INSERT INTO data VALUES (?)', ((value,) for value in rows))
            db.execute('PRAGMA query_only=ON')
            with _read_transaction(db):
                db.execute('SELECT count(*) FROM main.sqlite_schema').fetchone()
                digest = hashlib.sha256(db.serialize(name='main')).hexdigest()
        return CommittedView(digest)


def memory_view(value):
    return FixtureView.from_text_rows((value,))


def destination(value, binding='fixture/project-one'):
    return Destination(binding, memory_view(value))


class ComparisonTests(unittest.TestCase):
    def test_reordering_duplicates_and_blocked_inputs(self):
        a = Input('engineering', 'path/A', memory_view('a'))
        rows = [a, replace(a, locator='path/B'), replace(a, locator='path/C', view=memory_view('b'))]
        def encode(inputs):
            work, blocked = comparisons(inputs, {'engineering':destination('b')}, POLICY)
            self.assertEqual(len(work), 2)
            self.assertIn(('path/A', 'path/B'), dict(work).values())
            self.assertEqual(blocked, ())
            return json.dumps(([asdict(k) | {'locators': loc} for k,loc in work], list(map(asdict,blocked)))).encode()
        self.assertEqual(encode(rows), encode(reversed(rows)))
        self.assertEqual(a.view,memory_view('a'))
        self.assertNotEqual(a.view,memory_view('b'))
        with self.assertRaises(ValueError):
            encode([a, replace(a, view=memory_view('c'))])

    def test_uncertain_sidecars_block_cache_admission(self):
        inputs = [Input('db',state,None,state) for state in ('WAL changed','rollback journal','unknown')]
        work, blocked = comparisons(inputs, {'db':destination('b')}, POLICY)
        self.assertEqual(work, ())
        self.assertEqual(set(inputs),set(blocked))

    def test_digest_strings_cannot_admit_either_side(self):
        a = Input('db','A',memory_view('a'))
        with self.assertRaises(ValueError):
            comparisons([a], {'db':'a'*64}, POLICY)
        with self.assertRaises(ValueError):
            comparisons([replace(a,view='a'*64)], {'db':destination('a')}, POLICY)
    def test_external_connections_with_ambiguous_pragmas_are_ineligible(self):
        for name in ('', 'file::memory:?cache=shared'):
            with self.subTest(name=name):
                db = sqlite3.connect(name, uri=name.startswith('file:'))
                try:
                    db.execute('CREATE TABLE synthetic(x)')
                    db.execute('PRAGMA journal_mode=MEMORY')
                    db.execute('PRAGMA query_only=ON')
                    self.assertEqual(db.execute('PRAGMA database_list').fetchall(),[(0,'main','')])
                    self.assertEqual(db.execute('PRAGMA journal_mode').fetchone(),('memory',))
                    with self.assertRaises(TypeError):
                        FixtureView.from_text_rows(db)
                finally:
                    db.close()

    def test_reject_paths_and_wal_without_opening_either(self):
        with patch.object(sqlite3, 'connect') as connect:
            for value in (Path('fixture.sqlite3'), 'file:fixture.sqlite3?mode=ro', Path('fixture.sqlite3-wal')):
                with self.assertRaises(TypeError):
                    FixtureView.from_text_rows(value)
            connect.assert_not_called()

    def test_owned_transaction_cleanup_in_both_modes(self):
        for mode in (sqlite3.LEGACY_TRANSACTION_CONTROL, True):
            with self.subTest(autocommit=mode):
                self.assertIsInstance(FixtureView.from_text_rows(('x',), autocommit=mode), CommittedView)
                db = sqlite3.connect(':memory:', uri=False, autocommit=mode)
                try:
                    with _read_transaction(db):
                        self.assertTrue(db.in_transaction)
                    self.assertFalse(db.in_transaction)
                    with self.assertRaisesRegex(RuntimeError, 'capture failed'), _read_transaction(db):
                        raise RuntimeError('capture failed')
                    self.assertFalse(db.in_transaction)
                    db.execute('BEGIN')
                    db.execute('CREATE TABLE pending(x)')
                    with self.assertRaisesRegex(ValueError,'idle'), _read_transaction(db):
                        self.fail('must reject a transaction owned by the caller')
                    self.assertTrue(db.in_transaction)
                    self.assertEqual(db.execute('SELECT count(*) FROM pending').fetchone(), (0,))
                    db.execute('ROLLBACK')
                finally:
                    db.close()

    def test_invalidation(self):
        inputs = [Input('db', 'A', memory_view('a')), Input('db', 'B', memory_view('b'))]
        def keys(rows=inputs, dest='c', policy=POLICY):
            return set(dict(comparisons(rows, {'db':destination(dest)}, policy)[0]))
        original = keys()
        other = comparisons([replace(r,database='other') for r in inputs], {'other':destination('c')}, POLICY)
        self.assertTrue(original.isdisjoint(dict(other[0])))
        self.assertEqual(len(original & keys([replace(inputs[0],view=memory_view('d')),inputs[1]])), 1)
        for changed in [keys(dest='d')] + [keys(policy=replace(POLICY, **{k:'2'})) for k in vars(POLICY)]:
            self.assertTrue(original.isdisjoint(changed))
        self.assertEqual(affected_references({'A'}, [('A','old'),('old','leaf'),('else','unaffected')],
                                             [('A','new'),('new','A'),('else','unaffected')]),
                         {'A','new','old','leaf'})

    def test_equal_bytes_retargeted_binding_invalidates_reuse(self):
        inputs = [Input('db','A',memory_view('a'))]
        view = memory_view('same')
        old = comparisons(inputs, {'db': Destination('path/one',view)}, POLICY)
        new = comparisons(inputs, {'db': Destination('path/two',view)}, POLICY)
        self.assertTrue(set(dict(old[0])).isdisjoint(dict(new[0])))
        self.assertEqual(changed_locators(old,new), {('db','A')})
        with self.assertRaises(ValueError):
            comparisons(inputs, {'db': Destination('',view)}, POLICY)

    def test_edge_only_changes_invalidate_dependents(self):
        common = {('claim','report'),('x','independent')}
        old = common | {('A','claim'),('claim','removed')}
        new = common | {('B','claim'),('claim','added')}
        self.assertEqual(affected_references([], old,new), {'claim','report','removed','added'})
        self.assertFalse(affected_references([], common,common))

    def test_removal_retarget_and_sidecar_invalidate_locator_dependents(self):
        a = Input('db','A',memory_view('a'))
        b = replace(a,locator='B')
        dest = {'db':destination('f')}
        old = comparisons([a,b],dest,POLICY)
        for current in ([a], [a,replace(b,view=memory_view('b'))], [a,replace(b,view=None,blocked_reason='WAL appeared')]):
            affected = changed_locators(old, comparisons(current,dest,POLICY))
            self.assertEqual(affected, {('db','B')})
            self.assertEqual(affected_references(affected,[(('db','B'),'claim')],[('claim','proof')]),
                             {('db','B'),'claim','proof'})
        self.assertEqual(changed_locators(old,comparisons([a,b],{'db':destination('c')},POLICY)),{('db','A'),('db','B')})

    def test_typed_order(self):
        keys = [record_order('db','table',(v,), (1,)) for v in (None,1,1.0,'1',b'1')]
        self.assertEqual(len(set(keys)), 5)
        self.assertEqual(sorted(keys), sorted(reversed(keys)))

    def test_typed_receipt_collision(self):
        def row(key, value):
            return 'db','t',(key,), (1,), {'v':value}
        rows = [row(key,key) for key in (None,1,1.0,'1',b'1',0.0,-0.0)]
        encoded = record_receipt(rows)
        self.assertEqual(encoded,record_receipt(reversed(rows)))
        self.assertEqual(len(json.loads(encoded)),len(rows))
        self.assertEqual(encoded,record_receipt(rows+rows))
        for value in (b'1',1.0,None):
            with self.assertRaisesRegex(ValueError,'conflicting'):
                record_receipt([row('same',1),row('same',value)])


class EvidenceTests(unittest.TestCase):
    def test_selected_extraction(self):
        pin = PassageLink('edition','reader','2','--text','run:2','a'*64,'p','b'*64,'section:1','paragraph 2',12,18)
        self.assertTrue(exact_passage_link(pin, {pin}))
        self.assertFalse(exact_passage_link(pin,{pin,replace(pin,text_sha256='c'*64)}))
        for field, value in [('run_locator','run:1'),('tool_version','1'),('edition_id','other'),
                             ('text_sha256','c'*64),('span_sha256','c'*64),('passage_id','q'),('arguments',None)]:
            self.assertFalse(exact_passage_link(pin,{replace(pin, **{field:value})}))

        self.assertFalse(exact_passage_link(replace(pin, arguments=None), {replace(pin,arguments=None)}))

    def test_passage_reuse_and_equal_bytes_at_another_offset(self):
        pin = PassageLink('edition','reader','2','','run:2','a'*64,'p','b'*64,'s','paragraph 2',12,18)
        for other in (replace(pin,start=24,end=30),replace(pin,section_id='s2'),replace(pin,source_locator='p3')):
            self.assertFalse(exact_passage_link(pin,{other}))
            self.assertFalse(exact_passage_link(pin,{pin,other}))
        another = replace(pin,edition_id='other edition')
        self.assertTrue(all(exact_passage_link(p,{pin,another}) for p in (pin,another)))

    def test_selected_trace_cannot_borrow_another_proof(self):
        cyclic = Derivation('a',('a',),'r',1,'run1',1)
        alternate = Derivation('a',('leaf',),'r',1,'run1',1)
        args = ({'a','leaf'}, [cyclic,alternate], {('r',1)})
        self.assertIn('a',finite_proofs(*args))
        self.assertFalse(selected_trace_supported('a',{'a':cyclic},*args))
        self.assertTrue(selected_trace_supported('a',{'a':alternate},*args))
        for wrong in (replace(alternate,run_id='run2'),replace(alternate,round=2)):
            self.assertFalse(selected_trace_supported('a',{'a':wrong},*args))

    def test_blank_nodes_preserve_graph(self):
        from rdflib import BNode, Literal, URIRef
        root,p = URIRef('urn:root'),URIRef('urn:edge')
        b = BNode('same')
        triples = [(root,p,b),(b,p,b),(b,p,Literal('same'))]
        left = scoped_triples('edition-A/graph',triples)
        right = scoped_triples('edition-B/graph',reversed(triples))
        self.assertEqual(len(left | right), 6)
        for scope,graph in [('edition-A/graph',left),('edition-B/graph',right)]:
            node = (scope,b)
            self.assertEqual(graph,{(root,p,node),(node,p,node),(node,p,Literal('same'))})

    def test_overlapping_citations(self):
        a = CitationScope('condition','bridge','annual',frozenset({'A','B'}))
        b = replace(a,source_origins=frozenset({'B','C'}))
        self.assertFalse(independent_citation(a,b))
        self.assertIsNone(independent_citation(a,replace(b,source_origins=frozenset())))
        independent = replace(b,source_origins=frozenset({'C'}))
        self.assertTrue(independent_citation(a,independent))
        self.assertIsNone(independent_citation(a,replace(independent,scope='tunnel')))

    def test_cycles_and_independent_support(self):
        edges = [('p',['p']),('a',['b']),('b',['a']),('ok',['leaf']),('both',['leaf','absent']),('empty',[])]
        steps = [Derivation(c,tuple(ps),'rule',2,'run1',1) for c,ps in edges]
        steps.append(Derivation('inactive',('leaf',),'rule',1,'run1',1))
        active = {('rule',2)}
        self.assertEqual(finite_proofs({'leaf'}, steps, active), {'leaf','ok'})
        steps.append(Derivation('a',('ok',),'rule',2,'run1',2))
        self.assertEqual(finite_proofs({'leaf'}, steps, active), {'leaf','ok','a','b'})


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT/'kb/schema.sql').read_text())
        self.db.executescript((ROOT/'kb/ontology.sql').read_text())

    def entity(self, name):
        write(self.db,'kb_entity',columns=('entity_id','kind','valid_until'),
              values=(name,'class','2030-07-01'))

    def test_expiry_and_ingestion(self):
        self.entity('x')
        row = dict(self.db.execute('SELECT * FROM kb_entity').fetchone())
        self.assertEqual(row_difference(row,row,dict(row)), ('exact repeat',()))
        newer = dict(row, _last_updated_at='later')
        self.assertEqual(row_difference(row,row,newer)[0], 'processing-only change')
        newer.update(valid_until='2031-01-01')
        self.assertEqual(row_difference(row,row,newer), ('unresolved',('_last_updated_at','valid_until')))
        del newer['valid_until']
        self.assertEqual(row_difference(row,row,newer), ('unresolved',('valid_until',)))

    def test_deferred_failure_does_not_advance_transaction_marker(self):
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('CREATE TABLE fixture_progress(step INTEGER)')
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute('PRAGMA defer_foreign_keys=ON')
            self.entity('would-rollback')
            self.db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES ('s','missing','p')")
            self.db.execute('INSERT INTO fixture_progress VALUES (1)')
        for table in ('kb_entity','document_section','fixture_progress'):
            self.assertEqual(self.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    def test_replay_decision_requires_no_write_statement(self):
        self.db.execute('CREATE TABLE fixture_progress(step INTEGER)')
        with self.db:
            self.entity('x')
            self.db.execute('INSERT INTO fixture_progress VALUES (1)')
        before = self.db.total_changes
        self.db.execute('PRAGMA query_only=ON')
        current = dict(self.db.execute("SELECT * FROM kb_entity WHERE entity_id='x'").fetchone())
        candidate = dict(current, _last_updated_at='2090-01-01T00:00:00.000000Z')
        self.assertEqual(row_difference(current,current,candidate)[0],'processing-only change')
        self.assertEqual(self.db.total_changes,before)
        self.assertEqual(self.db.execute('SELECT step FROM fixture_progress').fetchall()[0][0],1)

    def test_halfway_failure_and_duplicate_replay(self):
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.entity('x')
            self.entity('x')
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_entity').fetchone()[0], 0)
        with self.db:
            self.entity('x')
        original = tuple(self.db.execute('SELECT * FROM kb_entity').fetchone())
        before = self.db.total_changes
        with self.db:
            write(self.db,'kb_entity',columns=('entity_id','kind','valid_until'),
                  values=('x','class','2030-07-01'),conflict='IGNORE',times=('2090-01-01','2090-01-01'))
        self.assertEqual(self.db.total_changes,before)
        self.assertEqual([tuple(r) for r in self.db.execute('SELECT * FROM kb_entity')], [original])
