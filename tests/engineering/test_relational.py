import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402


class Relational(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work=Path(folder.name)
        self.seed=json.loads((ROOT/'kb/seed.json').read_text())

    def call(self,script,*args):
        return subprocess.check_output([sys.executable,'-B',ROOT/'kb'/script,*args],cwd=self.work,text=True)

    def test_exchange_of_an_invented_base(self):
        source,dest,stream=self.work/'source.sqlite3',self.work/'restored.sqlite3',self.work/'fixture.jsonl'
        self.call('knowledge.py','--db',source,'build','--seed',ROOT/'kb/seed.json')
        export=self.call('catalog.py','--db',source,'jsonl')
        stream.write_text(export)
        self.call('catalog.py','--db',dest,'restore',stream)
        self.assertEqual(self.call('catalog.py','--db',dest,'jsonl'),export)
        self.assertEqual(self.call('catalog.py','--db',dest,'find','verification'),self.call('catalog.py','--db',source,'find','verification'))
        triples=self.call('catalog.py','--db',source,'triples')
        self.assertIn('<',triples)
        self.assertEqual(self.call('catalog.py','--db',dest,'triples'),triples)

    @needs_old_schema
    def test_search(self):
        self.assertIn('NASA-VR',self.call('catalog.py','--db',DB,'triples'))
        def find(*args):return json.loads(self.call('catalog.py','--db',DB,'find',*args))
        self.assertEqual(find('Ingénierie des systèmes','--method','exact')[0]['statement_id'],'DBP-SE')
        self.assertGreater(len({r['issuer'] for r in find('--subject','verification')}),1)
        for mode in ('keyword','phrase','vector'):
            self.assertIn('NASA-VR',{r['statement_id'] for r in find('verification report','--method',mode)})
            self.assertEqual(find('abcdefghixyz','--method',mode),[])
        self.assertEqual(find('--source','doc-cacb209bedba9bca24a25638','--latest')[0]['statement_id'],'NASA-VR')
        historical=find('--publisher','NASA','--as-of','2010-01-01')
        self.assertTrue({'MCO-IMPULSE', 'MCO2-VALIDATE', 'NASA-VER-2007'} <= {r['statement_id'] for r in historical})
        old=find('--source','doc-cacb209bedba9bca24a25638','--as-of','2010-01-01')
        self.assertEqual([r['statement_id'] for r in old],['NASA-VER-2007'])
        self.assertEqual(old[0]['applicability'],'unknown')
        self.assertEqual(json.loads(self.call('catalog.py','--db',DB,'links','DBP-SE'))[0]['object_id'],'NASA-VR')

    @needs_old_schema
    def test_project_and_historical_rules(self):
        case=json.loads((ROOT/'kb/example.json').read_text())
        case['scopes']['historical_esa_software']='applicable'
        case['facts'].update(user_requirements_covered=[True],architecture_coverage_recorded=[False])
        path=self.work/'case.json';path.write_text(json.dumps(case))
        project=self.work/'run.sqlite3'
        self.call('knowledge.py','--db',DB,'infer',path,'--project-run',project)
        with sqlite3.connect(project) as db:
            self.assertEqual(db.execute("SELECT upstream_rule_id FROM conclusion_trace WHERE rule_id='trace' AND predicate='method_documented'").fetchone(),('method',))
            self.assertEqual(db.execute("SELECT rule_id,result FROM inference_conclusion WHERE rule_id LIKE 'pss-%' ORDER BY rule_id").fetchall(),[('pss-05-03','PASS'),('pss-05-04','FAIL')])
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
        with sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True) as db:
            self.assertFalse(db.execute("SELECT name FROM sqlite_schema WHERE name IN ('evidence','project_observation')").fetchall())

    @needs_old_schema
    def test_bm25_historical_filters_and_corpus(self):
        rows=json.loads(self.call('catalog.py','--db',DB,'find','verification','--subject','verification',
                        '--publisher','NASA','--as-of','2010-01-01','--applicability','unknown'))
        self.assertEqual([r['statement_id'] for r in rows],['NASA-VER-2007'])
        ed=rows[0]['edition_id']
        undated=json.loads(self.call('catalog.py','--db',DB,'find','verification','--edition',ed))
        # Without a date the reply gives the reason of the unknown applicability. The other fields are equal.
        self.assertTrue(all('the question names no date' in row.pop('applicability_reason') for row in undated))
        self.assertEqual(undated,rows)
        export=self.work/'export.jsonl'
        export.write_text(self.call('catalog.py','--db',DB,'jsonl'))
        # The tracked database is the one file of these records.
        db=self.work/'fresh.sqlite3'
        done=subprocess.run([sys.executable,'-B',ROOT/'kb/catalog.py','--db',db,'restore',export],cwd=self.work,text=True,capture_output=True)
        self.assertNotEqual(done.returncode,0)
        self.assertIn(f'The records belong to the existing file {DB}',done.stderr)
        self.assertFalse(db.exists())

    @needs_old_schema
    def test_the_tracked_export_holds_each_row_of_the_database(self):
        export=self.call('catalog.py','--db',DB,'jsonl').splitlines()
        tracked=(ROOT/'kb/corpus.jsonl').read_text().splitlines()
        absent=len(set(export)-set(tracked))
        extra=len(set(tracked)-set(export))
        self.assertEqual((absent,extra),(0,0),f'kb/corpus.jsonl lacks {absent} rows of the database and holds {extra} other rows')
