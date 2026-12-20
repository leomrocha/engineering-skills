"""Verify the native package layout and execute its shared MCP registration."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'installers/native/build.py'


class NativeMarketplace(unittest.TestCase):
    def run_packaged_assessor(self, skill_dir, record, rules):
        with tempfile.TemporaryDirectory() as folder:
            record_path = Path(folder) / 'record.json'
            rules_path = Path(folder) / 'rules.json'
            record_path.write_text(json.dumps(record))
            rules_path.write_text(json.dumps(rules))
            instructions = (skill_dir / 'SKILL.md').read_text(encoding='utf-8')
            rule_command = next(line.split('`')[1] for line in instructions.splitlines()
                                if '$SKILL_DIR/scripts/assess.py' in line and '--rules RULES.json' in line)
            self.assertEqual(rule_command,
                             'uv run --offline --no-sync python -B "$SKILL_DIR/scripts/assess.py" '
                             'PROJECT_RECORD.json --rules RULES.json')
            completed = subprocess.run(['uv', 'run', '--offline', '--no-sync', 'python', '-B',
                                        str(skill_dir / 'scripts/assess.py'), str(record_path),
                                        '--rules', str(rules_path)], cwd=ROOT,
                                       env=dict(os.environ, SKILL_DIR=str(skill_dir),
                                                UV_CACHE_DIR=str(Path(folder) / 'uv-cache')),
                                       capture_output=True, text=True)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        return json.loads(completed.stdout)

    def test_codex_command_entries_require_explicit_plugin_opt_in(self):
        from harness import commands
        from installers.native.command_skills import verify

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            for layout, flags in (("normal", []), ("commands", ["--command-skills"])):
                completed = subprocess.run(
                    [sys.executable, "-B", BUILD, "codex", work / layout, *flags],
                    check=True, capture_output=True, text=True,
                )
                plugin = work / layout / "plugins/engineering-skills"
                rows = {path.name for path in (plugin / "skills").iterdir()
                        if (path / "SKILL.md").is_file()}
                manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
                ordinary = {row["id"] for row in manifest["components"] if row["kind"] == "skill"}
                expected = set(manifest["command_skills"]) if flags else set()
                self.assertEqual(rows, ordinary | expected)
                self.assertEqual(set(json.loads(completed.stdout)["command_skills"]), expected)
                self.assertFalse((plugin / "hooks/hooks.json").exists())
                if flags:
                    for relative, data in verify(ROOT, manifest).items():
                        self.assertEqual((plugin / relative).read_bytes(), data)
        self.assertEqual(len(commands.FAMILIES), 15)

    def test_host_layouts_share_read_only_catalog_launcher(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()  # macOS: /var links to /private/var; build.py refuses a linked parent
            registrations = []
            for host, suffix, marketplace in [
                ('codex', '.codex-plugin', '.agents/plugins'),
                ('claude', '.claude-plugin', '.claude-plugin'),
            ]:
                dest = work / host
                subprocess.run([sys.executable, '-B', BUILD, host, dest], check=True, capture_output=True)
                plugin = dest / 'plugins/engineering-skills'
                manifest = json.loads((plugin/suffix/'plugin.json').read_text())
                self.assertEqual(manifest['name'], 'engineering-skills')
                self.assertTrue((dest/marketplace/'marketplace.json').is_file())
                for name in ('engineering-router', 'engineering-writing', 'knowledge-curation', 'knowledge-search'):
                    self.assertTrue((plugin/'skills'/name/'SKILL.md').is_file())
                schema_rel = Path('skills/knowledge-curation/agents/docling-items.json')
                schema = plugin/schema_rel
                self.assertTrue(schema.is_file())
                self.assertEqual(schema.read_bytes(), (ROOT/schema_rel).read_bytes())
                prompt = (plugin/'skills/knowledge-curation/agents/pdf.md').read_text(encoding='utf-8')
                self.assertIn('agents/docling-items.json', prompt)
                guide_rel = Path('kb/SOURCE-BATCHES.md')
                guide = plugin/guide_rel
                self.assertEqual(guide.read_bytes(), (ROOT/guide_rel).read_bytes())
                curation_skill = plugin/'skills/knowledge-curation/SKILL.md'
                self.assertIn('../../kb/SOURCE-BATCHES.md', curation_skill.read_text(encoding='utf-8'))
                guide_link = (curation_skill.parent/'../../kb/SOURCE-BATCHES.md').resolve()
                self.assertEqual(guide_link, guide.resolve())
                self.assertTrue(guide_link.is_file())
                self.assertTrue((plugin/'profiles/README.md').is_file())
                feature_skill = plugin/'skills/feature-tolerances'
                self.assertTrue((feature_skill/'SKILL.md').is_file())
                self.assertIn('Set `SKILL_DIR` to the directory containing the active `SKILL.md`',
                              (feature_skill/'SKILL.md').read_text(encoding='utf-8'))
                self.assertIn('"$SKILL_DIR/scripts/assess.py"',
                              (feature_skill/'SKILL.md').read_text(encoding='utf-8'))
                assessor_rel = Path('skills/feature-tolerances/scripts/assess.py')
                assessor = plugin/assessor_rel
                self.assertTrue(assessor.is_file())
                self.assertEqual(assessor.read_bytes(), (ROOT/assessor_rel).read_bytes())

                selection = {'characteristic': 'mating_fit', 'feature': 'fixture_tenon_joint',
                             'material': 'fixture_softwood', 'quality': 'fixture_hand_fit',
                             'purpose': 'fixture_joinery', 'scale': 'fixture_joint', 'unit': 'mm'}
                rules = []
                cases = [
                    ({'male': '5.3', 'opening': '5'}, {'value': '0.3', 'unit': 'mm'}, 'INTERFERENCE'),
                    ({'male': '200.3', 'opening': '200'}, {'value': '0.3', 'unit': 'mm'}, 'INTERFERENCE'),
                    ({'male': '70', 'opening': '72.98'}, {'value': '-2.98', 'unit': 'mm'}, 'CLEARANCE'),
                ]
                for dimensions, expected_observed, expected_condition in cases:
                    record = {'project': 'Fixture project', 'revision': 'A', 'selection': selection,
                              'measurement': {'type': 'mating_fit', **dimensions, 'axis': 'fixture axis X',
                                              'unit': 'mm', 'source': 'Fixture measurement'},
                              'requirement': {'state': 'UNDEFINED', 'reason': 'Fixture has no sourced rule'}}
                    if dimensions['opening'] == '72.98':
                        record['geometry_checks'] = {'x_total_clearance_mm': '2.98',
                                                     'x_clearance_per_face_mm': '1.49',
                                                     'y_contact_mm': '0', 'tip_male_mm': '90',
                                                     'tip_opening_mm': '95', 'tip_gap_mm': '5',
                                                     'collision_precision_mm': '0.000001'}
                    result = self.run_packaged_assessor(feature_skill, record, rules)
                    assessment = result['assessment']
                    self.assertEqual(assessment['status'], 'OPEN')
                    self.assertFalse(assessment['resolved'])
                    self.assertEqual(assessment['observed'], expected_observed)
                    self.assertEqual(assessment['fit_condition'], expected_condition)
                    self.assertEqual(result['record'], record)
                hook = plugin/'hooks/hooks.json'
                self.assertEqual(hook.is_file(), host == 'claude')
                if host == 'claude':
                    command = json.loads(hook.read_text())['hooks']['SessionStart'][0]['hooks'][0]['command']
                    self.assertIn('session_start.py', command)
                    # The shell runs the command string of hooks.json, as Claude Code does.
                    output = subprocess.run(['/bin/sh', '-c', command], check=True, capture_output=True, text=True,
                                            env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(plugin))).stdout
                    context = json.loads(output)['hookSpecificOutput']
                    self.assertEqual(context['hookEventName'], 'SessionStart')
                    self.assertEqual(context['additionalContext'],
                                     (ROOT/'skills/engineering-router/SKILL.md').read_text(encoding='utf-8'))
                self.assertFalse(list(dest.rglob('*.sqlite*')))
                registrations.append(json.loads((plugin/'.mcp.json').read_text())['mcpServers']['engineering-knowledge'])
            self.assertEqual(*registrations)

            spec = registrations[0]
            self.assertEqual(spec['args'][:4], ['run', '--no-sync', '--offline', '--no-cache'])
            bad_cache = work / 'cache-file'
            bad_cache.touch()
            env = dict(os.environ, UV_CACHE_DIR=str(bad_cache))
            requests = [
                dict(jsonrpc='2.0', id=1, method='initialize', params=dict(protocolVersion='2025-06-18')),
                dict(jsonrpc='2.0', method='notifications/initialized'),
                dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name='list_kbs')),
                dict(jsonrpc='2.0', id=3, method='tools/call', params=dict(name='get', arguments={
                    'kb': 'engineering', 'id': 'R-JRC-B2-PRESSURE', 'rev': 1})),
            ]
            project_subdir = work / 'user_project' / 'subdirectory'
            project_subdir.mkdir(parents=True)
            def verify(cwd):
                stream = subprocess.run([spec['command'], *spec['args']], cwd=cwd,
                                        input='\n'.join(map(json.dumps, requests)) + '\n',
                                        capture_output=True, text=True, timeout=20, check=True, env=env)
                _, inventory, resource = [json.loads(line)['result'] for line in stream.stdout.splitlines()]
                result = inventory['structuredContent']['result']
                self.assertEqual({entry['kb'] for entry in result}, {
                    'engineering', 'ontology-engineering', 'controlled-language'})
                detail = resource['structuredContent']['result']['result']
                self.assertEqual((detail['id'], detail['rev'], detail['source']),
                                 ('R-JRC-B2-PRESSURE', 1, 'JRC-B2-PRESSURE'))
                self.assertEqual(detail['citation']['edition_id'], 'ed-098bb75373494ce1b05fd14a')
                self.assertIn('printed pp. 140–141', detail['citation']['locator'])
                return detail['citation']

            default_citation = verify(project_subdir)
            project = project_subdir.parent
            subprocess.run([sys.executable, '-B', ROOT/'installers/multiclient/adapter/bind_runtime.py',
                            '--project', project, '--runtime', ROOT], check=True, capture_output=True)
            (project/'.engineering-skills/data.json').write_text(json.dumps({'data_root': str(ROOT)}))
            self.assertFalse(list(project.rglob('*.sqlite*')))
            self.assertEqual(verify(project), default_citation)
            self.assertEqual(verify(project_subdir), default_citation)
