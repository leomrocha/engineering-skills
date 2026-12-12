"""Installed exact terminology lookup, ambiguity and every archived Appendix A/B locator."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='nasa-ab-terms'
SHA='3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e'


class TermsHandoff(unittest.TestCase):
    def cmd(self,path,*args,data=None):
        r=subprocess.run([sys.executable,'-B',ROOT/path,*args],input=json.dumps(data),text=True,capture_output=True,check=True)
        return json.loads(r.stdout)

    @needs_old_schema
    def test_ambiguous_exact_with_filters(self):
        route=self.cmd('scripts/package.py','route','research-clerk','--mode','local-retrieval')
        self.assertEqual(route['procedure']['id'],'knowledge-search')
        def find(term,**extra):
            query=dict(term=term,method='exact',snapshot=PIN,publisher='NASA',kind='definition')
            return self.cmd('kb/resources.py','--db',DB,'discover',data=dict(query,**extra))
        acronym=find('AADL')
        expanded=find('Architecture Analysis and Design Language')
        self.assertEqual([(r['id'],r['locator']) for r in acronym],[(r['id'],r['locator']) for r in expanded])
        self.assertIn('A-202-03',acronym[0]['id'])
        ed=acronym[0]['edition_id']
        term='Product Realization'
        results=find(term,edition=ed)
        self.assertEqual([r['id'] for r in results],['R-SEH-NTRS-TERM-B-223-08','R-SEH-NTRS-TERM-B-225-08'])
        self.assertEqual(find(term,edition=ed,publisher='ESA'),[])
        statement_hits=self.cmd('kb/catalog.py','--db',DB,'find',term,'--method','exact','--publisher','NASA','--edition',ed,'--kind','definition')
        self.assertEqual([r['statement_id'] for r in statement_hits],[r['statement_id'] for r in results])
        for row,page,meaning in zip(statement_hits,['223','225'],['work of making','intended output']):
            self.assertIn('printed p. '+page,row['locator'])
            self.assertIn(meaning,row['statement_text'])
        for row in results:
            result=self.cmd('kb/resources.py','--db',DB,'evaluate',data=dict(id=row['id'],rev=row['rev'],snapshot=PIN,scope=row['scope'],facts={}))
            self.assertEqual(result['outcome'],'UNKNOWN')

    @needs_old_schema
    def test_every_pinned_locator_via_stdio(self):
        cases=[json.loads(l) for l in (ROOT/'kb/engineering/depth'/PIN/'lookup-cases.jsonl').read_text().splitlines()]
        self.assertEqual(len(cases),426)
        requests=[dict(id=1,method='initialize',params=dict(protocolVersion='2025-06-18')),dict(method='notifications/initialized')]
        for n,c in enumerate(cases,2):
            requests.append(dict(id=n,method='tools/call',params=dict(name='source',arguments=dict(id=c['id'],rev=1,snapshot=PIN))))
        r=subprocess.run([sys.executable,'-B',ROOT/'kb/resources.py','--db',DB,'mcp'],text=True,capture_output=True,check=True,
                         input=''.join(json.dumps(dict(jsonrpc='2.0',**q))+'\n' for q in requests))
        replies=r.stdout.splitlines()[1:]
        self.assertEqual(len(replies),len(cases))
        for c,line in zip(cases,replies):
            block=json.loads(line)['result']['structuredContent']['result']
            self.assertEqual((block['citation']['statement_id'],block['citation']['locator']),(c['statement'],c['locator']))
            self.assertIn((block['original_url'],SHA),[(k['url'],k['sha256']) for k in block['citation']['representations']])
