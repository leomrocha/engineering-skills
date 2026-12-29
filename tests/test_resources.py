"""Public entry-point tests use synthetic observations and an isolated publisher seed."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KB=Path(__file__).resolve().parents[1]/'kb'


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Resources(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.base=self.folder/'base.sqlite3'
        seed=json.loads((KB/'seed.json').read_text())
        seed['evidence'].append(dict(id='SYNTHETIC-FIELDS',title='Disposable fixture specification',
             issuer='Synthetic test publisher',revision='test edition A',url='urn:fixture:properties',
             locator='Fixture data only',type='software fixture',claim='The test defines synthetic fields.',
             scope='fixture',limits='No engineering design authority.',status='active',acquisition='Generated fixture'))
        seedfile=self.folder/'seed.json';seedfile.write_text(json.dumps(seed))
        self.cli('knowledge',self.base,'build','--seed',seedfile)
        self.common=self.folder/'v1.sqlite3'
        self.rows=[
            dict(id='FixtureProtocol',rev=1,kind='protocol',title='Fixture verification',scope='fixture',goal='review',
                 source='FHWA-METHOD',steps=[dict(id='S1',action='Inspect method',input='method',criterion='named',fields=['method'])],
                 checklist=[dict(id='I1',step='S1',action='Identify method',input='requirement',criterion='named',condition='during review')],
                 checks=[dict(field='method',type='text',op='present')],branches={'UNKNOWN':'request method'}),
            dict(id='FixtureDefinition',rev=1,kind='definition',title='Fixture term',goal='explain',scope='fixture',source='FHWA-TRACE')]
        self.build(self.base,self.common,self.rows,'v1')

    def cli(self,tool,db,*args,data=None,ok=True,raw=False):
        r=subprocess.run([sys.executable,'-B',KB/(tool+'.py'),'--db',db,*args],input=json.dumps(data) if data!=None else '',
                         capture_output=True,text=True,cwd=self.folder)
        self.assertEqual(r.returncode==0,ok,r.stdout+r.stderr)
        if not ok:return r.stderr
        if raw:return r.stdout
        return json.loads(r.stdout)

    def build(self,base,dest,rows,name,parent=None,override=None,ok=True,source_seed=None):
        # Each fixture edition is a small file of its own, and the import writes into it.
        if ok and dest!=base:dest.write_bytes(base.read_bytes())
        data=b''.join((json.dumps(r)+'\n').encode() for r in rows)
        src=self.folder/'rows';src.write_bytes(data)
        receipt=dict(snapshot=name,parent=parent,author='fixture-author',reviewer='fixture-reviewer',scope='COMMON',
                     reviewed_at='2026-12-03T00:00:00+00:00',content_checked=True,rights_checked=True,dependencies_checked=True,
                     rights_basis='Only synthetic test data and original descriptions.',input_sha256=sha(data),base_sha256=sha(base.read_bytes()))
        review=self.folder/'review';review.write_text(json.dumps(dict(receipt,**(override or {}))))
        args = ['--source-seed', source_seed] if source_seed is not None else []
        return self.cli('resources',dest if ok else base,'build',dest if ok else base,src,review,*args,ok=ok)

    def q(self,op,**args):
        return self.cli('resources',self.common,op,data=args)

    def test_the_reply_names_the_step_that_found_each_method(self):
        row=lambda i,**fields:dict(dict(id=i,rev=1,kind='protocol',title='Fixture '+i,scope='fixture',goal='plain goal',source='FHWA-TRACE'),**fields)
        rows=[row('R-SW-MAINTENANCE-IMPACT',title='Analyze the maintenance problem',goal='assess a software modification',scope='software change')]
        rows+=[row(f'Many{n:03}',title='Gauge '+str(n),goal='same goal') for n in range(101)]
        db=self.folder/'methods.sqlite3';self.build(self.common,db,rows,'v2','v1')
        sys.path.insert(0,str(KB))
        from resources import query
        from resource_store import dbopen
        from mcp_catalog import catalog_dispatch
        con=dbopen(db);self.addCleanup(con.close)
        dispatch=catalog_dispatch({'fixture':dict(kb='fixture',tools=['discover','select'])},query)
        ask=lambda name,**args:dispatch({'fixture':con},name,dict(args,kb='fixture'))

        # No record holds all three words: the second step gives the records with some of them.
        reply=ask('discover',term='software maintenance impact')
        self.assertEqual([(hit['id'],hit['match']) for hit in reply['result']],[('R-SW-MAINTENANCE-IMPACT','any subject word')])
        self.assertEqual([(step['match'],step['total']) for step in reply['search']['steps']],[('all words',0),('any subject word',1)])
        # The same words without the one that no record holds need one step.
        reply=ask('discover',term='software maintenance')
        self.assertEqual([(hit['id'],hit['match']) for hit in reply['result']],[('R-SW-MAINTENANCE-IMPACT','all words')])
        # A NUL character separates two words.
        self.assertEqual(ask('discover',term='software\0maintenance')['result'][0]['id'],'R-SW-MAINTENANCE-IMPACT')

        goal='assess a software change'
        reply=ask('select',kind='protocol',goal=goal,scope='software',facts={'method':'inspection'})
        candidate=next(hit for hit in reply['result'] if hit['id']=='R-SW-MAINTENANCE-IMPACT')
        self.assertEqual(candidate,dict(id='R-SW-MAINTENANCE-IMPACT',rev=1,title='Analyze the maintenance problem',rank=1,
            goal='assess a software modification',scope='software change',match='words of goal and scope',outcome='UNDETERMINED'))
        self.assertEqual([step['match'] for step in reply['search']['steps']],['exact','words of goal and scope'])
        exact=ask('select',kind='protocol',goal='assess a software modification',scope='software change')
        self.assertEqual([(hit['id'],hit['match']) for hit in exact['result']],[('R-SW-MAINTENANCE-IMPACT','exact')])
        self.assertIn('comparisons',exact['result'][0])

        # No record has this goal text. The rows hold words of it, and the steps name the filter that gave nothing.
        reply=ask('discover',term='maintenance',goal=goal,kind='protocol')
        self.assertEqual([(hit['id'],hit['match']) for hit in reply['result']][:1],[('R-SW-MAINTENANCE-IMPACT','words of goal and scope')])
        self.assertEqual([(step['match'],step['total']>0) for step in reply['search']['steps']],
                         [('all words',False),('words of goal and scope',True)])
        self.assertEqual(ask('discover',goal=goal,kind='tool')['result'],[])
        self.assertEqual(ask('discover',goal='???')['result'],[])
        # The command line gives the list on stdout, and the total and the way to the rest as text.
        done=subprocess.run([sys.executable,'-B',KB/'resources.py','--db',db,'discover'],input='{"term":"gauge zirconium"}',
                            capture_output=True,text=True,cwd=self.folder)
        self.assertEqual(len(json.loads(done.stdout)),100)
        for part in ('Rows 1 to 100 of 101.','any subject word 101','offset 100 gives the next rows'):
            self.assertIn(part,done.stderr)
        # The server of one file gives the same facts beside its bare list.
        from resource_mcp import tool_result
        answer=tool_result(query(con,'discover',dict(term='gauge zirconium')))
        self.assertEqual((len(answer['structuredContent']['result']),answer['structuredContent']['search']['next_offset']),(100,100))
        self.assertEqual(json.loads(answer['content'][1]['text'])['search']['total'],101)

        for name,args in (('discover',dict(term='zirconium ladle')),('select',dict(kind='protocol',goal='zirconium',scope='ladle'))):
            reply=ask(name,**args)
            self.assertEqual((reply['result'],reply['search']['total'],len(reply['search']['steps'])),([],0,2))

        first=ask('discover',term='gauge zirconium')
        self.assertEqual((len(first['result']),first['search']['total'],first['search']['next_offset']),(100,101,100))
        call=first['search']['next_call']
        second=ask(call['tool'],**{k:v for k,v in call['arguments'].items() if k!='kb'})
        self.assertEqual((len(second['result']),second['search']['next_offset']),(1,None))
        self.assertEqual(len({hit['id'] for hit in first['result']+second['result']}),101)
        self.assertEqual(len(ask('discover',term='gauge zirconium',limit=0)['result']),101)
        self.assertEqual(len(ask('discover',term='gauge')['result']),101)
        whole=ask('select',kind='protocol',goal='same goal',scope='fixture')
        self.assertEqual((len(whole['result']),whole['search']['next_offset']),(101,None))
        self.assertTrue(all('comparisons' in hit for hit in whole['result']))
        part=ask('select',kind='protocol',goal='same goal',scope='fixture',limit=2,offset=100)
        self.assertEqual((len(part['result']),part['search']['total']),(1,101))
        for args in (dict(limit=-1),dict(offset=-1)):
            with self.subTest(args=args),self.assertRaisesRegex(ValueError,'limit|offset'):
                query(con,'discover',dict(term='gauge',**args))

    def test_append_reviewed_source_in_one_transaction(self):
        old_digest=sha(self.common.read_bytes())
        new=self.folder/'successor.sqlite3'
        seed=self.folder/'source-seed.json'
        seed.write_text(json.dumps(dict(evidence=[dict(id='SYN-REVIEWED',issuer='Synthetic publisher',
            title='Synthetic manual',revision='Test A',type='software fixture',url='urn:fixture:manual',
            locator='Test section',claim='A fixture source.',scope='fixture',limits='Test only.',
            status='active',acquisition='Synthetic')],rules=[])))
        pin=sha(seed.read_bytes())
        items=[dict(id='NewReference',rev=1,kind='reference',title='Read the new section',
                    scope='fixture',goal='review',source='SYN-REVIEWED')]
        self.build(self.common,new,items,'v2','v1',override=dict(source_seed_sha256=pin),ok=False)
        self.assertEqual(sha(self.common.read_bytes()),old_digest)
        args=['build',self.common,self.folder/'rows',self.folder/'review','--source-seed',seed]
        seed.write_text(seed.read_text()+' ')
        self.assertIn('digest differs',self.cli('resources',self.common,*args,ok=False))
        seed.write_text(seed.read_text()[:-1])
        refused=self.cli('resources',self.common,'build',new,*args[2:],ok=False)
        self.assertIn('writes no second database file',refused)
        self.assertIn(str(self.common),refused)
        self.assertFalse(new.exists())
        self.assertEqual(sha(self.common.read_bytes()),old_digest)
        self.assertEqual(self.cli('resources',self.common,*args)['database'],str(self.common))
        self.assertEqual(self.cli('resources',self.common,'get',data=dict(id='NewReference'))['source'],'SYN-REVIEWED')
        self.assertEqual(self.cli('resources',self.common,'get',data=dict(id='FixtureProtocol'))['rev'],1)

    def test_verify_provenance_checks_exact_edition_pins_without_writing(self):
        uri = 'urn:fixture:captured-pdf'
        source_bytes = b'synthetic source bytes'
        digest = sha(source_bytes)
        edition = self.q('source', id='FixtureProtocol')['citation']['edition_id']
        with sqlite3.connect(self.base.as_uri()+'?mode=ro', uri=True) as db:
            wrong_edition = db.execute("SELECT edition_id FROM citation_path WHERE statement_id='SYNTHETIC-FIELDS'").fetchone()[0]
        self.assertNotEqual(edition, wrong_edition)
        missing_db, complete_db = (self.folder / name for name in ('missing.sqlite3', 'complete.sqlite3'))
        seed = self.folder / 'representations.json'
        row = dict(url=uri, sha256=digest, bytes=len(source_bytes), content_type='application/pdf', retrieved='2026-12-03')

        def build_with_row(base, output, rows, snapshot, parent, edition_id):
            seed.write_text(json.dumps(dict(evidence=[], rules=[], links=[],
                                            source_representations=[dict(row, edition_id=edition_id)])))
            self.build(base, output, rows, snapshot, parent,
                       override=dict(source_seed_sha256=sha(seed.read_bytes())), source_seed=seed)

        direct = dict(self.rows[0], rev=2, details=dict(source_representation_url=uri, source_representation_sha256=digest))
        inherited = dict(self.rows[1], rev=2, details=dict(official_representation_url=uri))
        inherited['links'] = [dict(relation='uses', target='Capture', rev=1)]
        capture = dict(self.rows[1], id='Capture', details=dict(official_representation_url=uri, official_pdf_sha256=digest))
        no_url = dict(self.rows[1], id='NoURL', details=dict(source_representation_sha256=digest))
        build_with_row(self.common, missing_db, [direct, inherited, capture, no_url], 'missing', 'v1', wrong_edition)
        build_with_row(missing_db, complete_db, [dict(self.rows[1], id='Unpinned')], 'complete', 'missing', edition)
        before = [sha(db.read_bytes()) for db in (missing_db, complete_db)]
        missing = self.cli('resources', missing_db, 'verify-provenance')
        self.assertEqual(missing['checked_pins'], 4)
        self.assertEqual([(r['id'], r['edition_id'], r['sha256'], r['reason']) for r in missing['missing']],
                         [(key, edition, digest, 'missing_edition_representation')
                          for key in ('Capture', 'FixtureDefinition', 'FixtureProtocol')] +
                         [('NoURL', edition, digest, 'missing_representation_url')])
        complete = self.cli('resources', complete_db, 'verify-provenance')
        self.assertEqual(complete['checked_pins'], 4)
        self.assertEqual([r['id'] for r in complete['missing']], ['NoURL'])
        historical = self.cli('resources', complete_db, 'verify-provenance', '--snapshot', 'v1')
        self.assertEqual(historical, dict(snapshot='v1', checked_pins=0, missing=[]))
        source = self.cli('resources', complete_db, 'source', data={'id':'FixtureDefinition'})
        self.assertEqual(source['citation']['representations'], [row])
        self.assertEqual([sha(db.read_bytes()) for db in (missing_db, complete_db)], before)

    def test_protocol_and_markdown(self):
        cases=[({'method':'inspection'},'fixture','PASS'),({},'fixture','UNKNOWN'),
               ({'method':['inspection','test']},'fixture','CONFLICT'),({},'outside','NOT_APPLICABLE')]
        for facts,scope,expected in cases:
            a=self.q('evaluate',id='FixtureProtocol',scope=scope,facts=facts)
            self.assertEqual(a['outcome'],expected)
            self.assertEqual(a['next_step'],None if expected in ('PASS','NOT_APPLICABLE') else 'S1')
            self.assertIn('Table 5',a['source']['locator'])
            self.assertTrue(a['source']['statement_text'])
        hits=self.q('discover',term='verification',kind='checklist')
        self.assertEqual([(r['id'],r['kind']) for r in hits],[('FixtureProtocol','protocol')])
        output=self.folder/'md';self.cli('resources',self.common,'markdown',output)
        doc=(output/'FixtureProtocol-v1.md').read_text()
        item=self.q('get',id='FixtureProtocol')['checklist'][0]
        for field in ('id','action','input','criterion','condition','step'):
            self.assertIn(item[field],doc)
        self.assertNotIn('table_info',self.q('source',id='FixtureProtocol'))

    def test_private_isolation_and_selective_replay(self):
        local=self.folder/'local.db'
        self.cli('resources',self.common,'private-init',local)
        for i,k in enumerate(('FixtureProtocol','FixtureDefinition')):
            for scope in ('PRIVATE','PROJECT'):
                self.cli('resources',self.common,'private-add',local,data=dict(id=scope+str(i),rev=1,access_scope=scope,kind='decision',
                    content='secret-marker',references=[dict(id=k,rev=1,snapshot='v1')]))
        v2=self.folder/'next.db'
        self.build(self.common,v2,[dict(self.rows[0],rev=2,goal='revised fixture')],'v2','v1')
        rows=self.cli('resources',v2,'private-impact',local,data={'snapshot':'v2','access_scope':'PROJECT'})
        self.assertEqual([(r['id'],r['disposition']) for r in rows],[('PROJECT0','reopen'),('PROJECT1','carry')])
        self.assertEqual(self.cli('resources',v2,'get',data={'id':'FixtureProtocol','snapshot':'v1'})['rev'],1)
        self.assertEqual(self.cli('resources',v2,'get',data={'id':'FixtureProtocol','snapshot':'v2'})['rev'],2)
        self.assertEqual(self.q('get',id='FixtureProtocol')['citation'],self.cli('resources',v2,'get',data={'id':'FixtureProtocol'})['citation'])
        self.assertIn('expected a common',self.cli('catalog',local,'jsonl',ok=False))
        self.assertIn('expected a common',self.cli('resources',local,'discover',data={},ok=False))
        self.assertNotIn('secret-marker',self.cli('catalog',v2,'jsonl',raw=True))
        self.assertNotIn('secret-marker',self.cli('catalog',v2,'triples',raw=True))

    def test_review_restore_and_integrity(self):
        dest=self.folder/'bad.db'
        for change in ({'rights_checked':False},{'scope':'PRIVATE'},{'input_sha256':'wrong'}):
            before=sha(self.base.read_bytes())
            self.build(self.base,dest,self.rows,'bad',override=change,ok=False)
            self.assertEqual((dest.exists(),sha(self.base.read_bytes())),(False,before))
        self.build(self.base,dest,[dict(self.rows[0],source='DBP-SE',kind='definition')],'bad',ok=False)
        self.build(self.base,dest,[dict(self.rows[0],links=[dict(relation='uses',target='private-secret',rev=1)])],'bad',ok=False)
        exchange=self.cli('catalog',self.common,'jsonl',raw=True)
        stream=self.folder/'exchange.jsonl';stream.write_text(exchange)
        self.cli('catalog',dest,'restore',stream,raw=True)
        self.assertEqual(self.cli('catalog',dest,'jsonl',raw=True),exchange)
        triples=self.cli('catalog',dest,'triples',raw=True)
        self.assertIn('snapshot_member',triples)
        self.assertEqual(triples,self.cli('catalog',self.common,'triples',raw=True))
        with sqlite3.connect(dest) as db:db.execute("UPDATE resource_revision SET title='private inserted after review'")
        self.assertIn('differ from reviewed',self.cli('catalog',dest,'jsonl',ok=False))

    def test_material_component_tolerance_and_calculation(self):
        base=dict(rev=1,scope='fixture',source='SYNTHETIC-FIELDS',goal='fixture goal')
        def row(key,kind,checks,**other):return dict(base,id=key,title='Synthetic '+key,kind=kind,checks=checks,**other)
        number=lambda key,op,val,u:dict(field=key,type='number',op=op,value=val,unit=u)
        rows=[row('FixtureLoad','component',[number('load','le',10,'N')],details={'interface':'synthetic A','part_number':'synthetic part'}),
              row('FixtureGrade','material',[dict(field='grade',type='text',op='eq',value='fixture B')],details={'grade':'fixture B'}),
              row('Fine','tolerance',[number('size','le',2,'mm')]),row('Coarse','tolerance',[number('size','le',3,'mm')]),
              row('Product','equation',[dict(field='valid_conditions',type='boolean',op='eq',value=True)],
                  calculation=dict(op='product',factor=0.001,unit='µm',output='change',inputs=[
                      {'field':'length','unit':'mm'},{'field':'alpha','unit':'10^-6/°C'},{'field':'temp','unit':'°C'}]))]
        rows[3]['goal']='different fixture goal'
        for r in rows:r['details']=dict(r.get('details',{}),basis='Synthetic software fixture only.')
        db=self.folder/'types.db';self.build(self.common,db,rows,'v2','v1')
        def select(kind,facts,goal='fixture goal'):
            return self.cli('resources',db,'select',data=dict(kind=kind,goal=goal,scope='fixture',facts=facts))[0]
        for val,expected in [(7,'PASS'),(20,'FAIL')]:
            self.assertEqual(select('component',{'load':{'value':val,'unit':'N'}})['outcome'],expected)
        self.assertEqual(select('component',{'load':7})['outcome'],'UNKNOWN')
        for value,expected in ((7,'PASS'),(20,'FAIL')):
            facts={'load':{'value':value,'unit':'N'},'surge_rating':4}
            chosen=select('component',facts)
            single=self.cli('resources',db,'evaluate',data=dict(id='FixtureLoad',scope='fixture',facts=facts))
            for found in (chosen,single):       # both operations keep the result and name the fact that no check reads
                self.assertEqual((found['outcome'],found['information'],found['unmodeled_constraints']),(expected,'INCOMPLETE',['surge_rating']))
                self.assertIn('No check reads the supplied fact surge_rating.',found['text'])
            self.assertEqual(chosen['next_action'],single['next_action'])
        self.assertEqual(select('material',{'grade':['fixture B','fixture C']})['outcome'],'CONFLICT')
        self.assertEqual(select('tolerance',{'size':{'value':2.5,'unit':'mm'}})['outcome'],'FAIL')
        self.assertEqual(select('tolerance',{'size':{'value':2.5,'unit':'mm'}},'different fixture goal')['outcome'],'PASS')
        v=dict(length={'value':100,'unit':'mm'},alpha={'value':10,'unit':'10^-6/°C'},temp={'value':2,'unit':'°C'})
        def calc(ok):return self.cli('resources',db,'evaluate',data=dict(id='Product',scope='fixture',facts=dict(v,valid_conditions=ok)))
        self.assertEqual(calc(True)['calculation']['value'],2)
        self.assertIsNone(calc(False)['calculation']['value'])
        with sqlite3.connect(db) as con:
            self.assertEqual(con.execute("SELECT part_number FROM component_specification WHERE resource_id='FixtureLoad'").fetchone()[0],'synthetic part')

    def test_mcp_exchange(self):
        msgs=[dict(id=1,method='initialize',params=dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='test',version='1'))),
              dict(method='notifications/initialized'),dict(id=2,method='tools/list')]
        args=dict(id='FixtureProtocol',scope='fixture',facts={'method':'inspection'})
        for i,name,a in ((3,'evaluate',args),(4,'discover',{'private_file':'not allowed'}),(5,'source',{'id':'FixtureProtocol'})):
            msgs.append(dict(id=i,method='tools/call',params=dict(name=name,arguments=a)))
        out=subprocess.check_output([sys.executable,'-B',KB/'resources.py','--db',self.common,'mcp'],
             input=''.join(json.dumps(dict(jsonrpc='2.0',**m))+'\n' for m in msgs),text=True)
        replies=[json.loads(line)['result'] for line in out.splitlines()]
        self.assertEqual(replies[0]['protocolVersion'],'2025-06-18')
        self.assertEqual({t['name'] for t in replies[1]['tools']},{'source','evaluate','get','discover','select'})
        self.assertEqual(replies[2]['structuredContent']['result'],self.q('evaluate',**args))
        self.assertTrue(replies[3]['isError'])
        self.assertTrue(replies[4]['structuredContent']['result']['original_url'].startswith('https://'))

    def test_the_server_on_an_earlier_file_names_the_unread_store_in_each_reply(self):
        self.common.with_name('v1.sqlite3.writer.json').write_text(json.dumps(dict(
            format='engineering-skills-writer',version=1,collection='fixture',writer='postgresql',generation=1,state='done')))
        msgs=[dict(id=1,method='initialize',params=dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='test',version='1'))),
              dict(method='notifications/initialized')]
        for i,name,a in ((2,'source',dict(id='FixtureProtocol')),(3,'discover',dict(term='fixture'))):
            msgs.append(dict(id=i,method='tools/call',params=dict(name=name,arguments=a)))
        done=subprocess.run([sys.executable,'-B',KB/'resources.py','--db',self.common,'mcp'],text=True,check=True,capture_output=True,
             input=''.join(json.dumps(dict(jsonrpc='2.0',**m))+'\n' for m in msgs))
        line=json.loads(done.stderr.splitlines()[0])
        self.assertEqual((line['collection'],line['not_read']),('fixture','postgresql'))
        record,rows=[json.loads(text)['result']['structuredContent'] for text in done.stdout.splitlines()[1:]]
        self.assertEqual((record['result']['copy'],rows['copy']),(line,line))
        self.assertTrue(rows['result'])

    def test_a_stored_seal_check_saves_the_digest_for_the_unchanged_file_only(self):
        sys.path.insert(0,str(KB))
        import mcp_catalog
        import resource_store
        path=self.common.resolve()
        with mock.patch.dict(os.environ,XDG_CACHE_HOME=str(self.folder/'cache')), \
                mock.patch.object(resource_store,'distribution_digest',wraps=resource_store.distribution_digest) as digest:
            def digests_of_a_new_process():
                digest.reset_mock()
                with mock.patch.object(mcp_catalog,'CHECKED_FILES',{}),closing(resource_store.dbopen(path)) as db:
                    self.assertIn('resources',mcp_catalog.checked_capabilities(db,path)[0])
                return digest.call_count
            self.assertEqual(digests_of_a_new_process(),1)
            seal=mcp_catalog.passed_seal_file(path)
            self.assertFalse(seal.exists())         # a server writes no file
            self.assertTrue(mcp_catalog.store_file_check(path))
            self.assertEqual(set(mcp_catalog.read_passed_check(path)),{'version','stamp'})
            self.assertEqual(digests_of_a_new_process(),0)
            good=seal.read_text()
            for text in ('no JSON',json.dumps(dict(json.loads(good),version=0))):
                seal.write_text(text)
                self.assertEqual(digests_of_a_new_process(),1)
            seal.write_text(good)
            with closing(sqlite3.connect(path)) as db:
                db.execute("UPDATE resource_revision SET title='Changed title'")
                db.commit()
            with self.assertRaisesRegex(ValueError,'differ from reviewed'):
                digests_of_a_new_process()
            seal.unlink()
            mcp_catalog.store_file_check(path)
            self.assertFalse(seal.exists())
            with self.assertRaisesRegex(ValueError,'differ from reviewed'):
                digests_of_a_new_process()

    def test_dates_operators_and_input_validation(self):
        base=dict(rev=1,scope='fixture',source='SYNTHETIC-FIELDS',goal='fixture condition',kind='reasoning_check')
        rows=[dict(base,id='DateCheck',title='Synthetic calendar format',dates=dict(applicable_from='2019-01-01',applicable_until='2030-01-01'),
                   checks=[dict(field='start',type='text',op='yyyymmdd'),dict(field='end',type='text',op='eq_field',value='start')]),
              dict(base,id='DiffCheck',title='Synthetic comparison',checks=[
                   dict(field='first',type='number',op='abs_diff_le',value='second',limit_field='owner_limit',unit='mm')]),
              dict(base,id='Interval',title='Synthetic time interval',calculation=dict(op='reciprocal',output='interval',unit='min',
                   inputs=[dict(field='steps',unit='steps/h')],factor=60))]
        db=self.folder/'dates.db';self.build(self.common,db,rows,'v2','v1')
        def check(key,facts,**extra):
            return self.cli('resources',db,'evaluate',data=dict(id=key,scope='fixture',facts=facts,**extra))
        self.assertEqual(check('DateCheck',{'start':'20240229','end':'20240229'},as_of='2025-01-01')['outcome'],'PASS')
        ended=check('DateCheck',{'start':'20240229','end':'20240229'},as_of='2031-01-01')
        self.assertEqual((ended['outcome'],ended['validity'][0]['validity']),('PASS','EXPIRED'))
        self.assertEqual(check('DateCheck',{'start':'20230229','end':'20230229'})['outcome'],'FAIL')
        self.assertEqual(check('Interval',{'steps':{'value':6,'unit':'steps/h'}})['calculation']['value'],10)
        self.assertEqual(check('Interval',{'steps':{'value':0,'unit':'steps/h'}})['outcome'],'UNKNOWN')
        values={k:{'value':v,'unit':'mm'} for k,v in [('first',10),('second',12),('owner_limit',2)]}
        self.assertEqual(check('DiffCheck',values)['outcome'],'PASS')
        undated=check('DiffCheck',values,as_of='2026-01-01')
        self.assertEqual((undated['outcome'],undated['validity'][0]['validity']),('PASS','NO_DATE_IN_SOURCE'))
        values['owner_limit']['value']=1
        self.assertEqual(check('DiffCheck',values)['outcome'],'FAIL')
        for raw in ['{"id":"DateCheck","id":"Interval"}','{"id":"DateCheck","facts":{"x":NaN}}']:
            result=subprocess.run([sys.executable,'-B',KB/'resources.py','--db',db,'evaluate'],input=raw,text=True,capture_output=True)
            self.assertNotEqual(result.returncode,0)

    def test_no_date_and_no_withdrawn_source_hides_the_result(self):
        """A load of 5 N or 20 N against 10 N, with each state of the dates of the resource and of its source."""
        sources=[dict(id=key,issuer='Synthetic publisher',title='Synthetic limit',revision='Test A',type='software fixture',
                      url='urn:fixture:limit',locator='Test section',claim='A fixture limit.',scope='fixture',limits='Test only.',
                      status=status,acquisition='Synthetic',**more)
                 for key,status,more in (('SYN-OLD','withdrawn',{}),('SYN-ALONE','withdrawn',{}),('SYN-NEW','active',dict(supersedes='SYN-OLD')))]
        seed=self.folder/'limits.json';seed.write_text(json.dumps(dict(evidence=sources,rules=[])))
        limit=dict(rev=1,scope='fixture',source='SYN-NEW',goal='check the load',kind='component',title='Load limit',
                   checks=[dict(field='load',type='number',op='le',value=10,unit='N')])
        rows=[dict(limit,id='Undated'),
              dict(limit,id='Period',dates=dict(applicable_from='2015-01-01',applicable_until='2020-12-31')),
              dict(limit,id='StartOnly',dates=dict(applicable_from='2015-01-01')),
              dict(limit,id='OldSource',source='SYN-OLD'),dict(limit,id='AloneSource',source='SYN-ALONE'),
              dict(limit,id='Doubled',kind='equation',checks=[],dates=dict(applicable_until='2020-12-31'),calculation=dict(
                  op='product',factor=2,unit='N',output='double',inputs=[dict(field='load',unit='N')]))]
        db=self.folder/'limits.db'
        self.build(self.common,db,rows,'v2','v1',override=dict(source_seed_sha256=sha(seed.read_bytes())),source_seed=seed)
        def load(key,value,**extra):
            return self.cli('resources',db,'evaluate',data=dict(id=key,scope='fixture',facts={'load':dict(value=value,unit='N')},**extra))

        for day,word in (('2018-06-01','VALID'),('2020-12-31','VALID'),('2023-01-01','EXPIRED'),('2012-01-01','NOT_YET_VALID'),(None,'NO_DATE_IN_QUESTION')):
            for value,expected in ((5,'PASS'),(20,'FAIL')):
                with self.subTest(day=day,value=value):
                    found=load('Period',value,**({'as_of':day} if day else {}))
                    self.assertEqual((found['outcome'],found['as_of'],[row['validity'] for row in found['validity']]),(expected,day,[word]))
                    self.assertEqual((found['validity'][0]['start'],found['validity'][0]['last_valid_day']),('2015-01-01','2020-12-31'))
                    for part in (f'Result: {expected}.',word,'2015-01-01','2020-12-31'):
                        self.assertIn(part,found['text'])
                    self.assertEqual(found['information'],'COMPLETE' if day else 'INCOMPLETE')
                    self.assertEqual('The question names no date.' in found['text'],day is None)
                    if expected=='PASS':        # the next action of a PASS names an open date
                        self.assertEqual(word in found['next_action'],word!='VALID')
        for day in ({},{'as_of':'2026-01-01'}):
            found=load('Undated',20,**day)
            self.assertEqual((found['outcome'],found['validity'][0]['validity'],found['missing_facts']),('FAIL','NO_DATE_IN_SOURCE',[]))
            self.assertIn('the source gives no validity dates',found['text'])
        found=load('StartOnly',5,as_of='2026-01-01')
        self.assertEqual((found['outcome'],found['validity'][0]['validity'],found['date_applicability']),('PASS','VALID','inside'))
        self.assertIn('the source gives no end date',found['text'])
        found=load('Doubled',5,as_of='2026-01-01')
        self.assertEqual((found['calculation']['value'],found['validity'][0]['validity']),(10,'EXPIRED'))
        found=load('Period',5,as_of='last summer')
        self.assertEqual((found['outcome'],found['information']),('PASS','INCOMPLETE'))
        self.assertIn("'last summer' is no ISO date",found['text'])

        for key,names in (('OldSource',['SYN-OLD','SYN-NEW']),('AloneSource',['SYN-ALONE'])):
            passed,failed=load(key,5),load(key,20)
            self.assertEqual((passed['outcome'],passed['result_with_withdrawn_records'],passed['information']),('UNKNOWN','PASS','INCOMPLETE'))
            self.assertEqual((failed['outcome'],failed['result_with_withdrawn_records']),('FAIL','FAIL'))
            self.assertEqual(passed['withdrawn_records'][0]['superseded_by'],names[1:])
            for found in (passed,failed):
                for part in ('is withdrawn',*names):
                    self.assertIn(part,found['text'])
            self.assertIn('is withdrawn',passed['next_action'])

        found=self.cli('resources',db,'discover',data=dict(goal='check the load'))
        self.assertEqual({hit['id']:hit['validity']['end'] for hit in found if 'validity' in hit},
                         dict(Period='2020-12-31',StartOnly=None,Doubled='2020-12-31'))
        found=self.cli('resources',db,'discover',data=dict(goal='check the load',as_of='2026-01-01'))
        self.assertEqual({hit['id']:(hit['validity']['validity'],hit['date_applicability']) for hit in found},
                         dict(Undated=('NO_DATE_IN_SOURCE','unknown'),Period=('EXPIRED','outside'),StartOnly=('VALID','inside'),
                              OldSource=('NO_DATE_IN_SOURCE','unknown'),AloneSource=('NO_DATE_IN_SOURCE','unknown'),Doubled=('EXPIRED','outside')))
        # A date text that is no ISO date removes no row. The rows show their dates, and the search names the text.
        plain={hit['id'] for hit in found}
        for op,extra in (('discover',{}),('select',dict(kind='component',scope='fixture',facts=dict(load=dict(value=5,unit='N'))))):
            with self.subTest(op=op):
                run=subprocess.run([sys.executable,'-B',KB/'resources.py','--db',db,op],capture_output=True,text=True,cwd=self.folder,
                                   input=json.dumps(dict(extra,goal='check the load',as_of='last week')))
                self.assertEqual(run.returncode,0,run.stderr)
                rows={hit['id']:hit for hit in json.loads(run.stdout)}
                self.assertEqual(set(rows),plain if op=='discover' else plain-{'Doubled'})
                self.assertIn("date of the question (affects the validity of the sources; the stored text 'last week' is no ISO date)",run.stderr)
                period=rows['Period']['validity']
                self.assertEqual((period if op=='discover' else period[0])['last_valid_day'],'2020-12-31')
                self.assertNotIn('date_applicability',rows['Period'])
