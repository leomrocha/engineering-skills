"""Exercise the in-place runner using four synthetic databases and sealed receipts."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'kb-identity'))
from graph_gate import CANONICAL
from in_place import GATES, row_sha, run, state, target_sha
from preflight import hash_file, json_bytes


SCHEMA = """
CREATE TABLE edition(edition_id TEXT PRIMARY KEY, digest TEXT, status TEXT);
CREATE TABLE fact(fact_id TEXT PRIMARY KEY, edition_id TEXT REFERENCES edition, origin TEXT, proposition TEXT);
CREATE TABLE proof(fact_id TEXT REFERENCES fact, premise_id TEXT REFERENCES fact, PRIMARY KEY(fact_id,premise_id));
"""


def seed(db, suffix):
    db.executescript(SCHEMA)
    db.execute('INSERT INTO edition VALUES(?,?,?)', ('ed-'+suffix, 'original-pin', 'historical'))
    db.executemany('INSERT INTO fact VALUES(?,?,?,?)', [
        ('a-'+suffix, 'ed-'+suffix, 'asserted', 'a sub b'),
        ('b-'+suffix, 'ed-'+suffix, 'derived', 'a sub a'),
    ])
    db.execute('INSERT INTO proof VALUES(?,?)', ('b-'+suffix, 'a-'+suffix))
    db.commit()


def edit(table, row, pkey_length, **changes):
    return dict(table=table, old_key=row[:pkey_length], old_row_sha256=row_sha(row), set=changes)


class InPlaceTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.receipts = self.root / 'receipts'
        self.receipts.mkdir()
        self.plan = {'version': 1, 'kind': 'identity-only', 'unresolved_required_semantics': [],
                     'databases': {}, 'approved_parity_receipts': {}}
        with closing(sqlite3.connect(':memory:')) as target:
            seed(target, 'new')
            expected = state(target, 'main')
        for alias, file in CANONICAL.items():
            path = self.root / file
            path.parent.mkdir(exist_ok=True, parents=True)
            with closing(sqlite3.connect(path)) as db:
                seed(db, 'old')
                before = state(db, 'main')
            self.plan['databases'][alias] = dict(path=file, sha256=hash_file(path), before=before,
                                                after=deepcopy(expected), edits=[
                edit('edition', ('ed-old', 'original-pin', 'historical'), 1, edition_id='ed-new'),
                edit('fact', ('a-old', 'ed-old', 'asserted', 'a sub b'), 1, fact_id='a-new', edition_id='ed-new'),
                edit('fact', ('b-old', 'ed-old', 'derived', 'a sub a'), 1, fact_id='b-new', edition_id='ed-new'),
                edit('proof', ('b-old', 'a-old'), 2, fact_id='b-new', premise_id='a-new'),
            ])

    def seal(self):
        for gate in GATES:
            file = self.receipts / (gate+'.json')
            file.write_bytes(json_bytes(dict(gate=gate, target_sha256=target_sha(self.plan), status='pass')))
            self.plan['approved_parity_receipts'][gate] = hash_file(file)

    def assert_original_bytes(self):
        for pin in self.plan['databases'].values():
            self.assertEqual(hash_file(self.root / pin['path']), pin['sha256'])

    def test_rehearsal_is_deterministic_and_commit_keeps_evidence_and_both_origins(self):
        self.seal()
        self.assertEqual(run(self.root, self.plan, self.receipts), run(self.root, self.plan, self.receipts))
        self.assert_original_bytes()
        self.assertEqual(run(self.root, self.plan, self.receipts, apply=True)['mode'], 'applied')
        for file in CANONICAL.values():
            with closing(sqlite3.connect(self.root/file)) as db:
                self.assertEqual(db.execute('SELECT * FROM edition').fetchall(),
                                 [('ed-new','original-pin','historical')])
                self.assertEqual(db.execute('SELECT origin,proposition FROM fact ORDER BY origin').fetchall(),
                                 [('asserted','a sub b'),('derived','a sub a')])
                self.assertEqual(db.execute('SELECT * FROM proof').fetchall(), [('b-new','a-new')])

    def test_any_unexpected_target_state_rolls_back_every_file(self):
        target = self.plan['databases']['controlled-language']['after']
        target['tables']['proof']['sha256'] = 'f' * 64
        self.seal()
        with self.assertRaisesRegex(ValueError, 'target row or index'):
            run(self.root, self.plan, self.receipts, apply=True)
        self.assert_original_bytes()

    def test_read_only_preview_rejects_missing_edge_duplicate_key_and_wrong_row_hash(self):
        original = deepcopy(self.plan)
        for case, error in [('missing','omits an incoming'), ('duplicate','already exists'),
                            ('hash','old row hash'), ('payload','non-key')]:
            with self.subTest(case=case):
                self.plan = deepcopy(original)
                edits = self.plan['databases']['engineering']['edits']
                if case == 'missing':
                    edits.pop()
                elif case == 'duplicate':
                    edits[1]['set']['fact_id'] = 'b-old'
                elif case == 'hash':
                    edits[0]['old_row_sha256'] = '0'*64
                else:
                    edits[0]['set']['status'] = 'active'
                self.seal()
                with self.assertRaisesRegex(ValueError, error):
                    run(self.root, self.plan, self.receipts)
                self.assert_original_bytes()

    def test_unresolved_semantics_and_mismatched_approval_fail_before_writes(self):
        self.seal()
        self.plan['unresolved_required_semantics'] = ['fact scope']
        with self.assertRaisesRegex(ValueError, 'unresolved semantics'):
            run(self.root, self.plan, self.receipts, apply=True)
        self.plan['unresolved_required_semantics'] = []
        self.plan['databases']['engineering']['edits'][0]['old_row_sha256'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'does not cover'):
            run(self.root, self.plan, self.receipts, apply=True)
        self.assert_original_bytes()

    def test_sealed_resource_rows_require_a_separate_transition(self):
        spec = self.plan['databases']['engineering-resources']
        path = self.root / spec['path']
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE snapshot_export_seal(snapshot_id TEXT PRIMARY KEY, canonical_rows_sha256 TEXT);
                CREATE TABLE source_statement(statement_id TEXT PRIMARY KEY, text TEXT);
                INSERT INTO source_statement VALUES('old','recorded content');
            """)
            spec['before'] = state(db, 'main')
        spec['after'] = deepcopy(spec['before'])
        spec['edits'] = [edit('source_statement', ('old', 'recorded content'), 1, statement_id='new')]
        spec['sha256'] = hash_file(path)
        self.seal()
        with self.assertRaisesRegex(ValueError, 'sealed resource'):
            run(self.root, self.plan, self.receipts, apply=True)
        self.assert_original_bytes()
