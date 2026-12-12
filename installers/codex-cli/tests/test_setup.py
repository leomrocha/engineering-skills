"""Disposable project tests for the Codex reference setup and runtime binding."""
import atexit,contextlib,hashlib,importlib.util,json,os,re,shutil,sqlite3,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable
CLI=Path(os.environ.get('SKILLS_CLI_PATH',ROOT/'tooling/node_modules/skills/bin/cli.mjs')).resolve()
# needs_cli: each test that runs the pinned Skills CLI skips when cli.mjs is absent.
needs_cli=unittest.skipUnless(CLI.is_file(),'skills CLI absent: run `npm ci` in `installers/codex-cli/tooling/`')
SETUP=ROOT/'adapter/setup.py'
PACKAGE=ROOT.parents[1]
sys.path.insert(0,str(PACKAGE/'tests'))
from old_schema import add_runtime_database,needs_old_schema  # noqa: E402

def build_runtime():
    """Build the package archive with scripts/package.py build in a temporary folder and extract it.
    The package holds no database: add_runtime_database adds the database file of the old schema that
    KB_TEST_DB names, else a synthetic database."""
    folder=Path(tempfile.mkdtemp(prefix='engineering-skills-runtime-'))
    atexit.register(shutil.rmtree,folder,True)
    archive=folder/'engineering-skills.zip'
    subprocess.run([PY,'-B',str(PACKAGE/'scripts/package.py'),'build',str(archive)],cwd=PACKAGE,text=True,check=True)
    runtime=folder/'engineering-skills'
    with zipfile.ZipFile(archive) as package:package.extractall(runtime)
    archive.unlink()
    add_runtime_database(runtime)
    return runtime.resolve()

RUNTIME=Path(os.environ['ENGINEERING_SKILLS_TEST_RUNTIME']).resolve() if os.environ.get('ENGINEERING_SKILLS_TEST_RUNTIME') else build_runtime()
VERSION=json.loads((RUNTIME/'engineering-package.json').read_text())['version']
FIXTURE=ROOT/'tests/fixtures/unrelated'

def run(cmd,cwd=None,check=True,input=None):
    env=dict(os.environ,DISABLE_TELEMETRY='1')
    return subprocess.run(cmd,cwd=cwd,env=env,text=True,capture_output=True,check=check,input=input)

def install(project,skills=None,existing_agents=None,preexisting=False,runtime=RUNTIME):
    project.mkdir(parents=True,exist_ok=True)
    if existing_agents is not None:(project/'AGENTS.md').write_text(existing_agents)
    if preexisting:
        run(['node',str(CLI),'add',str(FIXTURE),'--skill','owner-unrelated','--agent','codex','--copy','--yes'],cwd=project)
    stage=project.parent/(project.name+'-stage')
    cmd=[PY,str(SETUP),'stage','--project',str(project),'--stage-dir',str(stage),'--runtime',str(runtime)]
    if skills:
        for name in skills:cmd.extend(['--skill',name])
    run(cmd,cwd=ROOT)
    plan=json.loads((stage/'plan.json').read_text())
    assert '.engineering-skills/binding.json' in plan['planned_writes'] and 'AGENTS.md' in plan['planned_writes']
    run([PY,str(SETUP),'apply','--stage-dir',str(stage),'--approval',plan['plan_id'],'--cli',str(CLI)],cwd=ROOT)
    return plan,stage

class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(tempfile.mkdtemp(prefix='engineering-skills-setup-'))
    def tearDown(self): shutil.rmtree(self.tmp,ignore_errors=True)

    @needs_old_schema
    @needs_cli
    def test_one_skill_route_from_subdir_restore_when_source_hidden(self):
        hidden=self.tmp/'runtime-source.hidden'
        source=self.tmp/'runtime-source'
        shutil.copytree(RUNTIME,source)
        install(self.tmp/'separate-source',['knowledge-search'],runtime=source)
        project=self.tmp/'separate-source'
        binding=json.loads((project/'.engineering-skills/binding.json').read_text())
        db=project/binding['runtime_path']/'kb/engineering/engineering.sqlite3'
        self.assertEqual(binding['installed_kb_sha256'],hashlib.sha256(db.read_bytes()).hexdigest())
        self.assertRegex(binding['installed_at'],r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        sub=project/'nested/subdir';sub.mkdir(parents=True)
        helper=project/'.engineering-skills/run.py'
        source.rename(hidden)
        try:
            def snapshot():
                return {p.relative_to(project).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in project.rglob('*') if p.is_file() and not p.is_symlink()}
            before=snapshot()
            result=run([PY,str(helper),'scripts/package.py','route','mechanical-engineer','--mode','local-retrieval'],cwd=sub)
            row=json.loads(result.stdout);self.assertEqual((row['role'],row['mode']),('mechanical-engineer','local-retrieval'))
            self.assertEqual(row['procedure']['id'],'knowledge-search')
            query={'term':'R-SEH-NTRS-C4-ORDERED','method':'exact','kind':'checklist','snapshot':'nasa-tolerance-22'}
            found=run([PY,str(helper),'kb/resources.py','--db',str(db),'discover'],cwd=sub,input=json.dumps(query))
            hit=json.loads(found.stdout)[0];self.assertEqual(hit['id'],'R-SEH-NTRS-C4-ORDERED');self.assertIn('Appendix C.4',hit['locator'])
            c4=run([PY,str(helper),'skills/knowledge-search/c4_review.py','--db',str(db)],cwd=sub,input=json.dumps({'snapshot':'nasa-tolerance-22','items':{}}))
            report=json.loads(c4.stdout);self.assertEqual(len(report['items']),53);self.assertTrue(all(x['outcome']=='UNKNOWN' for x in report['items']))
            self.assertEqual(snapshot(),before,'read-only routing/retrieval/review wrote project files')
            shutil.rmtree(project/'.agents/skills/knowledge-search')
            run(['node',str(CLI),'install','--agent','codex','--copy','--yes','--frozen-lockfile'],cwd=project)
            self.assertTrue((project/'.agents/skills/knowledge-search/SKILL.md').is_file())
        finally:hidden.rename(source)

    @needs_cli
    def test_all_skills_preconfigured_project_preserves_owner_and_lock(self):
        clean=self.tmp/'clean-all';install(clean)
        selected={p.name for p in (RUNTIME/'skills').iterdir() if (p/'SKILL.md').is_file()}
        self.assertIn('engineering-controlled-language',selected)
        self.assertEqual({p.name for p in (clean/'.agents/skills').iterdir() if p.is_dir()},selected)
        project=self.tmp/'all';install(project,existing_agents='# Owner instructions\n\nKeep this text.\n',preexisting=True)
        lock=json.loads((project/'skills-lock.json').read_text())
        self.assertEqual({p.name for p in (project/'.agents/skills').iterdir() if p.is_dir()},selected|{'owner-unrelated'})
        self.assertIn('owner-unrelated',lock['skills'])
        self.assertTrue((project/'.agents/skills/owner-unrelated/SKILL.md').is_file())
        agents=(project/'AGENTS.md').read_text();self.assertIn('Keep this text.',agents);self.assertIn('Engineering Skills project runtime',agents)

    @needs_cli
    def test_wrong_approval_and_skill_collision_make_no_project_writes(self):
        project=self.tmp/'blocked';project.mkdir();stage=self.tmp/'blocked-stage'
        run([PY,str(SETUP),'stage','--project',str(project),'--stage-dir',str(stage),'--runtime',str(RUNTIME),'--skill','knowledge-search'],cwd=ROOT)
        result=run([PY,str(SETUP),'apply','--stage-dir',str(stage),'--approval','wrong','--cli',str(CLI)],cwd=ROOT,check=False)
        self.assertNotEqual(result.returncode,0);self.assertFalse((project/'AGENTS.md').exists());self.assertFalse((project/'.engineering-skills').exists())
        skill=project/'.agents/skills/knowledge-search';skill.mkdir(parents=True);(skill/'SKILL.md').write_text('Owner edit.\n')
        result=run([PY,str(SETUP),'apply','--stage-dir',str(stage),'--approval',json.loads((stage/'plan.json').read_text())['plan_id'],'--cli',str(CLI)],cwd=ROOT,check=False)
        self.assertNotEqual(result.returncode,0);self.assertEqual((skill/'SKILL.md').read_text(),'Owner edit.\n');self.assertFalse((project/'.engineering-skills').exists());self.assertFalse((project/'AGENTS.md').exists())


    @needs_cli
    def test_cli_upgrade_rollback_and_project_isolation(self):
        first=self.tmp/'first';install(first,['knowledge-search'])
        second=self.tmp/'second';install(second)
        old=first/'.engineering-skills/runtime'/VERSION
        newer=first/'.engineering-skills/runtime/0.5.25-fixture'
        shutil.copytree(old,newer)
        manifest=json.loads((newer/'engineering-package.json').read_text());manifest['version']='0.5.25-fixture';(newer/'engineering-package.json').write_text(json.dumps(manifest,indent=2)+'\n')
        before=(first/'.agents/skills/knowledge-search/SKILL.md').read_bytes()
        run(['node',str(CLI),'add',str(newer),'--skill','knowledge-search','--agent','codex','--copy','--yes','--force'],cwd=first)
        upgraded=json.loads((first/'skills-lock.json').read_text())['skills']['knowledge-search']['source']
        self.assertIn('0.5.25-fixture',upgraded)
        run(['node',str(CLI),'add',str(old),'--skill','knowledge-search','--agent','codex','--copy','--yes','--force'],cwd=first)
        rolled=json.loads((first/'skills-lock.json').read_text())['skills']['knowledge-search']['source']
        self.assertIn(VERSION,rolled)
        self.assertEqual((first/'.agents/skills/knowledge-search/SKILL.md').read_bytes(),before)
        self.assertTrue((second/'.agents/skills/engineering-controlled-language/SKILL.md').is_file())
        run(['node',str(CLI),'remove','knowledge-search','--agent','codex','--yes'],cwd=first)
        self.assertFalse((first/'.agents/skills/knowledge-search').exists())
        self.assertTrue((second/'.agents/skills/knowledge-search/SKILL.md').is_file())


    @needs_cli
    def test_guarded_remove_preserves_owner_edits_and_unrelated_files(self):
        project=self.tmp/'remove';install(project,existing_agents='# Owner rules\n\nKeep custom policy.\n',preexisting=True)
        private = project / '.engineering-skills/private'
        private.mkdir(mode=0o700)
        marker = private / 'fixture-marker.txt'
        secret = b'B7_CANDIDATE_' + b'PRIVATE_MARKER_C24_V1'
        marker.write_bytes(secret)
        edited=project/'.agents/skills/engineering-writing/SKILL.md'
        edited.write_text(edited.read_text()+'\nOwner addition.\n')
        preview=run([PY,str(ROOT/'adapter/remove.py'),'--project',str(project),'--cli',str(CLI),'--skill','engineering-writing'],cwd=ROOT)
        self.assertIn('modified; preserved',preview.stdout)
        run([PY,str(ROOT/'adapter/remove.py'),'--project',str(project),'--cli',str(CLI),'--skill','engineering-writing','--apply'],cwd=ROOT)
        self.assertIn('Owner addition.',edited.read_text())
        self.assertTrue((project/'.agents/skills/owner-unrelated/SKILL.md').is_file())
        self.assertIn('Keep custom policy.',(project/'AGENTS.md').read_text())
        self.assertEqual(marker.read_bytes(),secret)
        last=self.tmp/'last';install(last,['engineering-writing'],existing_agents='# Keep me\n')
        run([PY,str(ROOT/'adapter/remove.py'),'--project',str(last),'--cli',str(CLI),'--apply'],cwd=ROOT)
        self.assertTrue((last/'AGENTS.md').read_text().startswith('# Keep me'))
        self.assertNotIn('Engineering Skills project runtime',(last/'AGENTS.md').read_text())

    @needs_cli
    def test_stale_stage_and_cli_failure_roll_back(self):
        project=self.tmp/'stale';project.mkdir();stage=self.tmp/'stage-stale'
        run([PY,str(SETUP),'stage','--project',str(project),'--stage-dir',str(stage),'--runtime',str(RUNTIME),'--skill','knowledge-search'],cwd=ROOT)
        (stage/'runtime/README.md').write_text('changed after review')
        plan=json.loads((stage/'plan.json').read_text())
        result=run([PY,str(SETUP),'apply','--stage-dir',str(stage),'--approval',plan['plan_id'],'--cli',str(CLI)],cwd=ROOT,check=False)
        self.assertNotEqual(result.returncode,0);self.assertIn('tree digest changed',result.stderr);self.assertFalse((project/'AGENTS.md').exists())
        stage2=self.tmp/'stage-cli-fail'
        run([PY,str(SETUP),'stage','--project',str(project),'--stage-dir',str(stage2),'--runtime',str(RUNTIME),'--skill','knowledge-search'],cwd=ROOT)
        fake=self.tmp/'fail.mjs';fake.write_text('process.exit(1)\n')
        plan2=json.loads((stage2/'plan.json').read_text())
        result=run([PY,str(SETUP),'apply','--stage-dir',str(stage2),'--approval',plan2['plan_id'],'--cli',str(fake)],cwd=ROOT,check=False)
        self.assertNotEqual(result.returncode,0);self.assertFalse((project/'AGENTS.md').exists());self.assertFalse((project/'.engineering-skills/runtime'/VERSION).exists())

    @needs_cli
    def test_database_change_logs_info_and_text_skill_is_independent(self):
        project=self.tmp/'digest';install(project,['knowledge-search'])
        db=project/'.engineering-skills/runtime'/VERSION/'kb/engineering/engineering.sqlite3';original=db.read_bytes();db.write_bytes(original+b'fixture-tamper')
        result=run([PY,str(project/'.engineering-skills/run.py'),'scripts/package.py','route','architect'],cwd=project,check=False)
        self.assertEqual(result.returncode,0);self.assertIn('INFO database changed since install',result.stderr)
        db.write_bytes(original)
        runtime=project/'.engineering-skills/runtime'/VERSION
        moved=project/'.engineering-skills/runtime/held'
        runtime.rename(moved)
        result=run([PY,str(project/'.engineering-skills/run.py'),'scripts/package.py','route','architect'],cwd=project,check=False)
        self.assertEqual(result.returncode,3);self.assertIn('bound runtime unavailable',result.stderr)
        moved.rename(runtime)
        text=(RUNTIME/'skills/engineering-writing/SKILL.md').read_text()
        self.assertIn('writing',text.lower())
        # This text-only skill has no script/runtime imports or KB command references.
        self.assertEqual(list((RUNTIME/'skills/engineering-writing').glob('*.py')),[])

    def test_runner_runs_command_and_logs_info_on_database_change(self):
        # This test copies the runner script and the runtime without the Skills CLI.
        project=self.tmp/'runner';helper=project/'.engineering-skills';runtime=helper/'runtime'/VERSION
        shutil.copytree(RUNTIME,runtime)
        shutil.copy(ROOT/'adapter/run.py',helper/'run.py')
        db=runtime/'kb/engineering/engineering.sqlite3'
        binding={'runtime_path':f'.engineering-skills/runtime/{VERSION}','package_version':VERSION,'installed_kb_sha256':hashlib.sha256(db.read_bytes()).hexdigest()}
        (helper/'binding.json').write_text(json.dumps(binding))
        same=run([PY,str(helper/'run.py'),'scripts/package.py','route','architect'],cwd=project,check=False)
        self.assertEqual(same.returncode,0,same.stderr);self.assertNotIn('database changed since install',same.stderr)
        with db.open('ab') as f:f.write(b'fixture-change')
        changed=run([PY,str(helper/'run.py'),'scripts/package.py','route','architect'],cwd=project,check=False)
        self.assertEqual(changed.returncode,0,changed.stderr);self.assertIn('INFO database changed since install',changed.stderr)
        self.assertEqual(json.loads(changed.stdout)['role'],'architect')

    def test_tree_digest_leaves_out_database(self):
        spec=importlib.util.spec_from_file_location('codex_setup',SETUP);setup=importlib.util.module_from_spec(spec);spec.loader.exec_module(setup)
        runtime=self.tmp/'runtime';shutil.copytree(RUNTIME,runtime)
        before=setup.tree_digest(runtime)
        with (runtime/'kb/engineering/engineering.sqlite3').open('ab') as f:f.write(b'fixture-change')
        self.assertEqual(setup.tree_digest(runtime),before)
        (runtime/'README.md').write_text('changed')
        self.assertNotEqual(setup.tree_digest(runtime),before)

    def test_apply_logs_info_on_staged_database_change_and_records_install(self):
        # A Node.js script that exits with code 0 replaces the Skills CLI: apply checks no skill copy.
        project=self.tmp/'staged-db';project.mkdir();stage=self.tmp/'staged-db-stage'
        cli=self.tmp/'ok.cjs';cli.write_text('process.exit(0)\n')
        run([PY,str(SETUP),'stage','--project',str(project),'--stage-dir',str(stage),'--runtime',str(RUNTIME),'--skill','knowledge-search'],cwd=ROOT)
        plan=json.loads((stage/'plan.json').read_text())
        self.assertNotIn('database_sha256',plan)
        with (stage/'runtime/kb/engineering/engineering.sqlite3').open('ab') as f:f.write(b'fixture-change')
        result=run([PY,str(SETUP),'apply','--stage-dir',str(stage),'--approval',plan['plan_id'],'--cli',str(cli)],cwd=ROOT,check=False)
        self.assertEqual(result.returncode,0,result.stderr);self.assertIn('INFO database changed since install',result.stderr)
        binding=json.loads((project/'.engineering-skills/binding.json').read_text())
        db=project/binding['runtime_path']/'kb/engineering/engineering.sqlite3'
        self.assertNotIn('database_sha256',binding)
        self.assertEqual(binding['installed_kb_sha256'],hashlib.sha256(db.read_bytes()).hexdigest())
        self.assertNotEqual(binding['installed_kb_sha256'],plan['installed_kb_sha256'])
        self.assertRegex(binding['installed_at'],r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')

    @needs_old_schema
    def test_skill_command_runs_and_logs_info_after_database_record_write(self):
        # A Node.js script that exits with code 0 replaces the Skills CLI: the runner needs no skill copy.
        project=self.tmp/'record-write';project.mkdir();stage=self.tmp/'record-write-stage'
        cli=self.tmp/'ok.cjs';cli.write_text('process.exit(0)\n')
        run([PY,str(SETUP),'stage','--project',str(project),'--stage-dir',str(stage),'--runtime',str(RUNTIME),'--skill','knowledge-search'],cwd=ROOT)
        plan=json.loads((stage/'plan.json').read_text())
        run([PY,str(SETUP),'apply','--stage-dir',str(stage),'--approval',plan['plan_id'],'--cli',str(cli)],cwd=ROOT)
        binding=json.loads((project/'.engineering-skills/binding.json').read_text())
        db=project/binding['runtime_path']/'kb/engineering/engineering.sqlite3'
        helper=project/'.engineering-skills/run.py'
        query=json.dumps({'term':'R-SEH-NTRS-C4-ORDERED','method':'exact','kind':'checklist','snapshot':'nasa-tolerance-22'})
        command=[PY,str(helper),'kb/resources.py','--db',str(db),'discover']
        before=run(command,cwd=project,check=False,input=query)
        self.assertEqual(before.returncode,0,before.stderr);self.assertNotIn('database changed since install',before.stderr)
        # The table namespace is outside the reviewed snapshot digest, so the command accepts the database with the new record.
        with contextlib.closing(sqlite3.connect(db)) as con, con:
            con.execute('INSERT INTO namespace(prefix,iri) VALUES(?,?)',('fixture','https://example.org/fixture#'))
        self.assertNotEqual(hashlib.sha256(db.read_bytes()).hexdigest(),binding['installed_kb_sha256'])
        after=run(command,cwd=project,check=False,input=query)
        self.assertEqual(after.returncode,0,after.stderr);self.assertEqual(after.stderr.count('INFO database changed since install'),1,after.stderr)
        self.assertEqual([hit['id'] for hit in json.loads(after.stdout)],['R-SEH-NTRS-C4-ORDERED'])

if __name__=='__main__':unittest.main(verbosity=2)
