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
