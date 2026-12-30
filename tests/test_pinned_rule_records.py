"""Each rule pin of the resource layer has its record in kb_inference_rule. A synthetic database of the statement layer."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import ontology  # noqa: E402
import relational  # noqa: E402

SEED = json.loads((ROOT / 'kb/seed.json').read_text())


class Pins(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'kb.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            relational.build(db, SEED)
            with db:
                ontology.create(db)
            with db:
                # The state of an earlier layer: pins, a table inference_rule with one of them, and no record of either.
                db.execute('CREATE TABLE resource_rule(resource_id TEXT,resource_revision INTEGER,rule_id TEXT,rule_version INTEGER)')
                db.executemany('INSERT INTO resource_rule VALUES(?,?,?,?)', [('R1', 1, 'method', 1), ('R2', 1, 'method', 1), ('R2', 1, 'trace', 1)])
                db.execute('CREATE TABLE inference_rule(rule_id TEXT,version INTEGER,kind TEXT,condition TEXT,action TEXT,status TEXT,'
                           'valid_from TEXT,valid_until TEXT)')
                db.execute("INSERT INTO inference_rule VALUES('method',1,'case','the old condition','the old action','withdrawn',NULL,'2020-01-01')")
                db.execute("DELETE FROM kb_inference_rule WHERE rule_id IN ('method','trace')")

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT rule_id,condition,status,valid_until,passage_id FROM kb_inference_rule WHERE rule_id IN "
                              "('method','trace') ORDER BY 1").fetchall()

    def test_structure_names_the_pins_without_a_record(self):
        with closing(ontology.open_db(self.path)) as db:
            ontology.use_as_of(db, None)
            self.assertEqual(ontology.unrecorded_pins(db), [['method', 1], ['trace', 1]])
            self.assertEqual(ontology.structure(db, [], [])['pinned_rule_without_record']['count'], 2)
        self.assertEqual(self.rows(), [])

    def test_an_upgrade_adds_each_record_with_the_state_of_the_earlier_row(self):
        cited = {r['id']: 'psg:' + r['citation'] for r in SEED['rules']}
        for _ in range(2):      # a second upgrade adds nothing
            with closing(ontology.open_db(self.path, 'load')) as db:
                ontology.load(db, {})
            rows = self.rows()
            self.assertEqual(rows[0], ('method', 'the old condition', 'withdrawn', '2020-01-01', cited['method']))
            self.assertEqual((rows[1][0], rows[1][1][:17], *rows[1][2:]), ('trace', 'All premises pass', 'active', None, cited['trace']))
            self.assertEqual(len(rows), 2)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM inference_rule').fetchone(), (1,))
            self.assertEqual(ontology.unrecorded_pins(db), [])

    def test_a_layer_without_pins_has_none(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DROP TABLE resource_rule')
            self.assertEqual(ontology.unrecorded_pins(db), [])

    def test_the_count_of_statements_stays_equal_for_more_records(self):
        """A server answers each statement over a line, so records() sends one statement for each table."""
        with closing(sqlite3.connect(self.path)) as db:
            sent, counts = [], []
            for copied in (False, True):
                if copied:
                    names = ','.join(row[1] for row in db.execute('PRAGMA table_info(source_statement)') if row[1] != 'statement_id')
                    db.execute(f"INSERT INTO source_statement(statement_id,{names}) SELECT 'copy-'||statement_id,{names} FROM source_statement")
                found = {}
                for table in ('rule', 'evidence'):
                    db.set_trace_callback(sent.append)
                    found[table] = relational.records(db, table)
                    db.set_trace_callback(None)
                    self.assertTrue(found[table])
                counts.append(len(sent))
                sent.clear()
            self.assertEqual(counts, [5, 5])        # two for the rules, three for the evidence
            inputs = {rule['id']: rule['inputs'] for rule in SEED['rules']}
            self.assertEqual({rule['id']: rule['inputs'] for rule in found['rule']}, inputs)


if __name__ == '__main__':
    unittest.main()
