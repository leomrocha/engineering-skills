"""kb/merge_entities.py with a new empty database and invented records."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import merge_entities  # noqa: E402
import reasoning  # noqa: E402
from test_merge_kbs import PUMP_EN, build, form, meaning  # noqa: E402


def fact(subject, predicate, obj, **more):
    return dict(triple=[subject, predicate, obj], passage_id='P1', **more)


class MergeEntities(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / 'kb.sqlite3'
        build(self.path, 'P1', dict(
            entities=[dict(entity_id=e, kind='class') for e in ('ex:Pump', 'ex:PumpUnit', 'ex:Device', 'ex:Motor')],
            meanings=[meaning('m1', 'ex:Pump', 'P1', [PUMP_EN]), meaning('m2', 'ex:PumpUnit', 'P1', [PUMP_EN])],
            forms=[form('m1', 'pump', 'P1'), form('m2', 'pump unit', 'P1')],
            facts=[fact('ex:Pump', 'rdfs:subClassOf', 'ex:Device'), fact('ex:PumpUnit', 'rdfs:subClassOf', 'ex:Device'),
                   fact('ex:PumpUnit', 'dcterms:relation', 'ex:Pump'), fact('ex:Motor', 'dcterms:relation', 'ex:PumpUnit'),
                   fact('ex:Motor', 'rdfs:comment', 'ex:PumpUnit', object_kind='literal')],
            rules=[dict(rule_id='r', version=1, kind='kb', condition='c', action='a', passage_id='P1',
                        body=[['?x', 'rdfs:subClassOf', 'ex:PumpUnit']], head=['?x', 'rdf:type', 'ex:Device'])]))

    def run_command(self, items, *options):
        merges = self.folder / 'merges.json'
        merges.write_text(json.dumps(items), encoding='utf-8')
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            self.assertEqual(merge_entities.main([str(self.path), str(merges), *options]), 0)
        return json.loads(out.getvalue())

    def rows(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    ITEM = {'from': 'ex:PumpUnit', 'to': 'ex:Pump', 'reason': 'same machine'}

    def test_meanings_and_facts_move_and_the_history_keeps_the_earlier_rows(self):
        self.assertEqual(self.run_command([self.ITEM]),
                         dict(merged=1, meanings=1, moved=1, withdrawn=1, joined=0, self_facts=[['ex:PumpUnit', 'dcterms:relation', 'ex:Pump']],
                              rules=1, skipped=0, dry=False))
        self.assertEqual(self.rows('SELECT DISTINCT entity_id FROM kb_meaning'), [('ex:Pump',)])
        self.assertEqual(self.rows("SELECT status,replaced_by,valid_until=date('now','localtime') FROM kb_entity "
                                   "WHERE entity_id='ex:PumpUnit'"),
                         [('deprecated', 'ex:Pump', 1)])
        facts = self.rows('SELECT fact_id,subject,predicate,object,object_kind FROM kb_fact ORDER BY 2,3')
        self.assertEqual([f[1:] for f in facts], [
            ('ex:Motor', 'dcterms:relation', 'ex:Pump', 'entity'),
            ('ex:Motor', 'rdfs:comment', 'ex:PumpUnit', 'literal'),
            ('ex:Pump', 'rdfs:subClassOf', 'ex:Device', 'entity')])
        self.assertEqual(facts[0][0], reasoning.fact_id(*facts[0][1:]))
        self.assertEqual(self.rows("SELECT instr(body_pattern||body_sql,'PumpUnit'),instr(body_sql,'''ex:Pump''')>0 "
                                   'FROM kb_inference_rule'), [(0, 1)])
        self.assertEqual(self.rows("SELECT count(*) FROM hist_record_withdrawal WHERE table_name='kb_inference_rule'"), [(1,)])
        history = [(json.loads(r), t) for r, t in self.rows(
            "SELECT record,reason FROM hist_record_withdrawal WHERE table_name='kb_fact'")]
        self.assertEqual(sorted(r['object'] for r, _ in history), ['ex:Device', 'ex:Pump', 'ex:PumpUnit'])
        self.assertEqual({t for _, t in history}, {'merge of ex:PumpUnit into ex:Pump: same machine'})

    def test_a_fact_that_takes_other_values_gets_a_new_row_time(self):
        self.path.unlink()
        build(self.path, 'P1', dict(
            entities=[dict(entity_id=e, kind='class') for e in ('ex:Pump', 'ex:PumpUnit')],
            meanings=[meaning('m1', 'ex:Pump', 'P1', [PUMP_EN])], forms=[form('m1', 'pump', 'P1')],
            facts=[fact('ex:Pump', 'ex:mass', '12', object_kind='literal', valid_from='2010-01-01', valid_until='2015-01-01',
                        annotations={'source_scope': 'old'}),
                   fact('ex:PumpUnit', 'ex:mass', '12', object_kind='literal', valid_from='2016-01-01', annotations={'source_scope': 'new'})]))
        time = '2026-01-01T00:00:00.123456Z'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE kb_fact SET _created_at=?,_last_updated_at=?', (time, time))
        self.run_command([self.ITEM])
        ((annotations, changed),) = self.rows("SELECT annotations,_last_updated_at FROM kb_fact WHERE subject='ex:Pump' AND predicate='ex:mass'")
        self.assertIn('new', annotations)
        self.assertGreater(changed, time)
        self.assertEqual(self.rows('SELECT DISTINCT p._last_updated_at FROM src_fact_passage p JOIN kb_fact f USING(fact_id) '
                                   "WHERE f.subject='ex:Pump'"), [(time,)])

    def test_dry_run_stores_no_change(self):
        before = self.rows('SELECT * FROM kb_fact') + self.rows('SELECT * FROM kb_entity')
        self.assertEqual(self.run_command([self.ITEM], '--dry')['merged'], 1)
        self.assertEqual(self.rows('SELECT * FROM kb_fact') + self.rows('SELECT * FROM kb_entity'), before)

    def test_wrong_item_is_logged_and_the_others_go_on(self):
        log = self.folder / 'log.jsonl'
        result = self.run_command([{'from': 'ex:Absent', 'to': 'ex:Pump', 'reason': 'r'}, self.ITEM, self.ITEM,
                                   {'from': 'ex:Motor', 'to': 'ex:Device'}], '--log', str(log))
        self.assertEqual((result['merged'], result['skipped']), (1, 3))
        errors = [json.loads(line)['error'] for line in log.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(errors, ['ex:Absent: unknown entity', 'ex:PumpUnit: the entity is deprecated, replaced by ex:Pump',
                                  'ex:Motor: the item gives no reason'])

    def test_chain_of_merges_points_to_the_active_entity(self):
        self.run_command([self.ITEM, {'from': 'ex:Pump', 'to': 'ex:Device', 'reason': 'test'}])
        self.assertEqual(self.rows('SELECT entity_id,replaced_by FROM kb_entity WHERE replaced_by IS NOT NULL ORDER BY 1'),
                         [('ex:Pump', 'ex:Device'), ('ex:PumpUnit', 'ex:Device')])


if __name__ == '__main__':
    unittest.main()
