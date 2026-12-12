"""Installed historical ESA reviewer: issue actual MCP tool calls using synthetic project facts."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from old_schema import OLD_SCHEMA_DB as DB, needs_old_schema  # noqa: E402
PIN='esa-07'


class EsaPhaseHandoff(unittest.TestCase):
    @needs_old_schema
    def test_reviewer_phase_and_authority(self):
        def run(script,*args,text=''):
            proc=subprocess.run([sys.executable,'-B',ROOT/script,*args],input=text,text=True,capture_output=True,check=True)
            return proc.stdout
        role='independent-technical-reviewer'
        self.assertNotIn('procedure',json.loads(run('scripts/package.py','route',role)))
        route=json.loads(run('scripts/package.py','route',role,'--mode','local-retrieval'))
        self.assertIn('references/systems-review.md',route['procedure']['content'])
        guide=(ROOT/'skills/knowledge-search/references/systems-review.md').read_text()
        self.assertIn('§6.2 identify DD',guide)
        prefix='R-ESA-'
        calls=[]
        def add(tool,key,**kwargs):
            calls.append(dict(method='tools/call',params=dict(name=tool,arguments=dict(
                id=prefix+key,rev=1,snapshot=PIN,**kwargs)),id=len(calls)+2))
        tests=[]
        for phase,section in [('SR','SVVP/ST'),('AD','SVVP/IT')]:
            key=phase+'-TEST-PLAN-HANDOFF-HIST'
            add('get',key)
            scope='Historical ESA '+phase+' phase, test plan handoff'
            facts=dict(preparation_phase=phase,plan_section=section,scope='fixture boundary',approach='inspection',
                       needed_resources='fixture records team',srd_verification_requirement_ref='SRD-10')
            add('evaluate',key,scope=scope,facts=facts)
            facts=dict(facts)
            del facts['needed_resources']
            add('evaluate',key,scope=scope,facts=facts)
            tests.append(phase)
        for key in ['AD-PRACTICE-ORIGIN-HIST','AD-NEXT-PHASE-SET-HIST']:
            add('get',key)
        reqs=[dict(method='initialize',id=1,params=dict(protocolVersion='2025-06-18')),
              dict(method='notifications/initialized')]+calls
        lines=run('kb/resources.py','--db',DB,'mcp',text=''.join(json.dumps(dict(jsonrpc='2.0',**q))+'\n' for q in reqs))
        results=[json.loads(line)['result']['structuredContent']['result'] for line in lines.splitlines()[1:]]
        for i,phase in enumerate(tests):
            resource,good,missing=results[i*3:i*3+3]
            self.assertIn('archives.esac.esa.int',resource['details']['source_representation_url'])
            self.assertEqual(good['outcome'],'PASS')
            self.assertEqual(missing['outcome'],'UNKNOWN')
            self.assertIn('needed_resources',missing['missing_facts'])
            self.assertEqual(resource['citation']['issuer'],'ESA')
        origin,next_phase=results[-2:]
        self.assertIn('PSS-05-0',origin['details']['interpretation'])
        self.assertIn('§2.6',next_phase['citation']['locator'])
        self.assertIn('SPMP/DD',[c.get('value') for c in next_phase['checks']])
