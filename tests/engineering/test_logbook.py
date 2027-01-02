"""Project-local CLI tests; each store and every removal target is a disposable fixture."""
import base64
import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

PKG=Path(__file__).resolve().parents[2]
SCRIPT=PKG/'skills/verified-improvement/logbook.py'
sys.path.insert(0, str(PKG / 'tests'))
from old_schema import OLD_SCHEMA_DB  # noqa: E402
spec=importlib.util.spec_from_file_location('logbook',SCRIPT)
log=importlib.util.module_from_spec(spec)
spec.loader.exec_module(log)
CONFIG=dict(model='google/byt5-small',tokenizer='byt5',framing='independent-jsonl',
            context=2048,instructions=100,inputs=100,output=100)


def citation_database(path,locator,statement='ST1'):
    """Write invented rows in the three tables of the old schema that a citation reads."""
    with contextlib.closing(sqlite3.connect(path)) as db,db:
        db.executescript('CREATE TABLE document_edition(edition_id TEXT,revision TEXT,url TEXT);'
                         'CREATE TABLE document_section(section_id TEXT,edition_id TEXT,locator TEXT);'
                         'CREATE TABLE source_statement(statement_id TEXT,section_id TEXT,statement_text TEXT);')
        db.execute("INSERT INTO document_edition VALUES('E1','1','u')")
        db.execute("INSERT INTO document_section VALUES('S1','E1',?)",(locator,))
        db.execute("INSERT INTO source_statement VALUES(?,'S1','The torque limit is 60 N m.')",(statement,))
    return path


class LogbookHostTests(unittest.TestCase):
    """Cases that need no knowledge base file: each database holds invented rows."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()

    def database(self,name,locator):
        return citation_database(self.base/name,locator)

    @unittest.skipIf(os.getuid()==0,'the superuser reads each folder')
    def test_a_folder_above_the_log_needs_no_permission_to_list_its_names(self):
        above=self.base/'above'
        (above/'project').mkdir(parents=True)
        above.chmod(0o300)
        self.addCleanup(above.chmod,0o700)
        for create in (True,False):
            with log.directory(above/'project/log',create=create) as fd:
                self.assertEqual(os.listdir(fd),[])
        (self.base/'link').symlink_to(above)
        with self.assertRaises(OSError):
            with log.directory(self.base/'link/project/log'):
                self.fail('the way to the log holds a link')

    def test_source_resolution_reads_the_file_that_passed_the_digest_check(self):
        path=self.database('kb.sqlite3','checked')
        other=self.database('other.sqlite3','replaced')
        config=dict(path=str(path),sha256=log.digest(path.read_bytes()))
        digest_of=hashlib.file_digest
        def replace_after_digest(stream,name):
            value=digest_of(stream,name)
            os.replace(other,path)
            return value
        with patch.object(log.hashlib,'file_digest',replace_after_digest):
            result=log.source_resolution({'ref':'r','sources':['ST1'],'versions':['E1']},config)
        self.assertEqual((result['state'],result['citations'][0]['locator']),('resolved','checked'),result)

    def test_resolution_keeps_no_partial_citation_after_failure(self):
        for i in range(3):
            path=self.database(f'source-{i}.sqlite3',f'page-{i}')
            config=dict(path=str(path),sha256=log.digest(path.read_bytes()))
            row=dict(ref='r',sources=['ST1'],versions=['E1'])
            result=log.source_resolution(row,config)
            self.assertEqual(result['citations'][0]['locator'],f'page-{i}')
            for request,pin in [(dict(row,sources=['ST1','absent']),config),
                                (dict(row,versions=[]),config),(row,dict(config,sha256='x')),(row,None)]:
                bad=log.source_resolution(request,pin)
                self.assertEqual((bad['state'],bad['citations']),('unresolved',[]))

    def test_a_resolved_citation_returns_the_statement_and_names_an_unused_edition(self):
        path=self.database('kb.sqlite3','page 1')
        config=dict(path=str(path),sha256=log.digest(path.read_bytes()))
        row=dict(ref='r',text='The torque limit is 80 N m.',sources=['ST1'],versions=['E1','E9'])
        result=log.source_resolution(row,config)
        self.assertEqual((result['state'],result['claim_compared'],result['versions_without_source']),
                         ('resolved',False,['E9']))
        self.assertEqual(result['citations'][0]['statement_text'],'The torque limit is 60 N m.')
        self.assertIn('No comparison of the claim with statement_text ran.',result['text'])
        self.assertIn('No cited statement belongs to these editions: E9.',result['text'])
        self.assertNotIn('E9',log.source_resolution(dict(row,versions=['E1']),config)['text'])

    def closed_batch(self,resolution='resolved'):
        """A store with one compressed segment, one knowledge candidate and one finished batch."""
        reader=self.base/'reader.json'
        reader.write_text(json.dumps(CONFIG))
        root=self.base/'log'
        with patch.object(sys,'argv',['logbook',str(root),'init','--reader',str(reader),'--reserve','0']):
            log.main()
        with log.directory(root) as fd:
            store=log.load(fd)
            store.append(dict(kind='correction',author='A',text='claim',candidate='knowledge',
                              sources=['ST1'],versions=['E1']),log.tokenizer(CONFIG))
            store.new_segment()
            store.compress(1)
            store.finish_boundary()
            job=dict(segments=[1],state='success',attempts=1,improvement=None)
            handoff=log.build_handoff(store,job)
            handoff['knowledge_candidates'][0]['resolution']=dict(state=resolution)
            data=log.encode(handoff)
            store.put('handoff-1.json',data)
            job.update(handoff=log.digest(data),receipts=handoff['receipts'])
            store.state['jobs']['1']=job
            store.save()
        claim=dict(handoff=job['handoff'],owner='O',outcome='replayed',test_ref='tests ok',status='closed',
                   dispositions={'1:1':'accepted'})
        def send(**more):
            with patch.object(sys,'argv',['logbook',str(root),'result','1']), \
                    patch.object(sys,'stdin',io.StringIO(json.dumps(dict(claim,**more)))):
                return log.main()
        def plan():
            # A host without file leases has no cleanup. The plan is the subject here, so the lease is left out.
            with log.directory(root) as fd,patch.object(log.Store,'locked',lambda *a,**k:contextlib.nullcontext(1)):
                found=log.load(fd).preview()
            return [i['path'] for i in found['items']],{b['path']:b['reason'] for b in found['blocked']}
        def job():
            return json.loads((root/'state.json').read_text())['jobs']['1']
        return send,plan,job

    def test_a_closed_result_accepts_a_stored_handoff_with_the_earlier_state_name(self):
        send,_,_=self.closed_batch('verified')
        self.assertEqual(send()['status'],'closed')

    def test_a_closed_result_with_an_unresolved_pin_is_refused(self):
        send,_,_=self.closed_batch('unresolved')
        with self.assertRaisesRegex(ValueError,'knowledge pin unresolved'):
            send()

    def test_a_closed_result_without_verified_evidence_keeps_its_segment(self):
        send,plan,job=self.closed_batch()
        kept=([],{log.seg(1):'closed result without verified evidence'})
        reply=send()
        self.assertIn('The result names no evidence file.',reply['text'])
        self.assertIn('the cleanup keeps its segments',reply['text'])
        self.assertEqual(plan(),kept)
        file=self.base/'run.log'
        entry=dict(path=str(file),sha256=log.digest(b'failed, then passed'))
        reply=send(evidence=[entry])
        self.assertIn(f'Evidence not verified: {file} (absent file).',reply['text'])
        self.assertEqual(plan(),kept)
        self.assertNotIn('text',job()['improvement'])
        file.write_bytes(b'other content')
        self.assertIn('(other digest)',send(evidence=[entry])['text'])
        self.assertEqual(plan(),kept)
        file.write_bytes(b'failed, then passed')
        reply=send(evidence=[entry])
        self.assertEqual(reply['text'],'Each evidence file has the given digest.')
        self.assertEqual(plan(),([log.seg(1)],{}))
        # A repeated result adds no history.
        entries=len(job()['history'])
        send(evidence=[entry])
        self.assertEqual(len(job()['history']),entries)
        # One verified file releases the segment, and the reply still names each other file.
        reply=send(evidence=[entry,dict(path=str(self.base)),dict(sha256='x'),'log'])
        self.assertIn(f'{self.base} (no regular file)',reply['text'])
        self.assertIn('evidence without a path (no path given)',reply['text'])
        self.assertNotIn('the cleanup keeps',reply['text'])
        self.assertEqual(plan()[0],[log.seg(1)])

    def test_a_closed_result_takes_more_evidence_and_no_other_difference(self):
        send,_,_=self.closed_batch()
        first=dict(path=str(self.base/'a'),sha256='x')
        send(evidence=[first])
        send(evidence=[first,dict(path=str(self.base/'b'),sha256='y')])
        for change in (dict(evidence=[first]),dict(),dict(evidence=[first,dict(path=str(self.base/'b'),sha256='y')],outcome='other')):
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'conflicting closed result'):
                send(**change)

    def test_a_result_cannot_state_its_own_evidence_check(self):
        send,plan,job=self.closed_batch()
        send(evidence_check=dict(files=[dict(path='a',state='verified')]))
        self.assertNotIn('evidence_check',job()['improvement'])
        self.assertEqual(plan()[0],[])

    def test_relocate_rejects_a_destination_inside_the_store(self):
        reader=self.base/'reader.json'
        reader.write_text(json.dumps(CONFIG))
        store=self.base/'log'
        def cli(*args):
            return subprocess.run([sys.executable,'-B',SCRIPT,store,*map(str,args)],
                                  capture_output=True,text=True,timeout=20)
        self.assertEqual(cli('init','--reader',reader,'--reserve',0).returncode,0)
        inside=store/'inside'
        refused=cli('relocate',inside,'--approve-destination',inside)
        self.assertIn('destination inside source store',refused.stderr)
        self.assertFalse(inside.exists())
        self.assertEqual(cli('status').returncode,0)
        outside=self.base/'moved'
        moved=cli('relocate',outside,'--approve-destination',outside)
        self.assertEqual(moved.returncode,0,moved.stderr)

    def test_a_stopped_write_leaves_a_leftover_and_the_retry_appends_one_time(self):
        reader=self.base/'reader.json'
        reader.write_text(json.dumps(CONFIG))
        # os._exit at one rename of the append: no cleanup code runs, as after a kill.
        code="""import importlib.util,json,os,sys
s=importlib.util.spec_from_file_location('log',sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
n,when=int(sys.argv[3]),sys.argv[4]; real=os.replace; count=[0]
def replace(*a,**k):
    count[0]+=1
    if count[0]==n and when=='before': os._exit(9)
    real(*a,**k)
    if count[0]==n and when=='after': os._exit(9)
os.replace=replace
with m.directory(sys.argv[2]) as fd:
    store=m.load(fd); store.append(json.loads(sys.argv[5]),m.tokenizer(store.state['reader']))
"""
        def cli(root,*args,data=None,status=0):
            proc=subprocess.run([sys.executable,'-B',SCRIPT,root,*args],input=json.dumps(data),
                                capture_output=True,text=True,timeout=20)
            self.assertEqual(proc.returncode,status,proc.stderr)
            return json.loads(proc.stdout or proc.stderr)
        stops=(('small',1,'before',1),('small',2,'before',1),('small',1,'after',0),
               ('long '*700,1,'after',1),('long '*700,2,'before',2),('long '*700,3,'after',0))
        for number,(text,n,when,left) in enumerate(stops):
            with self.subTest(n=n,when=when,size=len(text)):
                root=self.base/f'log-{number}'
                cli(root,'init','--reader',str(reader),'--reserve','0')
                event=dict(kind='test',author='A',text=text,event_id='E1')
                stopped=subprocess.run([sys.executable,'-B','-c',code,SCRIPT,root,str(n),when,json.dumps(event)],timeout=20)
                self.assertEqual(stopped.returncode,9)
                first=cli(root,'append',data=event)
                self.assertEqual(cli(root,'append',data=event)['ref'],first['ref'])
                self.assertEqual(cli(root,'append',data=dict(event,event_id='E2',text='other'))['ref'],'1:2')
                self.assertEqual(len(cli(root,'status')['leftovers']),left)
        root=self.base/'log-0'
        for name,content in (('payload-'+'0'*64+'.json','{}'),('notes.txt','x'),('.pending-short','x')):
            with self.subTest(unknown=name):
                (root/name).write_text(content)
                (root/name).chmod(0o600)
                self.assertIn('unowned entries',cli(root,'status',status=2)['error'])
                (root/name).unlink()

    def test_candidate_reads_one_reference_and_changes_no_byte(self):
        reader=self.base/'reader.json'
        reader.write_text(json.dumps(CONFIG))
        root=self.base/'log'
        def cli(*args,data=None):
            proc=subprocess.run([sys.executable,'-B',SCRIPT,root,*map(str,args)],
                                input=json.dumps(data),capture_output=True,text=True,timeout=20)
            self.assertEqual(proc.returncode,0,proc.stderr)
            return json.loads(proc.stdout)
        def files():
            return {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in root.iterdir()}
        def lookup(ref):
            before=files()
            with (patch.object(sys,'argv',[str(SCRIPT),str(root),'candidate',ref]),
                  patch.object(log,'directory',wraps=log.directory) as directory,
                  patch.object(log,'dispatch') as dispatch):
                found=log.main()
                directory.assert_called_once_with(root,shared=True)
                dispatch.assert_not_called()
            self.assertEqual(cli('candidate',ref),found)
            self.assertEqual(files(),before)
            return found
        def event(**fields):
            return dict(dict(kind='failure',author='A',text='synthetic step failed'),**fields)
        cli('init','--reader',reader,'--reserve',0)
        cli('append',data=event(candidate='skill',replay_tests=['test_scope'],refs={'request':'R'}))
        cli('append',data=event())

        found=lookup('1:1')
        self.assertEqual((found['state'],found['batch'],found['results']),('recorded',None,[]))
        self.assertEqual((found['entry']['replay_tests'],found['entry']['refs']),(['test_scope'],{'request':'R'}))
        self.assertEqual(found['absent'],['conditions','sources','versions','repair',
            'first_failing_step','expected_behavior','counterexample','result'])
        self.assertIn('candidate',lookup('1:2')['absent'])
        self.assertEqual(lookup('1:3'),dict(ref='1:3',state='missing',absent=['entry']))
        self.assertEqual(lookup('9:1'),dict(ref='9:1',state='missing',absent=['segment']))

        # An interrupted append stays pending: the lookup does not recover it.
        with log.directory(root) as fd:
            store=log.load(fd)
            with patch.object(store,'finish_append',side_effect=OSError('stop')):
                with self.assertRaises(OSError):
                    store.append(event(),log.tokenizer(CONFIG))
        self.assertEqual(lookup('1:3'),dict(ref='1:3',state='pending',absent=['entry'],status='BLOCKED',
                                          pending=dict(kind='append',ref='1:3'),
                                          recovery=dict(action='close',writer_step='recover')))
        self.assertEqual(lookup('1:1')['state'],'recorded')
        self.assertIn('intent',json.loads((root/'state.json').read_text()))

        # Archived entry with a recorded result and a rejected earlier trial.
        with log.directory(root) as fd:
            store=log.load(fd)
            store.recover()
            with patch.object(store,'finish_close',side_effect=OSError('stop before new segment')):
                with self.assertRaises(OSError):
                    store.new_segment()
        self.assertEqual(lookup('2:1'),dict(ref='2:1',state='missing',absent=['segment'],status='BLOCKED',
                                          pending=dict(kind='close',ref='2:1'),
                                          recovery=dict(action='close',writer_step='recover')))
        self.assertEqual(lookup('1:1')['state'],'recorded')
        cli('close')
        cli('compress',1)
        with log.directory(root) as fd:
            store=log.load(fd)
            trial=dict(owner='O',test_ref='case:1',outcome='replay failed',status='failure',
                       dispositions={'1:1':'rejected'})
            later=dict(trial,test_ref='case:2',outcome='replayed',status='closed',dispositions={'1:1':'accepted'})
            store.state['jobs']['1']=dict(segments=[1],state='success',attempts=1,improvement=later,
                                          history=[trial,later])
            store.save()
        (root/log.seg(1)).unlink()
        found=lookup('1:1')
        self.assertEqual(found['batch'],dict(id='1',state='success'))
        self.assertEqual([(r['test_ref'],r['disposition']) for r in found['results']],
                         [('case:1','rejected'),('case:2','accepted')])
        self.assertNotIn('result',found['absent'])

        absent=self.base/'absent'
        proc=subprocess.run([sys.executable,'-B',SCRIPT,absent,'candidate','1:1'],
                            capture_output=True,text=True,timeout=20)
        self.assertEqual((proc.returncode,absent.exists()),(2,False))

    def test_candidate_fields_are_bounded_text_and_return_with_the_entry(self):
        reader=self.base/'reader.json'
        reader.write_text(json.dumps(CONFIG))
        root=self.base/'log'
        def cli(*args,data=None,code=0):
            proc=subprocess.run([sys.executable,'-B',SCRIPT,root,*map(str,args)],
                                input=json.dumps(data),capture_output=True,text=True,timeout=20)
            self.assertEqual(proc.returncode,code,proc.stderr)
            return json.loads(proc.stdout if code==0 else proc.stderr)
        cli('init','--reader',reader,'--reserve',0)
        fields=dict(first_failing_step='step 2 reads the unit',expected_behavior='the unit stays mm',
                    counterexample='x'*log.CANDIDATE_TEXT_LIMIT)
        event=dict(kind='failure',author='A',text='synthetic step failed',candidate='skill',replay_tests=['test_scope'])
        for name in fields:
            for value in ('',' ',7,['a'],'x'*(log.CANDIDATE_TEXT_LIMIT+1)):
                with self.subTest(name=name,value=value):
                    stored=cli('append',data=dict(event,**{name:value}))
                    self.assertEqual([row['field'] for row in stored['fields']],[name])
                    self.assertIn('invalid '+name,stored['fields'][0]['reason'])
                    entry=cli('original',stored['ref'])
                    self.assertNotIn(name,entry)
                    self.assertIn(f'\nfield {name}: {value if str(value).strip() and isinstance(value,str) else json.dumps(value)}',entry['text'])
        ref=cli('append',data=dict(event,**fields))['ref']
        found=cli('candidate',ref)
        self.assertEqual({name:found['entry'][name] for name in fields},fields)
        self.assertFalse(set(fields)&set(found['absent']))
        partial=cli('append',data=dict(event,expected_behavior='the unit stays mm'))['ref']
        absent=cli('candidate',partial)['absent']
        self.assertEqual([name for name in fields if name in absent],['first_failing_step','counterexample'])


class CompactionTests(unittest.TestCase):
    """Compaction, compression, pointers and counters of a log with invented entries."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.root=self.base/'log'
        self.new_log(self.root)

    def new_log(self,root):
        log.create(root,dict(log.PLAIN_READER))
        with log.directory(root) as fd:
            store=log.load(fd)
            store.state['compact_after']=0
            store.save()

    def cli(self,*args,data=None,error=False,root=None):
        done=subprocess.run([sys.executable,'-B',SCRIPT,root or self.root,*map(str,args)],
                            input=json.dumps(data),text=True,capture_output=True,timeout=20)
        self.assertEqual(done.returncode,2 if error else 0,done.stderr or done.stdout)
        return json.loads(done.stderr if error else done.stdout)

    def add(self,text,root=None,**fields):
        event=dict(dict(kind='failure',author='A',text=text,project='P',component='pump'),**fields)
        with log.directory(root or self.root) as fd:
            store=log.load(fd)
            return store.append(event,log.tokenizer(store.state['reader']))['ref']

    def close(self,root=None):
        with log.directory(root or self.root) as fd:
            log.load(fd).new_segment()

    def compact(self,root=None):
        return log.compact(root or self.root)

    def groups(self,*args,root=None):
        return self.cli('groups',*args,root=root)

    def by_ref(self,ref,**args):
        return next(g for g in self.groups(**args)['groups'] if ref in g['refs'])

    def test_compaction_runs_without_a_closed_segment_and_writes_no_gzip(self):
        for i in range(3):
            self.add(f'Leak {i}.',cause='Seal wear',case=f'c{i}',outcome='not fixed')
        reply=self.cli('compact')
        self.assertEqual((reply['state'],reply['read'],reply['pointer'],len(reply['results'])),('compacted',3,'1:3',1))
        self.assertFalse(list(self.root.glob('*.gz')))
        self.assertEqual(self.cli('status')['settings']['jobs'],{})
        group,=self.groups()['groups']
        self.assertEqual((group['count'],group['refs'],group['states'],group['candidate']),
                         (3,['1:1','1:2','1:3'],{'not fixed':3},True))
        self.assertEqual(group['first'],self.cli('original','1:1')['date'])
        self.assertEqual(group['last'],self.cli('original','1:3')['date'])
        self.assertEqual(self.cli('compact')['state'],'nothing waits')

    def test_entries_join_by_cause_case_text_and_link(self):
        self.add('Oil on the floor.',cause='Seal  WEAR')
        self.add('Pressure falls.',cause='seal wear')
        self.add('Bearing hot.',case='bearing')
        self.add('Bearing noise.',case='bearing')
        self.add('Rotor touches the casing.')
        self.add('rotor touches  the casing.')
        self.add('Shaft bent.')
        self.add('Coupling broken.',same_cause_as='1:7')
        self.add('Paint missing.',subject='pump')
        self.add('Label missing.',subject='pump')
        self.compact()
        self.assertEqual([g['refs'] for g in sorted(self.groups()['groups'],key=lambda g:log.position(g['refs'][0]))],
                         [['1:1','1:2'],['1:3','1:4'],['1:5','1:6'],['1:7','1:8'],['1:9'],['1:10']])

    def test_different_contexts_never_join(self):
        for fields in (dict(units='bar'),dict(units='psi'),dict(conditions='80 C'),dict(component='valve'),dict(scope='LOCAL'),dict(project='Q')):
            self.add('Pressure 5.',cause='Seal wear',case='same',**fields)
        self.compact()
        self.assertEqual([g['count'] for g in self.groups()['groups']],[1]*6)

    def test_state_history_and_the_return_of_a_fixed_defect(self):
        for outcome in ('not fixed','running','fixed','unclear wording'):
            self.add('Step '+outcome,case='c',outcome=outcome,kind='correction')
        self.compact()
        defect,=self.groups()['groups'][0]['defects']
        self.assertEqual((defect['state'],[h['state'] for h in defect['history']]),('fixed',['not fixed','running','fixed']))
        group=self.groups()['groups'][0]
        self.assertEqual((group['count'],group['candidate']),(1,False))
        self.add('It leaks again.',case='c',outcome='not fixed')
        self.compact()
        group=self.groups()['groups'][0]
        self.assertEqual((group['count'],group['states'],group['candidate']),(2,{'not fixed':1},True))
        self.assertEqual([h['ref'] for h in group['defects'][0]['history']],['1:1','1:2','1:3','1:5'])
        self.assertEqual((self.groups('--state','fixed')['total'],self.groups('--state','not fixed')['total']),(0,1))
        self.assertIn('the states are',self.cli('groups','--state','open',error=True)['error'])

    def test_a_test_and_a_decision_are_no_occurrence(self):
        self.add('Leak.',case='c',outcome='not fixed')
        self.add('Replay.',case='c',kind='test',outcome='not fixed')
        self.add('Order a seal.',case='c',kind='decision')
        self.compact()
        self.assertEqual((self.groups()['groups'][0]['count'],self.groups()['groups'][0]['kinds']),
                         (1,{'failure':1,'test':1,'decision':1}))

    def test_a_repeated_event_counts_once_and_other_content_is_a_conflict(self):
        self.add('Leak.',event_id='e1',cause='seal')
        self.add('Noise.',event_id='e2',cause='bearing')
        self.add('Leak.',event_id='e1',cause='seal')
        self.compact()
        self.add('Heat.',event_id='e2',cause='bearing')
        self.add('Leak.',event_id='e1',cause='seal')
        self.compact()
        leak,noise=self.by_ref('1:1'),self.by_ref('1:2')
        self.assertEqual((leak['count'],leak['duplicates'],leak['conflicts']),(1,['1:3','1:5'],[]))
        self.assertEqual((noise['count'],noise['conflicts']),(2,[dict(event_id='e2',refs=['1:2','1:4'])]))

    def test_candidate_finds_event_ids_in_archived_and_active_entries(self):
        first = self.add('Leak.', event_id='sensor-7')
        self.add('Noise.')
        self.close()
        self.cli('compress', 1)
        latest = self.add('Another leak.', event_id='sensor-7')
        paths = {path.name: path.read_bytes() for path in self.root.iterdir()}
        reply = self.cli('candidate', '--event-id', 'sensor-7')
        self.assertEqual((reply['state'], [row['ref'] for row in reply['matches']]), ('recorded', [first, latest]))
        self.assertEqual([row['entry']['text'] for row in reply['matches']], ['Leak.', 'Another leak.'])
        self.assertEqual(self.cli('candidate', '--event-id', 'missing')['state'], 'missing')
        self.assertEqual({path.name: path.read_bytes() for path in self.root.iterdir()}, paths)

        (self.root / log.seg(1)).write_bytes(b'damaged plain segment')
        (self.root / (log.seg(1) + '.gz')).write_bytes(b'damaged archive')
        reply = self.cli('candidate', '--event-id', 'sensor-7')
        self.assertEqual((reply['state'], [row['ref'] for row in reply['matches']]), ('partial', [latest]))
        self.assertEqual([(gap['first'], gap['last']) for gap in reply['diagnostics']], [('1:1', '1:2')])

    def test_joined_levels_give_the_groups_of_one_complete_compaction(self):
        other=self.base/'other'
        self.new_log(other)
        states=('not fixed','fixed',None,'running')
        for i in range(64):
            fields=dict(cause=f'cause {i%5}',case=f'c{i%9}',event_id=f'e{i%50}')
            if states[i%4]:
                fields['outcome']=states[i%4]
            for root in (self.root,other):
                self.add(f'Text {i%50}.',root=root,**fields)
            if i%20==19:
                self.close()
            self.compact()
        self.compact(other)
        results=self.cli('status')['settings']['results']
        self.assertEqual([(r['level'],r['entries']) for r in results if not r['joined_into']],[(3,64)])
        def shape(root):
            order={ref:i for i,(ref,_) in enumerate(self.rows(root))}
            return [(g['count'],g['cause'],g['states'],[order[r] for r in g['refs']],[order[r] for r in g['duplicates']],
                     [(d['case'],d['state'],[order[h['ref']] for h in d['history']]) for d in g['defects']],g['candidate'])
                    for g in self.groups(root=root)['groups']]
        self.assertEqual(shape(self.root),shape(other))

    def rows(self,root):
        with log.directory(root) as fd:
            return log.load(fd).after(None)

    def test_a_stop_before_and_after_the_state_write(self):
        self.add('Leak.',cause='seal')
        with patch.object(log.Store,'save',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
            log.compact(self.root)
        status=self.cli('status')
        self.assertEqual((len(status['leftovers']),status['readers']['readers']['compaction']['waiting']),(1,1))
        self.assertEqual(self.cli('compact')['read'],1)
        save=log.Store.save
        def stopped(store):
            save(store)
            raise KeyboardInterrupt
        self.add('Leak again.',cause='seal')
        with patch.object(log.Store,'save',stopped),self.assertRaises(KeyboardInterrupt):
            log.compact(self.root)
        self.assertEqual(self.cli('compact')['state'],'nothing waits')
        self.assertEqual(self.groups()['groups'][0]['count'],2)

    def test_a_second_compaction_gives_running_and_an_append_continues(self):
        self.add('Leak.',cause='seal')
        after=log.Store.after
        seen=[]
        def during(store,pointer,limit=None,**options):
            rows=after(store,pointer,limit,**options)
            seen.append(self.cli('compact')['state'])
            self.add('Leak during the compaction.',cause='seal')
            return rows
        with patch.object(log.Store,'after',during):
            reply=log.compact(self.root)
        self.assertEqual((seen,reply['read'],reply['pointer']),(['running'],1,'1:1'))
        self.assertEqual(self.groups()['waiting'],1)
        self.compact()
        self.assertEqual(self.groups()['groups'][0]['count'],2)

    def test_compaction_reuses_results_on_both_sides_of_a_damaged_segment(self):
        self.add('Leak.')
        self.cli('advance','status','1:1')
        self.close()
        self.add('Noise.')
        self.close()
        self.add('Heat.')
        path=self.root/log.seg(2)
        original=path.read_bytes()
        damaged=original.replace(b'Noise',b'Motor')
        path.write_bytes(damaged)

        first=self.compact()
        self.assertEqual((first['state'],first['read'],first['pointer'],first['pending']),('partial',2,'1:1',1))
        self.assertEqual([(r['first'],r['last']) for r in first['coverage']],[('1:1','1:1'),('3:1','3:1')])
        self.assertEqual(first['diagnostics'][0]['failures'][0]['path'],log.seg(2))
        readers=self.cli('pointers')['readers']
        self.assertEqual((readers['compaction']['pointer'],readers['status']['pointer']),('1:1','1:1'))
        self.assertIn(log.seg(2),self.cli('read','status',error=True)['error'])

        retry=self.compact()
        self.assertEqual((retry['read'],retry['pending'],retry['results']),(0,1,[]))
        self.assertEqual(retry['coverage'],first['coverage'])
        self.assertEqual(path.read_bytes(),damaged)
        path.write_bytes(original)

        repaired=self.compact()
        self.assertEqual((repaired['read'],repaired['pointer'],repaired['pending']),(1,'3:1',0))
        self.assertEqual(sum(r['entries'] for r in repaired['coverage']),3)
        self.assertEqual(self.compact()['read'],0)

    def test_compaction_uses_only_a_verified_representation_of_an_archived_segment(self):
        self.add('Leak.')
        self.close()
        self.cli('compress','1')
        self.add('Heat.')
        plain=self.root/log.seg(1)
        packed=self.root/(log.seg(1)+'.gz')
        original=plain.read_bytes()
        archive=packed.read_bytes()
        other_generation=original.replace(b'Leak',b'Lead')+original.replace(b'Leak',b'Wind')
        plain.write_bytes(other_generation)
        self.assertEqual([(ref,row['text']) for ref,row in self.rows(self.root)],[('1:1','Leak.'),('2:1','Heat.')])
        self.assertEqual(plain.read_bytes(),other_generation)
        self.assertEqual(packed.read_bytes(),archive)
        packed.write_bytes(archive[:-1])
        both=self.compact()
        self.assertEqual((both['state'],both['read'],both['pending']),('partial',1,1))
        self.assertEqual([r['path'] for r in both['diagnostics'][0]['failures']],[packed.name,plain.name])
        plain.write_bytes(original)
        fallback=self.compact()
        self.assertEqual((fallback['read'],fallback['pointer'],fallback['pending']),(1,'2:1',0))
        self.assertEqual(fallback['diagnostics'][0]['state'],'fallback')
        self.assertEqual(fallback['diagnostics'][0]['path'],plain.name)
        self.assertEqual(packed.read_bytes(),archive[:-1])

    def test_compaction_leaves_only_the_event_with_a_damaged_payload_pending(self):
        self.add('Leak.')
        self.add('x'*log.allowance(log.PLAIN_READER))
        self.add('Heat.')
        payload,=self.root.glob('payload-*')
        original=payload.read_bytes()
        payload.write_bytes(b'damaged')
        partial=self.compact()
        self.assertEqual((partial['read'],partial['pending'],partial['pointer']),(2,1,'1:1'))
        self.assertEqual(partial['diagnostics'],[dict(state='pending',first='1:2',last='1:2',entries=1,
                                                     failures=[dict(path=payload.name,reason='payload digest mismatch')])])
        payload.write_bytes(original)
        self.assertEqual(self.compact()['pointer'],'1:3')
        self.assertEqual(self.compact()['read'],0)

    def conflicting_segment(self):
        self.add('Leak.')
        self.close()
        self.cli('compress',1)
        self.add('Heat.')
        plain=self.root/log.seg(1)
        original=plain.read_bytes()
        raw=original.replace(b'Leak',b'Lead')+original.replace(b'Leak',b'Wind')
        plain.write_bytes(raw)
        return plain,raw

    def test_compaction_adopts_different_plain_records_and_cleanup_keeps_references(self):
        plain,raw=self.conflicting_segment()
        packed=self.root/(plain.name+'.gz')
        index=self.root/f'index-{plain.name}.json'
        original_archive=packed.read_bytes()
        original_index=index.read_bytes()
        original_mtime=plain.stat().st_mtime_ns
        active=self.root/log.seg(2)
        active_bytes=active.read_bytes()
        self.cli('advance','status','1:1')

        result=self.cli('compact')
        target=self.root/log.seg(3)
        self.assertEqual(result['adoption'],dict(adopted=[dict(source=plain.name,target=target.name,
                                                               sha256=log.digest(raw),records=2)],blocked=[]))
        self.assertEqual((result['read'],result['pointer']),(4,'3:2'))
        self.assertFalse(plain.exists())
        self.assertEqual(target.read_bytes(),raw)
        self.assertEqual(target.stat().st_mtime_ns,original_mtime)
        self.assertEqual(active.read_bytes(),active_bytes)
        self.assertEqual(self.cli('pointers')['readers']['status']['pointer'],'1:1')
        self.assertEqual(self.add('New.'),'4:1')
        self.assertEqual(self.cli('compress-closed')['compressed'],[2,3])
        plan=self.cli('preview')
        self.assertIn(target.name,self.cli('apply',data=plan)['removed'])
        self.assertEqual(gzip.decompress((self.root/(target.name+'.gz')).read_bytes()),raw)
        self.assertEqual(packed.read_bytes(),original_archive)
        self.assertEqual(index.read_bytes(),original_index)
        for ref,text in [('1:1','Leak.'),('2:1','Heat.'),('3:1','Lead.'),('3:2','Wind.')]:
            self.assertEqual(self.cli('original',ref)['text'],text)
        self.assertNotIn('adoption',self.compact())

    def test_compaction_recovers_adoption_before_and_after_the_rename(self):
        rename=os.rename
        for when in ('before','after','next active'):
            with self.subTest(when=when):
                self.root=self.base/when.replace(' ','-')
                self.new_log(self.root)
                plain,raw=self.conflicting_segment()
                target=self.root/log.seg(3)

                def stop_at_rename(*args,**kwargs):
                    if when=='before':
                        raise InterruptedError('before adoption rename')
                    rename(*args,**kwargs)
                    if when=='after':
                        raise InterruptedError('after adoption rename')

                put=log.Store.put
                def stop_after_next(store,name,*args,**kwargs):
                    put(store,name,*args,**kwargs)
                    if when=='next active' and name==log.seg(4):
                        raise InterruptedError('after next active file')

                with patch.object(log.os,'rename',stop_at_rename),patch.object(log.Store,'put',stop_after_next):
                    stopped=self.compact()
                state=json.loads((self.root/'state.json').read_bytes())
                self.assertEqual(state['intent'],dict(kind='adopt_segment',number=3,source=plain.name,
                                                     target=target.name,sha256=log.digest(raw)))
                self.assertEqual(stopped['pointer'],'2:1')
                self.assertTrue(stopped['adoption']['blocked'])
                self.assertEqual((target if when!='before' else plain).read_bytes(),raw)
                self.assertEqual(self.cli('compact')['pointer'],'3:2')
                self.assertEqual(self.cli('compact')['read'],0)
                self.assertEqual(target.read_bytes(),raw)
                self.assertFalse(plain.exists())
                self.assertNotIn('intent',json.loads((self.root/'state.json').read_bytes()))

    def test_compaction_keeps_invalid_and_held_plain_segments_and_reads_other_records(self):
        for case in ('json','payload','hold','holder'):
            with self.subTest(case=case):
                self.root=self.base/case
                self.new_log(self.root)
                plain,raw=self.conflicting_segment()
                if case=='json':
                    raw+=b'incomplete'
                elif case=='payload':
                    raw+=log.encode(dict(payload='payload-'+'0'*64+'.json'))
                elif case=='hold':
                    self.cli('hold',1,'fixture investigation')
                plain.write_bytes(raw)
                with (plain.open('rb') if case=='holder' else contextlib.nullcontext()):
                    done=self.cli('compact')
                self.assertEqual((done['read'],done['pointer']),(2,'2:1'))
                self.assertEqual(done['adoption']['adopted'],[])
                self.assertEqual(done['adoption']['blocked'][0]['source'],plain.name)
                self.assertEqual(plain.read_bytes(),raw)
                self.assertFalse((self.root/log.seg(3)).exists())

    def test_each_reader_has_its_own_pointer(self):
        for i in range(5):
            self.add(f'Entry {i}.')
            if i==2:
                self.close()
        self.assertEqual(self.cli('advance','improvement','1:2')['waiting'],3)
        readers=self.cli('pointers')
        self.assertEqual((readers['last'],readers['entries'],{n:r['waiting'] for n,r in readers['readers'].items()}),
                         ('2:2',5,dict(compaction=5,improvement=3,status=5,sharing=5)))
        page=self.cli('read','improvement','--limit',2)
        self.assertEqual(([e['ref'] for e in page['entries']],page['waiting'],page['next']),(['1:3','2:1'],3,'2:1'))
        self.assertEqual(self.cli('pointers')['readers']['improvement']['pointer'],'1:2')
        self.assertIn('--back',self.cli('advance','improvement','1:1',error=True)['error'])
        self.assertEqual(self.cli('advance','improvement','1:1','--back')['waiting'],4)
        for reader,ref in (('improvement','2:9'),('improvement','9:1'),('improvement','x'),('compaction','1:1'),('Bad Name','1:1')):
            self.cli('advance',reader,ref,error=True)
        self.assertEqual(self.cli('advance','weekly-report','2:2')['waiting'],0)
        self.cli('configure','--compact-after',5)
        self.assertEqual(self.cli('pointers')['behind'],['compaction','status','sharing'])

    def test_compression_takes_only_segments_that_the_compaction_has_read(self):
        self.add('Leak.')
        self.close()
        first=self.cli('compress-closed')
        self.assertEqual((first['compressed'],first['skipped'][0]['segment']),([],1))
        self.assertIn('pointer compaction',first['skipped'][0]['reason'])
        self.compact()
        self.add('Noise.')
        self.close()
        before=self.groups()['groups']
        reply=self.cli('compress-closed')
        self.assertEqual((reply['compressed'],[s['segment'] for s in reply['skipped']]),([1],[2]))
        self.assertEqual(self.groups()['groups'],before)
        self.assertTrue((self.root/log.seg(1)).exists())
        self.assertEqual(self.cli('compress-closed')['skipped'][0]['reason'],'already compressed')

    def test_an_append_starts_the_compaction_at_the_setting_only(self):
        event=dict(kind='failure',author='A',text='Leak.')
        self.assertNotIn('compaction',self.cli('append',data=event))
        self.cli('configure','--compact-after',3)
        self.assertNotIn('compaction',self.cli('append',data=event))
        self.assertEqual(self.cli('append',data=event)['compaction'],'started')
        for _ in range(200):
            if self.cli('pointers')['readers']['compaction']['pointer']=='1:3':
                break
            time.sleep(.02)
        self.assertEqual(self.groups()['groups'][0]['count'],3)

    def test_a_log_of_the_earlier_format_needs_no_conversion_and_starts_nothing(self):
        path=self.root/'state.json'
        state=json.loads(path.read_text())
        del state['compact_after']
        path.write_text(json.dumps(state))
        for i in range(101):
            self.add('Leak.')
        self.assertNotIn('compaction',self.cli('append',data=dict(kind='failure',author='A',text='Leak.')))
        self.assertEqual(self.cli('pointers')['behind'],list(log.READERS))
        self.assertEqual(self.cli('compact')['read'],102)

    def test_groups_pages_state_the_total_and_the_next_call(self):
        for i in range(5):
            self.add(f'Fault {i} of part {i*7}.')
        self.compact()
        page=self.groups('--limit',2)
        self.assertEqual((page['total'],page['shown'],page['next']),(5,2,2))
        self.assertIn('2 of 5 groups',page['text'])
        self.assertEqual([self.groups('--limit',2,'--after',4)[k] for k in ('shown','next')],[1,None])
        self.assertEqual(self.groups('--limit','all')['shown'],5)

    def test_a_group_keeps_the_complete_text_of_its_entry(self):
        text='The pump stops at the wrong pressure. '*20+'The place is pump/limit.py:2.'
        self.add(text)
        self.compact()
        self.assertEqual(self.groups()['groups'][0]['cause'],text)

    def test_a_cut_text_of_an_earlier_result_stays_similar_to_a_complete_one(self):
        words=' '.join(f'word{chr(97+i//26)}{chr(97+i%26)}' for i in range(200))
        rows=[log.compact_row(f'1:{i}',dict(kind='failure',scope='PROJECT',author='a',text=f'{words} {end}',date='2026-01-01'))
              for i,end in ((1,'first'),(2,'second'))]
        rows[0]['text']=rows[0]['text'][:160]
        found,kept,_=log.cause_groups(rows)
        self.assertEqual([row['refs'] for row in log.near(found,kept)],[['1:1','1:2']])

    def test_near_proposes_similar_texts_and_joins_none(self):
        self.add('The seal of the pump leaks at six bar.')
        self.add('The seal of the pump leaks at nine bar.')
        self.add('The motor stops.')
        self.compact()
        reply=self.groups()
        self.assertEqual((reply['total'],[p['refs'] for p in reply['near']]),(3,[['1:1','1:2']]))

    def test_preview_names_joined_results_and_a_changed_result_is_refused(self):
        for i in range(4):
            self.add(f'Fault {i}.')
            self.compact()
        plan=self.cli('preview')['plan']
        names=[row['path'] for row in plan['items']+plan['blocked'] if row['path'].startswith('compaction-')]
        self.assertEqual((len(names),{n[:13] for n in names}),(4,{'compaction-L0'}))
        live=next(self.root.glob('compaction-L1-*'))
        live.write_text(live.read_text().replace('Fault','Fxult'))
        self.assertIn('changed compaction result',self.groups()['damaged'][0]['reason'])
        plan=self.cli('preview')['plan']
        self.assertEqual(len([row for row in plan['blocked'] if 'changed compaction result' in row['reason']]),4)
        self.assertEqual(self.add('Fault 9.'),'1:5')

    def test_an_absent_or_changed_result_comes_back_from_the_original_entries(self):
        for damage in ('absent','changed'):
            for joined in (False,True):
                with self.subTest(damage=damage,joined=joined):
                    root=self.base/f'{damage}-{joined}'
                    self.new_log(root)
                    for i in range(4 if joined else 2):
                        self.add(f'Text {i}.',cause='Seal wear',case=f'c{i%3}',event_id=f'e{i}',outcome='not fixed',root=root)
                        self.compact(root)
                    whole=self.groups(root=root)
                    record=self.cli('status',root=root)['settings']['results'][-1]
                    path=root/record['name']
                    path.unlink() if damage=='absent' else path.write_text(path.read_text().replace('Seal','Sexl'))
                    reply=self.groups(root=root)
                    self.assertEqual(reply['groups'],whole['groups'])
                    self.assertEqual([(d['result'],d['state']) for d in reply['damaged']],[(record['name'],'read from the original entries')])
                    self.assertFalse(damage=='absent' and path.exists())
                    fixed=self.compact(root)
                    self.assertEqual((fixed['state'],fixed['repaired'],fixed['damaged']),('repaired',[record['name']],[]))
                    self.assertEqual(self.groups(root=root),whole)
                    self.assertEqual(self.compact(root)['state'],'nothing waits')

    def test_a_result_of_other_rules_gets_a_new_name_and_the_damaged_file_stays(self):
        self.add('Leak.',cause='Seal wear')
        with patch.object(log,'pack',side_effect=lambda rows:[dict(context={},entries=rows)]):
            self.compact()
        old,=self.cli('status')['settings']['results']
        (self.root/old['name']).write_text('{}')
        new,=self.compact()['repaired']
        self.assertNotEqual(new,old['name'])
        self.assertTrue((self.root/old['name']).exists())
        self.assertEqual((self.groups()['total'],self.groups()['damaged']),(1,[]))
        self.assertIn('changed compaction result',[row['reason'] for row in self.cli('preview')['plan']['blocked']][0])

    def test_a_result_without_its_originals_stays_out_alone_and_the_compaction_goes_on(self):
        self.add('Leak.')
        self.compact()
        self.close()
        bad=self.cli('status')['settings']['results'][0]['name']
        segment=self.root/log.seg(1)
        good=segment.read_bytes()
        segment.write_bytes(good.replace(b'Leak',b'Lead'))
        (self.root/bad).unlink()
        for i in range(5):
            self.add(f'Noise {i}.')
            self.assertEqual([d['state'] for d in self.compact()['damaged']],['not readable'])
        reply=self.groups()
        self.assertEqual((reply['total'],reply['damaged'][0]['entries']),(5,1))
        self.assertIn('leave out 1 entries',reply['text'])
        self.assertIn(log.seg(1),reply['damaged'][0]['reason'])
        segment.write_bytes(good)
        self.assertEqual(self.compact()['repaired'],[bad])
        for i in range(5,9):
            self.add(f'Noise {i}.')
            self.compact()
        reply=self.groups()
        self.assertEqual((reply['total'],reply['damaged'],sum(g['count'] for g in reply['groups'])),(10,[],10))
        # Each joined result holds one continuous part of the log, so its file can come back from the entries.
        for record in self.cli('status')['settings']['results']:
            (self.root/record['name']).unlink(missing_ok=True)
        self.assertEqual(self.groups()['groups'],reply['groups'])

    def test_the_case_and_a_link_join_two_components(self):
        self.add('The reply names no owner.',case='report',component='agent reply',outcome='not fixed')
        self.add('The program checks the reply.',case='report',component='discussion',outcome='fixed',kind='correction')
        self.add('Valve stuck.',component='valve')
        self.add('Pump dry.',component='pump',same_cause_as='1:3')
        self.add('Pump dry.',component='tank')
        self.compact()
        report,valve,tank=sorted(self.groups()['groups'],key=lambda g:log.position(g['refs'][0]))
        self.assertEqual((report['count'],report['states'],report['components'],report['candidate']),(1,{'fixed':1},['agent reply','discussion'],False))
        self.assertEqual((valve['refs'],valve['context'],tank['refs']),(['1:3','1:4'],dict(project='P',scope='PROJECT'),['1:5']))
        self.assertEqual(self.cli('original','1:4')['component'],'pump')

    def test_each_return_after_a_correction_is_in_the_group(self):
        self.add('Leak.',case='leak',outcome='not fixed')
        self.compact()
        self.assertEqual(self.by_ref('1:1')['returns'],[])
        self.add('Seal new.',case='leak',kind='correction',outcome='fixed')
        self.add('Leak again.',case='leak')
        self.add('Leak, more text.',case='leak')
        self.add('Seal new again.',case='leak',kind='correction',outcome='fixed')
        self.add('Run passed.',case='leak',kind='test')
        self.add('Third leak.',case='leak',outcome='not fixed')
        self.compact()
        group=self.by_ref('1:1')
        self.assertEqual([(row['ref'],row['case']) for row in group['returns']],[('1:3','leak'),('1:7','leak')])
        self.assertEqual((group['count'],group['returns'][0]['date'][:4].isdigit()),(4,True))

    def test_a_return_without_an_outcome_reopens_the_same_case(self):
        self.add('Leak.', case='leak', kind='failure', outcome='not fixed')
        self.add('Seal replaced.', case='leak', kind='correction', outcome='fixed')
        self.add('Leak again.', case='leak', kind='failure')
        self.compact()
        group = self.by_ref('1:1')
        self.assertEqual((group['count'], group['defects'][0]['state']), (2, 'not fixed'))
        self.assertEqual([row['ref'] for row in group['returns']], ['1:3'])
        self.assertEqual([row['state'] for row in group['defects'][0]['history']],
                         ['not fixed', 'fixed', 'not fixed'])

    def test_a_correction_ends_the_defect_that_same_cause_as_names(self):
        for text in ('Pump dry.','Pump dry again.'):
            self.add(text,cause='No water')
        self.add('Other case.',cause='No water',case='c',outcome='not fixed')
        self.add('Valve opened.',kind='correction',outcome='fixed',same_cause_as='1:1')
        self.compact()
        group=self.by_ref('1:1')
        self.assertEqual(([defect['state'] for defect in group['defects']],group['count'],group['returns']),(['fixed','fixed','not fixed'],3,[]))
        self.add('Third.',kind='correction',outcome='fixed',same_cause_as='1:3')
        self.add('Pump dry.',cause='No water')
        self.compact()
        group=self.by_ref('1:1')
        self.assertEqual((group['states'],[row['ref'] for row in group['returns']]),({'fixed':3,'no state':1},['1:6']))

    def test_a_correction_of_a_decision_or_a_test_keeps_its_end_beside_a_later_return(self):
        for number,(kind,case) in enumerate((('decision','limit'),('test',None))):
            first=3*number+1
            self.add(f'{kind} on the limit.',kind=kind,**(dict(case=case) if case else {}))
            self.add(f'{kind} corrected.',kind='correction',outcome='fixed',same_cause_as=f'1:{first}')
            self.add(f'{kind} wrong again.',case=f'return-{kind}',same_cause_as=f'1:{first}')
            self.compact()
            group=self.by_ref(f'1:{first}')
            self.assertEqual([(defect['case'],defect['state'],[step['ref'] for step in defect['history']]) for defect in group['defects']],
                             [(case,'fixed',[f'1:{first+1}']),(f'return-{kind}',None,[])])
            self.assertEqual((group['count'],[row['ref'] for row in group['returns']]),(1,[f'1:{first+2}']))

    def test_the_word_not_fixed_names_a_repair_and_the_word_of_an_earlier_version_stays_readable(self):
        for number,repair in enumerate(('open','not fixed','unconfirmed')):
            self.add(f'Text {number}.',kind='interaction',signal='correction',repair=repair,refs=dict(request=f'r{number}'))
        with log.directory(self.root) as fd:
            counts=log.signal_counts([dict(row,ref=ref) for ref,row in log.load(fd).after(None)])['correction']
        self.assertEqual((counts['count'],counts['not fixed'],counts['unconfirmed'],'open' in counts),(3,2,1,False))
        reply=self.cli('append',data=dict(kind='interaction',author='A',text='Text.',signal='correction',repair='other',refs=dict(request='r')))
        self.assertEqual([row['field'] for row in reply['fields']],['repair','kind'])
        entry=self.cli('original',reply['ref'])
        self.assertEqual((entry['kind'],entry['text'],entry['signal']),
                         ('finding','Text.\nfield kind: interaction\nfield repair: other','correction'))

    def test_a_link_without_effect_has_a_reason(self):
        self.add('Pressure 5.',units='bar')
        self.add('Pressure 6.',units='psi',same_cause_as='1:1')
        self.add('Pressure 7.',units='psi',same_cause_as='9:9')
        self.compact()
        reply=self.groups()
        self.assertEqual((reply['total'],[(row['ref'],row['same_cause_as'],row['reason']) for row in reply['links_without_effect']]),
                         (3,[('1:2','1:1','different units'),('1:3','9:9','the groups hold no such entry')]))

    def test_equal_issues_join_by_their_subject_or_by_the_name_in_the_text(self):
        self.add('The agent asked again about the default.',subject='Settled points raised again',case='a')
        self.add('The owner gave the order two times.',subject='settled point raised again',case='b',kind='correction')
        self.add('The agent gave a table.',subject='Report in another form',case='c')
        self.add('No question stood there. Entry "Report in another form" records the same wording.',subject='decision without a question',case='d')
        self.add('Entry "Report in another form" does not show the same failure.',subject='Order of the parts',case='e')
        self.add('Entry "Report in another form" stands in the list.',subject='Size of the list',case='f')
        self.add('Page 1.',subject='Settled points raised again',kind='finding')
        self.compact()
        self.assertEqual([g['refs'] for g in sorted(self.groups()['groups'],key=lambda g:log.position(g['refs'][0]))],
                         [['1:1','1:2'],['1:3','1:4'],['1:5'],['1:6'],['1:7']])

    def test_values_with_other_letters_or_powers_never_join(self):
        for a,b in (('The motor takes 5 mW.','The motor takes 5 MW.'),('The plate has 10\u00b2 mm2.','The plate has 102 mm2.'),
                    ('The gauge shows 3 Mbar.','The gauge shows 3 mbar.'),('The line takes 5 MVAR.','The line takes 5 mvar.'),
                    ('The gap is 1\u00bd mm.','The gap is 11/2 mm.'),('Use Pa.','Use PA.'),('Water is H\u2082O.','Water is H2O.')):
            self.assertNotEqual(log.normal(a),log.normal(b),a)
        for a,b in (('The pump leaks. It stops.','the  pump leaks. it stops.'),('SEAL WEAR','seal wear'),('Take 5\u00a0mm.','take 5 mm.'),
                    ('5 \u00b5m','5 \u03bcm'),('A seal','a seal')):
            self.assertEqual(log.normal(a),log.normal(b),a)
        for text in ('5 mW','5 MW'):
            self.add(f'The motor takes {text}.')
        self.compact()
        self.assertEqual([g['count'] for g in self.groups()['groups']],[1,1])

    def test_the_similar_groups_have_a_limit_a_total_and_a_next_call(self):
        for part in ('pump','valve','fan'):
            for i in range(30):
                self.add(f'The {part} gives the status FAILED without a reason code. Event: {log.digest(f"{part}{i}".encode())[:32]}.',
                         case=f'{part}{i}',component=part)
        self.compact()
        reply=self.groups('--limit',2)
        self.assertEqual((reply['total'],len(reply['near']),reply['near_total'],reply['near_next']),(90,2,3,2))
        self.assertIn('--near-after 2',reply['text'])
        rest=self.groups('--limit',2,'--near-after',2)
        self.assertEqual((len(rest['near']),rest['near_next']),(1,None))
        whole=self.groups('--limit','all')
        self.assertEqual(([row['groups'] for row in whole['near']],sum(len(row['refs']) for row in whole['near'])),([30]*3,90))
        self.cli('groups','--near-after',-1,error=True)

    def test_cause_and_link_need_the_written_form(self):
        for fields in (dict(cause=''),dict(cause='two\nlines'),dict(cause='x'*2001),dict(cause=5),dict(same_cause_as='1'),dict(same_cause_as=None)):
            row,wrong=log.storable(dict(kind='failure',author='A',text='Leak.',**fields))
            name,=fields
            self.assertEqual(([item['field'] for item in wrong],name in row),([name],False),fields)
            self.assertTrue(row['text'].startswith(f'Leak.\nfield {name}: '))
        self.assertEqual(self.add('Leak.',cause='x'*2000),'1:1')
        self.assertNotIn('cause: ',self.cli('original','1:1')['text'])

    def test_an_entry_with_wrong_fields_stands_in_the_log_and_the_compaction_reads_it(self):
        event=dict(kind='failure',text='The pump stops.',severity='high',event_id='E1',scope='TEAM',units=float('nan'),
                   note='password'+' = "kept-in-the-text"')
        first=self.cli('append',data=event)
        self.assertEqual({row['field'] for row in first['fields']},{'author','severity','scope','units','note'})
        entry=self.cli('original',first['ref'])
        self.assertEqual((entry['author'],entry['scope']),('not supplied','PROJECT'))
        self.assertEqual(entry['text'].splitlines()[1:],['field note: '+event['note'],'field scope: TEAM','field severity: high','field units: NaN'])
        self.assertEqual([(row['field'],row['line']) for row in first['warnings']],[('text',2)])
        self.assertEqual(self.cli('append',data=dict(reversed(event.items()))),first)
        self.compact()
        self.assertEqual(self.groups()['total'],1)
        for wrong in (dict(kind='failure',author='A'),dict(author='A',text='T'),dict(kind='bug',author='A',text='T')):
            self.assertIn(', '.join(log.KINDS),self.cli('append',data=wrong,error=True)['error'])

    def test_a_wrong_field_does_not_split_the_repeats_of_one_error(self):
        for more in (dict(severity='low'),dict(severity='high'),dict(severity='mid',note='The valve was open.'),{}):
            self.cli('append',data=dict(kind='failure',author='A',text='The pump stops.',**more))
        self.add('The pump stops at 5 kPa.',project=None)
        self.compact()
        found=self.groups()
        self.assertEqual([(row['count'],row['cause']) for row in found['groups']],[(4,'The pump stops.'),(1,'The pump stops at 5 kPa.')])
        self.assertEqual(self.cli('original','1:2')['text'],'The pump stops.\nfield severity: high')

    def test_a_shared_scope_needs_an_author_and_a_complete_interaction(self):
        for event in (dict(kind='finding',text='T'),dict(kind='interaction',author='A',text='T')):
            row,wrong=log.storable(dict(event,scope='COMMON'))
            self.assertEqual((row['kind'],row['scope'],'scope' in [item['field'] for item in wrong]),('finding','PROJECT',True))
            self.assertIn('field scope: COMMON',row['text'])

    def test_an_author_that_utf_8_cannot_store_stays_out_and_the_entry_stands(self):
        reply=self.cli('append',data=dict(kind='failure',author='\ud800',text='The pump stops.'))
        self.assertEqual([row['field'] for row in reply['fields']],['author'])
        entry=self.cli('original',reply['ref'])
        self.assertEqual((entry['author'],entry['text']),('not supplied','The pump stops.\nfield author: "\\ud800"'))

    def test_a_relocated_log_keeps_results_and_pointers(self):
        self.add('Leak.')
        self.compact()
        self.cli('advance','sharing','1:1')
        target=self.base/'moved'
        self.cli('relocate',target,'--approve-destination',target)
        self.assertEqual(self.groups(root=target),self.groups())
        self.assertEqual(self.cli('pointers',root=target)['readers']['sharing']['pointer'],'1:1')


class CompactedOriginalTests(unittest.TestCase):
    """A segment goes when the compaction has read it and its gzip file holds the same bytes."""
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name).resolve()/'log'
        self.cli('init','--reserve','0')
        for text in ('first','second'):
            self.cli('append',data=dict(kind='finding',author='A',text=text))
            self.cli('close')
        self.cli('compress',1)
        self.segment=self.root/log.seg(1)

    def cli(self,*args,data=None,error=False,env=None):
        done=subprocess.run([sys.executable,'-B',SCRIPT,self.root,*map(str,args)],input=json.dumps(data),text=True,
                            capture_output=True,timeout=20,env=env)
        self.assertEqual(done.returncode,2 if error else 0,done.stderr or done.stdout)
        return json.loads(done.stderr if error else done.stdout)

    def reason(self,**options):
        plan=self.cli('preview',**options)['plan']
        found={row['path']:row['reason'] for row in plan['blocked']}|{row['path']:None for row in plan['items']}
        return found[self.segment.name]

    def test_the_compaction_releases_a_compressed_segment_and_the_entry_stays(self):
        self.assertEqual(self.reason(),'unresolved handoff or improvement')
        self.cli('compact')
        self.assertEqual(self.reason(),None)
        plan=self.cli('preview')
        self.assertEqual([row['path'] for row in plan['plan']['items']],[self.segment.name])
        self.assertEqual(self.cli('apply',data=plan)['removed'],[self.segment.name])
        self.assertEqual(self.cli('original','1:1')['text'],'first')
        self.assertTrue((self.root/log.seg(2)).is_file())

    def test_an_investigation_a_holder_and_a_changed_archive_keep_the_segment(self):
        self.cli('compact')
        self.cli('hold',1,'case')
        self.assertEqual(self.reason(),'open investigation')
        self.cli('release',1,'case')
        plan=self.cli('preview')
        with self.segment.open('rb'):
            self.assertEqual(self.reason(),'in use')
            self.cli('apply',data=plan,error=True)
        packed=self.root/(self.segment.name+'.gz')
        packed.write_bytes(packed.read_bytes()+b'x')
        self.assertEqual(self.reason(),'archive changed')
        packed.unlink()
        self.assertEqual(self.reason(),'absent archive')
        self.assertTrue(self.segment.is_file())

    def test_a_holder_counts_below_a_folder_with_an_accent_in_the_c_locale(self):
        self.cli('compact')
        place=self.root.parent/'pi\u00e8ce\\x'
        place.mkdir()
        self.root=self.root.rename(place/'log')
        env=dict(os.environ,LC_ALL='C',LANG='C')
        self.assertEqual(self.reason(env=env),None)
        with (self.root/self.segment.name).open('rb'):
            self.assertEqual(self.reason(env=env),'in use')

    @unittest.skipIf(sys.platform.startswith('linux'),'Linux uses a file lease and no lsof')
    def test_without_lsof_the_segment_stays_with_the_reason(self):
        self.cli('compact')
        self.assertEqual(self.reason(env=dict(os.environ,PATH='/absent')),log.NO_HOLDERS)

    def test_the_caller_keeps_a_file(self):
        self.cli('compact')
        with log.directory(self.root) as fd:
            store=log.load(fd)
            plan=store.preview([self.segment.name])
            self.assertEqual((plan['items'],plan['keep']),([],[self.segment.name]))
            self.assertEqual(store.apply(plan)['removed'],[])


class LogbookTests(unittest.TestCase):
    """Cases on a logbook with a pinned knowledge snapshot: KB_TEST_DB, or a new database with invented rows."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.root=self.base/'log'
        self.reader=self.base/'reader.json'
        self.reader.write_text(json.dumps(CONFIG))
        kb=OLD_SCHEMA_DB or citation_database(self.base/'kb.sqlite3','page-1')
        self.cli('init','--reader',self.reader,'--kb',kb,'--kb-sha256',log.digest(kb.read_bytes()))
        with contextlib.closing(sqlite3.connect(kb.as_uri()+'?mode=ro',uri=True)) as db:
            self.source,self.edition,self.locator=db.execute(
                'SELECT statement_id,edition_id,locator FROM source_statement JOIN document_section USING(section_id) '
                'ORDER BY statement_id').fetchone()

    def cli(self,*args,data=None,error=False,root=None):
        proc=subprocess.run([sys.executable,'-B',SCRIPT,root or self.root,*map(str,args)],
                            input=json.dumps(data),text=True,capture_output=True,timeout=20)
        self.assertEqual(proc.returncode,2 if error else 0,proc.stderr)
        return json.loads(proc.stderr if error else proc.stdout)

    def event(self,**args):
        return dict(dict(kind='test',author='A',text='fixture operation',project='P',case='A',component='C'),**args)

    def add(self,**args):
        return self.cli('append',data=self.event(**args))

    @contextlib.contextmanager
    def store(self):
        with log.directory(self.root) as fd:
            yield log.load(fd)

    def batch(self,events=None,dispatch=True):
        events=events or [[self.event()]]*10
        with self.store() as s:
            reader=log.tokenizer(s.state['reader'])
            for group in events:
                for event in group:
                    ref=s.append(event,reader)['ref']
                n=int(ref.split(':')[0])
                s.new_segment()
                if group is not events[-1] or n%10:
                    s.compress(n)
        if dispatch:
            self.cli('compress',n)
            for _ in range(300):
                status=self.cli('status')['settings']['jobs'][str(n//10)]
                if status['state'] in ('success','failure'):
                    self.assertEqual(status['state'],'success',status)
                    return status
                time.sleep(.02)
            self.fail('worker did not finish')
        with self.store() as s:
            s.compress(n)
            s.finish_boundary()

    def close_result(self,job,**args):
        proof=self.base/'replay.log'
        proof.write_text('replayed')
        report=dict(dict(evidence=[dict(path=str(proof),sha256=log.digest(proof.read_bytes()))],handoff=job['handoff'],owner='owner',outcome='replayed',test_ref='case:17',
                         status='closed',dispositions={}),**args)
        return self.cli('result',1,data=report)

    def test_prefix_and_bounded_append_io_short_writes_and_restart(self):
        with self.store() as s:
            token=log.tokenizer(CONFIG)
            path=self.root/log.seg(1)
            s.append(self.event(),token)
            prefix=path.read_bytes()
            read=s.read
            consumed=[]
            def tracked(name):
                consumed.append(name)
                return read(name)
            write=os.write
            with patch.object(s,'read',side_effect=tracked),patch.object(os,'write',side_effect=lambda fd,v:write(fd,v[:13])):
                for i in range(4):
                    s.append(self.event(text=str(i)),token)
            self.assertTrue(path.read_bytes().startswith(prefix))
            self.assertNotIn(path.name,consumed)
            self.assertEqual(s.state['cursors'][path.name]['count'],5)
        self.assertEqual(self.add(event_id='E')['ref'],self.add(event_id='E')['ref'])
        with self.store() as s:
            self.assertEqual(s.state['cursors'][log.seg(1)]['count'],6)

    def test_crash_partial_tail_preserved_and_earlier_corruption_distinct(self):
        self.add()
        with self.store() as s:
            write=os.write
            def partial(fd,b):
                write(fd,b[:9])
                raise OSError('power loss')
            with patch.object(os,'write',side_effect=partial):
                with self.assertRaises(OSError):
                    s.append(self.event(text='crash'),log.tokenizer(CONFIG))
        path=self.root/log.seg(1)
        snapshot=path.read_bytes()
        path.write_bytes(b'!'+snapshot[1:])
        self.assertIn('earlier segment corruption',self.cli('close',error=True)['error'])
        path.write_bytes(snapshot)
        self.assertEqual(self.add()['ref'],'2:1')
        details=self.cli('status')['settings']['interrupted'][path.name]
        self.assertEqual((details['offset'],details['tail_bytes']),(len(snapshot)-9,9))
        self.assertEqual(path.read_bytes(),snapshot)
        before={file.name:log.digest(file.read_bytes()) for file in self.root.iterdir()}
        found=self.cli('candidate','1:1')
        self.assertEqual(found['state'],'recorded')
        self.assertEqual(found['original_sha256'],log.digest(log.encode(found['entry'])))
        self.assertEqual({file.name:log.digest(file.read_bytes()) for file in self.root.iterdir()},before)
        self.cli('compress',1,error=True)

    def test_token_rotation_external_payload_and_space(self):
        settings=self.cli('status')['settings']
        self.assertIsNone(settings['budget'])
        self.assertEqual(settings['reserve'],1_000_000_000)
        a=self.add(text='ü'*610)
        b=self.add(text='ü'*610)
        self.assertEqual((a['ref'],b['ref']),('1:1','2:1'))
        big=self.add(text='long'*700)
        self.assertEqual(self.cli('original',big['ref'])['text'],'long'*700)
        self.assertEqual(self.cli('status')['files'][big['payload']],(self.root/big['payload']).stat().st_size)
        self.cli('close')
        meta=self.cli('compress',1)
        packed=(self.root/(log.seg(1)+'.gz')).read_bytes()
        self.assertEqual(log.digest(gzip.decompress(packed)),meta['sha256'])
        self.assertEqual(log.digest(packed),meta['compressed_sha256'])
        with self.store() as s:
            s.state['reserve']=2**61
            (self.root/'state.json').write_bytes(log.encode(s.state))
        before={p.name:p.read_bytes() for p in self.root.iterdir()}
        failure=json.loads(self.cli('append',data=self.event(),error=True)['error'])
        self.assertEqual(len(failure['choices']),3)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})
        self.cli('configure','--reserve',0)
        self.add()
        other=self.base/'unsupported'
        self.reader.write_text(json.dumps(dict(CONFIG,model='unknown')))
        self.cli('init','--reader',self.reader,root=other,error=True)
        self.assertFalse(other.exists())

    def test_seal_retry_without_decompress_and_tenth_gate(self):
        self.add()
        self.cli('close')
        with self.store() as s:
            with patch.object(log.gzip,'compress',return_value=b'invalid'):
                with self.assertRaisesRegex(ValueError,'gzip framing'):
                    s.compress(1)
            save=s.save
            def stop():
                if not s.state.get('pending_archive'):
                    raise OSError('fixture commit')
                save()
            with patch.object(s,'save',side_effect=stop),patch.object(gzip,'decompress',side_effect=AssertionError):
                with self.assertRaisesRegex(OSError,'fixture commit'):
                    s.compress(1)
        before={file.name:log.digest(file.read_bytes()) for file in self.root.iterdir()}
        self.assertIn('pending_archive',json.loads((self.root/'state.json').read_text()))
        found=self.cli('candidate','1:1')
        self.assertEqual(found['state'],'recorded')
        self.assertEqual({file.name:log.digest(file.read_bytes()) for file in self.root.iterdir()},before)
        self.cli('compress',1)
        self.cli('compress',1)
        self.assertEqual(self.cli('status')['settings']['order'],[1])
        self.assertFalse(self.cli('preview')['plan']['items'])

    def test_salvage_and_bounds(self):
        with self.store() as s:
            lines=[log.encode(dict(self.event(text=str(i)),date=log.now())) for i in range(3)]
            raw=lines[0]+b'bad\n'+lines[2]
            def probe(raw,packed,limit):
                s.put(log.seg(1)+'.gz',packed)
                return log.salvage(s,1,dict(records=3,bytes=limit,compressed_sha256=log.digest(packed),sha256=log.digest(raw)))
            rows,receipt=probe(raw,gzip.compress(raw),len(raw))
            self.assertEqual([r['ref'] for r in rows],['1:1','1:3'])
            self.assertEqual(receipt['unreadable'],1)
            packed=gzip.compress(raw)[:-6]
            rows,receipt=probe(raw,packed,len(raw))
            self.assertFalse(receipt['complete'])
            self.assertTrue(rows)
            huge=b'z\n'*100000
            rows,receipt=probe(huge,gzip.compress(huge),120)
            self.assertLessEqual(len(receipt['errors']),14)
            self.assertIn('expanded beyond',str(receipt))

    def test_summary_signals_knowledge_pin_prior_and_resolution_gate(self):
        groups=[
            [self.event(kind='decision',subject='units',units='mm',conditions='nominal',versions=['v1'])],
            [self.event(kind='interaction',signal='correction',refs={'request':'R','action':'A','correction':'C','result':'V'},
                     repair='confirmed',subject='same')]*2,
            [self.event(kind='interaction',signal='frustration',refs={'request':'R'},repair='unconfirmed')],
            [self.event(kind='conflict',subject='units',outcome='contradicted')],
            [self.event(kind='correction',candidate='knowledge',sources=[self.source],versions=[self.edition])],
            [self.event(kind='failure',candidate='skill',replay_tests=['test_scope'])],
            [self.event(kind='finding',scope='COMMON',original_needed=True)],
        ]+[[self.event()]]*3
        job=self.batch(groups)
        hand=self.cli('improvement-start',1)
        citation=hand['knowledge_candidates'][0]['resolution']
        self.assertEqual((citation['state'],citation['citations'][0]['locator']),('resolved',self.locator))
        self.assertTrue(citation['citations'][0]['statement_text'])
        self.assertEqual(hand['signals']['correction']['confirmed'],2)
        self.assertEqual(hand['signals']['frustration']['unconfirmed'],1)
        self.assertEqual(hand['originals_needed'],['7:1'])
        self.assertEqual(hand['unreadable'],0)
        self.assertEqual(hand['expected'],11)
        self.assertTrue(any(g['count']==2 for g in hand['new']))
        wrong=log.source_resolution({'ref':'K','sources':[self.source],'versions':['wrong']},self.cli('status')['settings']['kb'])
        self.assertEqual(wrong['state'],'unresolved')
        pending=dict(handoff=job['handoff'],owner='O',test_ref='T',outcome='open',status='closed',
                     dispositions={'5:1':'open','6:1':'accepted'})
        self.cli('result',1,data=pending,error=True)
        self.assertFalse(self.cli('preview')['plan']['items'])
        self.cli('result',1,data=dict(pending,status='open'))
        self.assertFalse(self.cli('preview')['plan']['items'])
        self.close_result(job,dispositions={'5:1':'accepted','6:1':'rejected'})
        self.batch()
        later=self.cli('improvement-start',2)
        self.assertTrue(later['prior_decisions_tests'])
        self.assertEqual(self.cli('status')['settings']['order'],list(range(1,21)))

    def test_worker_overlap_without_writer_lock_and_dedup(self):
        self.batch(dispatch=False)
        marker=self.base/'running'
        release=self.base/'release'
        code="""import importlib.util,sys,time
from pathlib import Path
spec=importlib.util.spec_from_file_location('log',sys.argv[1])
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
old=m.build_handoff
def paused(*args):
    Path(sys.argv[3]).touch()
    for i in range(500):
        if Path(sys.argv[4]).exists(): break
        time.sleep(.02)
    return old(*args)
m.build_handoff=paused
print(m.worker(sys.argv[2],'1'))"""
        proc=subprocess.Popen([sys.executable,'-B','-c',code,SCRIPT,self.root,marker,release],stdout=subprocess.PIPE)
        try:
            for _ in range(200):
                if marker.exists(): break
                time.sleep(.02)
            self.assertTrue(marker.exists())
            self.assertEqual(self.cli('worker',1)['state'],'processing')
            self.assertEqual(self.add()['ref'],'11:1')
            self.assertIsNone(proc.poll())
        finally:
            release.touch()
            proc.communicate(timeout=5)
        self.assertEqual(self.cli('worker',1)['state'],'success')
        self.assertEqual(self.cli('status')['settings']['jobs']['1']['attempts'],1)

    def test_cleanup_protected_refs_stale_open_damage_and_relocation(self):
        job=self.batch()
        self.close_result(job)
        copy=self.cli('register-copy',1)['path']
        first=self.root/log.seg(1)
        plan=self.cli('preview')
        self.assertEqual(len(plan['plan']['items']),11)
        self.cli('hold',1,'investigation')
        self.cli('apply',data=plan,error=True)
        self.assertNotIn(copy,{x['path'] for x in self.cli('preview')['plan']['items']})
        self.cli('release',1,'investigation')
        with first.open('rb'):
            self.assertNotIn(first.name,{x['path'] for x in self.cli('preview')['plan']['items']})
        to=self.base/'move'
        self.cli('relocate',to,'--approve-destination','bad',error=True)
        self.cli('relocate',to,'--approve-destination',to)
        self.assertEqual(self.cli('original','1:1',root=to),self.cli('original','1:1'))
        plan=self.cli('preview')
        packed=self.root/(first.name+'.gz')
        old=packed.read_bytes()
        packed.write_bytes(b'bad')
        self.cli('apply',data=plan,error=True)
        self.assertTrue(first.exists())
        packed.write_bytes(old)
        source=self.base/'project'
        source.write_text('protected')
        link=self.root/'disposable-foreign'
        link.symlink_to(source)
        self.cli('apply',data=plan,error=True)
        link.unlink()
        plan=self.cli('preview')
        self.assertIn(copy,self.cli('apply',data=plan)['removed'])
        self.assertFalse(first.exists())
        self.assertTrue(packed.exists())
        self.assertTrue((self.root/log.seg(11)).exists())
        self.assertEqual(source.read_text(),'protected')

    def test_common_zip_and_legacy_preservation(self):
        self.add(kind='finding',scope='COMMON',text='approved text; secret mixed remarks')
        settings=self.cli('status')['settings']
        text='approved text'
        approval=dict(store=settings['id'],ref='1:1',text=text,reviewer='B',sha256=log.digest(text.encode()))
        out=self.cli('common-zip',data=approval)
        data=base64.b64decode(out['base64'])
        self.assertEqual(log.digest(data),out['sha256'])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(z.read('finding.txt').decode(),text)
            self.assertNotIn(b'secret',b''.join(z.read(n) for n in z.namelist()))
        priv=self.add(kind='finding')['ref']
        self.cli('extract',data=dict(approval,ref=priv),error=True)
        self.cli('extract',data=dict(approval,reviewer='A'),error=True)
        state=self.root/'state.json'
        state.write_bytes(b'{"active":1}')
        saved=state.read_bytes()
        self.assertIn('legacy 0.4.4',self.cli('append',data=self.event(),error=True)['error'])
        self.assertEqual(state.read_bytes(),saved)

    def test_unreadable_archive_retention_retry_and_payload_guard(self):
        groups=[[self.event(text='nested '*1000)]]+[[self.event()]]*9
        self.batch(groups,dispatch=False)
        path=self.root/(log.seg(7)+'.gz')
        packed=path.read_bytes()
        path.unlink()
        self.assertTrue(self.cli('status')['blocked_by'])
        self.assertEqual(self.cli('worker',1)['state'],'failure')
        h=self.cli('improvement-start',1)
        self.assertEqual(h['affected_archives'],[7])
        self.assertEqual((h['unreadable'],h['unreadable_percent']),(1,10.0))
        self.assertFalse(self.cli('preview')['plan']['items'])
        path.write_bytes(packed)
        path.chmod(0o600)
        self.assertEqual(self.cli('worker',1)['state'],'success')
        job=self.cli('status')['settings']['jobs']['1']
        self.close_result(job)
        plan=self.cli('preview')
        payload=next(self.root.glob('payload-*'))
        payload.write_bytes(b'damaged')
        self.assertIn('payload digest mismatch',self.cli('apply',data=plan,error=True)['error'])
        self.assertTrue((self.root/log.seg(1)).exists())

    def test_budget_includes_archives_and_forecasts_growth(self):
        self.add()
        self.cli('close')
        self.cli('compress',1)
        s=self.cli('status')
        self.assertEqual(s['used'],sum(p.stat().st_size for p in self.root.iterdir()))
        with self.store() as store:
            store.state['budget']=s['used']
            (self.root/'state.json').write_bytes(log.encode(store.state))
        before=self.cli('status')['files']
        failure=json.loads(self.cli('append',data=self.event(),error=True)['error'])
        self.assertIn(log.seg(1)+'.gz',failure['files'])
        self.assertEqual(self.cli('status')['files'],before)
