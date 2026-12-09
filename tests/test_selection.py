import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Selection(unittest.TestCase):
    def review(self, stage, interference, observed, detail=None):
        resource = dict(id='clearance-review', when={'interference': True},
                        severe=True, needed_detail='detailed', observed=observed,
                        observed_detail=detail, cost_minutes=20,
                        avoided_rework_minutes=120 if interference else 0)
        record = dict(case='fixture-clearance', owner='designer', stage=stage,
                      decision='Can the interface location be frozen?',
                      inputs=dict(interference=interference, load='B', envelope='A'),
                      resources=[resource], prior_decisions=[
                          dict(id='support', input_versions={'load': 'A'}),
                          dict(id='opening', input_versions={'envelope': 'A'})])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'case.json'
            path.write_text(json.dumps(record))
            out = subprocess.check_output([sys.executable, '-B', ROOT/'scripts/package.py',
                                          'review-case', path], cwd=folder)
        result = json.loads(out)
        self.assertEqual(result['record'], record)
        return result

    def test_rare_severe_miss(self):
        row = self.review('concept', True, 'unused')['resources'][0]
        self.assertEqual((row['finding'], row['investigate_now']), ('missed', True))

    def test_context_changes_net_benefit(self):
        for stage, condition, expected, net in [('freeze', True, 'consistent', 100),
                                                ('screen', False, 'unnecessary', -20)]:
            result = self.review(stage, condition, 'on_time', 'detailed')
            self.assertEqual(result['resources'][0]['finding'], expected)
            self.assertEqual(result['resources'][0]['net_minutes'], net)
            row = result['record']['resources'][0]
            self.assertEqual(row['avoided_rework_minutes'] - row['cost_minutes'], net)

    def test_detailed_first_and_timing(self):
        for timing, detail, expected in [('on_time','detailed','consistent'),
                                         ('on_time','outline','wrong detail'),
                                         ('early','detailed','early'), ('late','detailed','late')]:
            row = self.review('first decision', True, timing, detail)['resources'][0]
            self.assertEqual(row['finding'], expected)

    def test_reopen_only_affected(self):
        rows = self.review('revision', None, 'unused')['prior_decisions']
        self.assertEqual([(r['disposition'],r['changed_inputs']) for r in rows],
                         [('reopen',['load']),('carry',[])])

    def test_source_successor_handoff(self):
        route = json.loads(subprocess.check_output([sys.executable,'-B',ROOT/'scripts/package.py',
                            'route','architect','--mode','local-retrieval']))
        self.assertIn('original citation',route['procedure']['content'])
        case = dict(facts={},scopes={},rule_versions={'step-comparison-fields':1})
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/'case.json'
            p.write_text(json.dumps(case))
            proof=json.loads(subprocess.check_output([sys.executable,'-B',ROOT/'kb/knowledge.py','--db',ROOT/'kb/engineering/engineering.sqlite3','infer',p]))
        row=next(r for r in proof['proof'] if r['rule']['id']=='step-comparison-fields')
        self.assertEqual(row['citation']['id'],'STEP-PROP')
        hits=json.loads(subprocess.check_output([sys.executable,'-B',ROOT/'kb/catalog.py','--db',ROOT/'kb/engineering/engineering.sqlite3','find',
                        'STEP7-PROP','--method','exact','--latest']))
        self.assertEqual(hits[0]['statement_id'],'STEP7-PROP')
