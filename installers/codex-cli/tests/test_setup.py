"""Disposable project tests for the Codex reference setup and runtime binding."""
import atexit,hashlib,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable
CLI=Path(os.environ.get('SKILLS_CLI_PATH',ROOT/'tooling/node_modules/skills/bin/cli.mjs')).resolve()
# needs_cli: each test that runs the pinned Skills CLI skips when cli.mjs is absent.
needs_cli=unittest.skipUnless(CLI.is_file(),'skills CLI absent: run `npm ci` in `installers/codex-cli/tooling/`')
SETUP=ROOT/'adapter/setup.py'
PACKAGE=ROOT.parents[1]
sys.path.insert(0, str(PACKAGE/'installers/multiclient/adapter'))
from bind_runtime import read_manifest, stage_runtime


def build_runtime():
    source = Path(os.environ.get('ENGINEERING_SKILLS_TEST_RUNTIME', PACKAGE)).resolve()
    folder = Path(tempfile.mkdtemp(prefix='engineering-skills-runtime-'))
    atexit.register(shutil.rmtree, folder, True)
    stage_runtime(source, read_manifest(source)[1], folder)
    return folder


RUNTIME = build_runtime()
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

    @needs_cli
    def test_one_skill_route_from_subdir_restore_when_source_hidden(self):
        hidden=self.tmp/'runtime-source.hidden'
        source=self.tmp/'runtime-source'
        shutil.copytree(RUNTIME,source)
        install(self.tmp/'separate-source',['knowledge-search'],runtime=source)
        project=self.tmp/'separate-source'
        binding=json.loads((project/'.engineering-skills/binding.json').read_text())
        self.assertFalse(list((project/binding['runtime_path']).rglob('*.sqlite3')))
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


    def test_stage_includes_code_only(self):
        project = self.tmp/'project'
        project.mkdir()
        stage = self.tmp/'stage'
        run([PY, str(SETUP), 'stage', '--project', str(project), '--stage-dir', str(stage),
             '--runtime', str(RUNTIME), '--skill', 'engineering-writing'])
        self.assertFalse(list(stage.rglob('*.sqlite3')))
        self.assertEqual(json.loads((stage/'plan.json').read_text())['code_binding_version'], 1)


if __name__ == '__main__':
    unittest.main()
