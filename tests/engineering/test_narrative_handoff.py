"""Installed paragraph discovery, missing-input handoff, and historical ESA source navigation."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='nasa-narrative-04-06'
NASA=('https://ntrs.nasa.gov/api/citations/20170001761/downloads/20170001761.pdf','3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e')
ESA=('https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf','9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22')


class NarrativeHandoff(unittest.TestCase):
    def cmd(self,script,*args,data=None):
        run=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
        return json.loads(run.stdout)

    def op(self,operation,**data):
        return self.cmd('kb/resources.py','--db',DB,operation,data=data)

    def source(self,pin,representation):
        s=self.op('source',**pin)
        self.assertEqual(s['original_url'],representation[0])
        self.assertIn(representation,[(r['url'],r['sha256']) for r in s['citation']['representations']])
        return s['citation']['locator']

    @needs_old_schema
    def test_search_nasa_and_follow(self):
        role=self.cmd('scripts/package.py','route','research-clerk','--mode','local-retrieval')
        self.assertEqual(role['procedure']['id'],'knowledge-search')
        hits=self.op('discover',term='conceptual design stakeholder expectations operations concept derived requirements',publisher='NASA',kind='reference',method='keyword',snapshot=PIN)
        key='R-SEH-NTRS-PASSAGE-035018cc7f1c60e0'
        hit=next(r for r in hits if r['id']==key)
        pin=dict(id=key,rev=hit['rev'],snapshot=PIN)
        paragraph=self.op('get',**pin)
        loc=self.source(pin,NASA)
        self.assertIn('PDF p. 99 (printed p. 86), layout lines 1–13',loc)
        self.assertIn('layout lines 15–18',loc)
        self.assertEqual(self.op('evaluate',**pin,scope=paragraph['scope'],facts={})['outcome'],'UNKNOWN')
        link=next(l for l in paragraph['links'] if l['relation']=='related_to')
        tp=dict(id=link['target'],rev=link['rev'],snapshot=PIN)
        decision=self.op('get',**tp)
        q=dict(tp,scope=decision['scope'])
        facts=dict(comparison_basis='stakeholder expectations')
        missing=self.op('evaluate',**q,facts=facts)
        self.assertEqual(missing['outcome'],'UNKNOWN')
        self.assertIn('operations_concept',missing['missing_facts'])
        self.assertEqual(self.op('evaluate',**q,facts=dict(facts,operations_concept='considered'))['outcome'],'PASS')

    @needs_old_schema
    def test_esa_historical_locator_and_glossary(self):
        key='R-ESA-SR-USER-TRACE'
        old=self.op('get',id=key,rev=1,snapshot='esa-base-01')
        new=self.op('get',id=key,rev=2,snapshot=PIN)
        self.assertIn('printed p. D-1',old['citation']['locator'])
        self.assertIn('printed F-1, PDF p. 65',new['citation']['locator'])
        pin=dict(id='R-ESA-SR-ITEMS-GLOSS-AD',rev=1,snapshot=PIN)
        glossary=self.op('get',**pin)
        self.assertEqual(glossary['kind'],'definition')
        self.assertIn('Architectural Design',glossary['details']['interpretation'])
        self.assertIn('PDF p. 59',self.source(pin,ESA))
        self.assertEqual(self.op('evaluate',**pin,scope=glossary['scope'],facts={})['outcome'],'UNKNOWN')
