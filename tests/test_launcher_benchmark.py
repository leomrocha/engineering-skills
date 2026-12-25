"""Provider-neutral benchmark scoring and probe scheduling with deterministic fixture responses."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools/improvement-loop'))
sys.path.insert(0,str(ROOT/'kb'))
import benchmark
import launcher_benchmark as driver
from test_benchmark import make_db
from launcher_dispatch import Waiting


class FixtureWorker:
    def __init__(self, root, src):
        self.root, self.src = root, src
        self.requests = {}
        self.paused = False

    def call(self, key, role, brief, schema):
        if key not in self.requests:
            self.requests[key] = brief
        if self.requests[key] != brief:
            raise AssertionError('fixture request changed during replay')
        if key.endswith('question_writer'):
            answer = {'questions':[dict(id='Q1',question='Which class represents a node?',level='L1',
                                       answer_kind='label_set',answer=['node'],
                                       locators=[dict(file=str(self.src),line=1)])]}
        elif key.endswith('answer'):
            if not self.paused:
                self.paused = True
                raise Waiting(Path('answer.json'))
            answer = {'answers':{'Q1':['node']}}
        else:
            raise AssertionError(key)
        return dict(answer,model='fixture',note='',error='')


class BenchmarkAdapterTest(unittest.TestCase):
    def test_actual_score_replays_worker_calls_and_reuses_verified_measurements(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            docs = root/'skills/knowledge-curation/agents'
            docs.mkdir(parents=True)
            for role in ('question_writer','answer'):
                shutil.copy2(ROOT/'skills/knowledge-curation/agents'/f'benchmark-{role}.md',docs)
            src = root/'input.md'
            src.write_text('A node is a class in the fixture.\n')
            db = root/'kb.sqlite3'
            make_db(db)
            worker = FixtureWorker(root,src)
            work = root/'score'
            work.mkdir()
            args = worker,'fixture-check',work,'fixture',db,[src],None,dict(ran=1,failures=0,errors=0)
            with mock.patch.object(benchmark,'default_adapter',side_effect=AssertionError('external command')):
                with self.assertRaises(Waiting):
                    driver.score(*args)
                self.assertFalse((work/'work-benchmark').exists())
                out = driver.score(*args)
                result = json.loads((out/'result.json').read_text())
                self.assertEqual(result['measures']['M6']['value'],1.0)
                self.assertEqual(set(worker.requests),{'fixture-check-question_writer','fixture-check-answer'})
                with mock.patch.object(worker,'call',side_effect=AssertionError('duplicate')):
                    self.assertEqual(driver.score(*args),out)
                (out/'tests.json').write_text('{}')
                with self.assertRaisesRegex(ValueError,'output changed'):
                    driver.score(*args)

    def test_refuses_locator_outside_packet_before_opening_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp).resolve()/'sample.md'
            response = dict(model='fixture',error='',note='',questions=[
                dict(locators=[dict(file='/private/held-out.sql',line=1)])])
            ctx = mock.Mock(root=ROOT)
            ctx.call.return_value = response
            with self.assertRaisesRegex(ValueError,'locator outside'):
                driver.WorkAdapter(ctx,'check',[source])('question_writer',dict(texts={str(source):'text'}))

    def test_probe_schedule_drives_both_sides_and_does_not_accept_unfinished_worker(self):
        import loop_sandbox
        worker = mock.Mock(round=1, launch=1, root=ROOT)
        folder = Path('tmp/improvement-loop/rounds/round-1')
        plan = [(dict(name='example'),[])]
        operations = []
        def fixed(key,argv):
            operations.append((key,tuple(argv)))
            if 'build' not in argv:
                return {'ok':True,'commit':'0'*40,'ran':1,'failures':0,'errors':0}
            return {'ok':True,'status':'waiting','step':'terms'} if argv[-1]=='1' else {'ok':True,'status':'complete'}
        worker.fixed.side_effect = fixed
        worker.call.return_value = {'done':True,'error':'','note':''}
        with mock.patch.object(loop_sandbox,'available'), mock.patch.object(driver,'probe_plans',return_value=plan):
            driver.prepare_pair(worker,folder,1,{})
            self.assertEqual(len(operations),8)
            self.assertEqual(worker.call.call_count,2)
            worker.call.return_value = {'done':False,'error':'fixture unit missing','note':''}
            partial = driver.prepare_pair(worker,folder,1,{})
            self.assertTrue(any('fixture unit missing' in e for e in partial['errors']))
            self.assertEqual(partial['builds'],{})

    def test_regression_precedes_unavailable_or_incomplete_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ctx = mock.Mock(root=root,round=1)
            folder = Path('tmp/improvement-loop/rounds/round-1')
            prepared = dict(errors=[],suites={'before':{'failures':0,'errors':0},'after':{'failures':1,'errors':0}})
            observed = {'passed':False,'worse':['M1','tests.failures'],'unavailable':['M2']}
            with mock.patch.object(driver,'read',return_value={'kbs':[{'name':'first'},{'name':'missing'}]}), \
                 mock.patch.object(driver,'prepare_pair',return_value=prepared), \
                 mock.patch.object(driver,'compare_probe',side_effect=[observed, ValueError('absent probe')]):
                out = driver.generalize(ctx,folder,1,{})
            self.assertTrue(out['ran'])
            self.assertFalse(out['passed'])
            self.assertEqual(out['bad_measures'],2)
            self.assertIn('absent probe',out['error'])
            report = json.loads((root/driver.area(1,1)/'comparison.json').read_text())
            self.assertEqual(report['comparisons'][0]['comparison'],observed)
            self.assertEqual(report['coverage_text'],'coverage of the source types not recorded')

    def test_native_prepare_reads_tag_and_head_and_registers_the_verified_original(self):
        import loop_sandbox
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),'-c','user.name=Fixture',
                                                '-c','user.email=fixture@example.invalid',*args]).decode().strip()
            kb = root/'kb/example'
            kb.mkdir(parents=True)
            source = root/'_local/sources/example.md'
            source.parent.mkdir(parents=True)
            source.write_text('Example source.\n')
            (root/'.gitignore').write_text('tmp/\n_local/\n')
            (kb/'kb.json').write_text('{"domain":"example","extractions":"old"}')
            (kb/'sources.jsonl').write_text(json.dumps(dict(id='EXAMPLE',path='../../_local/sources/example.md',
                                                              sha256=driver.digest(source),url='https://example.org/'))+'\n')
            tools = root/'tools/improvement-loop'
            tools.mkdir(parents=True)
            (tools/'targets.json').write_text(json.dumps({'kbs':[{'name':'example','kb':'kb/example'}]}))
            git('init','-q')
            git('add','.')
            git('commit','-qm','fixture baseline')
            before = git('rev-parse','HEAD')
            git('tag','round-start/improvement-loop-1-L1')
            (kb/'kb.json').write_text('{"domain":"example","revision":2}')
            git('commit','-qam','fixture change')
            probe = root/'tmp/improvement-loop/probe'
            probe.mkdir(parents=True)
            (probe/'example.json').write_text(json.dumps({'targets':['_local/sources/example.md']}))
            with mock.patch.object(loop_sandbox,'available'):
                a = driver.prepare_inputs(root,1,1,1,'before')
                b = driver.prepare_inputs(root,1,1,1,'after')
            self.assertEqual((a['commit'],b['commit']),(before,git('rev-parse','HEAD')))
            folder = root/driver.area(1,1)
            manifest = json.loads((folder/'builds.json').read_text())
            for side in ('before','after'):
                reg = json.loads((folder/side/'example/kb/sources.jsonl').read_text())
                self.assertEqual((reg['id'],reg['sha256']),('EXAMPLE',driver.digest(source)))
                self.assertEqual(driver.snapshot_hash(folder/'trees'/side),manifest['sides'][side]['snapshot_sha256'])
            config = json.loads((tools/'targets.json').read_text())
            config['kbs'].append({'name':'no-probe','kb':'kb/no-probe'})
            (tools/'targets.json').write_text(json.dumps(config))
            self.assertEqual([row['name'] for row,_ in driver.probe_plans(root,omit_missing=True)],['example'])
            source.write_text('Changed version.\n')
            with self.assertRaisesRegex(ValueError,'digest unavailable'):
                driver.probe_plans(root)

    def test_probe_runtime_error_names_the_cause_before_a_sandbox_command(self):
        import loop_sandbox
        packages = '/opt/python/lib/site-packages'
        linux = dict(platform='linux', base_prefix='/opt/python', _base_executable='/opt/python/bin/python3')
        def cause(problem=None, site=packages, **changes):
            side = loop_sandbox.SandboxUnavailable(problem) if problem else None
            with mock.patch.multiple(driver.sys, **{**linux, **changes}), \
                    mock.patch.object(driver.sysconfig, 'get_path', return_value=site), \
                    mock.patch.object(loop_sandbox, 'available', side_effect=side, return_value=['bwrap']), \
                    mock.patch.object(loop_sandbox, 'invoke', side_effect=lambda argv: argv):
                found = driver.probe_runtime_error(ROOT)
                if found:
                    with self.assertRaises(ValueError) as raised:
                        driver.sandbox_command(ROOT, ROOT, ['x.py'], ROOT, [])
                    self.assertEqual(str(raised.exception), found)
                else:
                    self.assertEqual(driver.sandbox_command(ROOT, ROOT, ['x.py'], ROOT, [])[0], 'bwrap')
                return found
        self.assertIsNone(cause())
        self.assertIn('this host is darwin', cause(platform='darwin'))
        self.assertIn('/home-folder/python', cause(base_prefix='/home-folder/python'))
        self.assertIn('/elsewhere/site-packages', cause(site='/elsewhere/site-packages'))
        self.assertEqual(cause('namespace denied'), 'namespace denied')

    def test_probe_schedule_refuses_unavailable_native_isolation_before_commands(self):
        import loop_sandbox
        worker = mock.Mock()
        with mock.patch.object(loop_sandbox,'available',side_effect=loop_sandbox.SandboxUnavailable('namespace denied')):
            with self.assertRaisesRegex(ValueError,'namespace denied'):
                driver.prepare_pair(worker,Path('unused'),1,{})
        worker.fixed.assert_not_called()
        worker.call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
