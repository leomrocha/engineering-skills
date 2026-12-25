"""Exercise the brief, Markdown checker and ingestion guide through their public inputs."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / 'skills/engineering-controlled-language/check.py'
GUIDE = ROOT / 'skills/knowledge-curation/SKILL.md'


def check(text, **options):
    request = dict(text=text, request_id='report', owner='writer',
                   original_request='Check the report and preserve formulas.', **options)
    proc = subprocess.run([sys.executable, '-B', CHECK], input=json.dumps(request),
                          text=True, capture_output=True, check=True)
    return json.loads(proc.stdout)


class WritingReporting(unittest.TestCase):
    def test_bound_brief_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder).resolve()
            config = project / '.engineering-skills'
            config.mkdir()
            env = dict(os.environ, ENGINEERING_SKILLS_BINDING=str(config / 'binding.json'),
                       XDG_CONFIG_HOME=folder)

            def brief():
                proc = subprocess.run(
                    [sys.executable, '-B', ROOT / 'kb/writing_profile.py', 'brief',
                     '--document', 'proposal', '--task', 'Write the proposal', '--language', 'en',
                     '--mode', 'standard'], capture_output=True, text=True, env=env, check=True)
                result = json.loads(proc.stdout)
                self.assertIn('formal-check', {row['operation'] for row in result['unable_to_run']})
                self.assertTrue(result['brief']['core_checks'])
                return result['lookup']

            def failure(code):
                lookup = brief()
                self.assertEqual(lookup['outcome'], 'unable_to_run')
                self.assertEqual(lookup['code'], code)
                self.assertNotIn(folder, lookup['reason'])
                return lookup['reason']

            self.assertIn('.engineering-skills/data.json', failure('missing_data_root'))
            data = config / 'data.json'
            data.write_text(json.dumps({'data_root': 'fixture'}))
            failure('invalid_data_root')
            fixture = project / 'fixture'
            (fixture / '.git').mkdir(parents=True)
            failure('missing_file')
            catalog = fixture / 'kb/controlled-language/ontology.sqlite3'
            catalog.parent.mkdir(parents=True)
            catalog.write_bytes(b'wrong format for a database')
            failure('schema_error')
            catalog.unlink()
            with closing(sqlite3.connect(catalog)) as db:
                for schema in ('schema.sql', 'ontology.sql'):
                    db.executescript((ROOT / 'kb' / schema).read_text())
                db.executescript('''
                    INSERT INTO source_document(document_id, issuer, title) VALUES('doc', 'Lab', 'Guide');
                    INSERT INTO document_edition(edition_id, document_id, revision, publication_type, url)
                        VALUES('ed', 'doc', 'v1', 'test', 'urn:guide');
                ''')
            lookup = brief()
            self.assertEqual(lookup['outcome'], 'checked')
            self.assertEqual(lookup['editions'], [dict(edition_id='ed', revision='v1', url='urn:guide')])

    def test_access_diagnostic_redacts_error_details(self):
        # Deny only the lookup in a child process. chmod cannot simulate access
        # failure under a privileged test runner.
        script = """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv.pop(1))
import writing_profile
with patch.object(writing_profile, 'lookup_evidence', side_effect=PermissionError('private/path')):
    writing_profile.main()
"""
        proc = subprocess.run(
            [sys.executable, '-B', '-c', script, ROOT / 'kb', 'brief', '--document', 'test',
             '--task', 'review', '--language', 'en', '--mode', 'draft'],
            text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(proc.stdout)['lookup']['code'], 'access_failure')
        self.assertNotIn('private/path', proc.stdout + proc.stderr)

    def test_protected_equation_and_prose(self):
        equation = '$$\nS = a + b\n$$'
        source = 'The counter reports the sum.\n\n' + equation + '\n'
        inv = check(source)['inventory']
        self.assertEqual(inv['gaps'], [])
        self.assertEqual([r['kind'] for r in inv['regions']], ['paragraph', 'math'])
        formula = inv['regions'][1]
        self.assertTrue(all(formula['immutable']))
        self.assertEqual(formula['rendered'], equation)
        self.assertIn(['math', equation], inv['literal_spans'])
        proposal = dict(request_id='report', owner='writer', text=source.replace('a + b', 'a - b'))
        self.assertEqual(check(source, operation='verify_revision', proposal=proposal)['reason'],
                         'protected_content_changed')

    def test_inline_and_block_math_with_independent_prose(self):
        equation = '\\[\r\nα = β\r\n\\]'
        source = ('π costs $25 or $30. $x_i$ and \\(y\\) and $$z$$.\r\n' + equation
                  + '\r\n```\n$$\n```\nThis handles stuff.')
        result = check(source)
        inv = result['inventory']
        self.assertEqual([v for k, v in inv['literal_spans'] if k == 'math'],
                         ['$x_i$', r'\(y\)', '$$z$$', equation])
        self.assertEqual(inv['gaps'], [])
        first, display, code, prose = inv['regions']
        self.assertFalse(any(first['immutable'][:first['rendered'].index('$x_i$')]))
        self.assertEqual(source.encode()[display['start']:display['end']], equation.encode())
        self.assertEqual(code['kind'], 'code')
        self.assertTrue(any(c['region'] == prose['id'] and c['finding'] == 'review_required'
                            for c in result['checks']))

    def test_broken_math_reports_gap(self):
        for delimiter in ('$x', '$$', r'\[', r'\]', r'Check \[x', r'y\]'):
            result = check('This handles stuff.\n' + delimiter + '\nX\n\nOther things.')
            self.assertEqual(result['inventory']['regions'][-1]['rendered'], 'Other things.')
            self.assertIn('unmatched_math_delimiter', {g['reason'] for g in result['inventory']['gaps']})
            self.assertTrue(any(c['region'] == 'region-1' and c['finding'] == 'review_required'
                                for c in result['checks']))

    def test_ingestion_guide_and_snapshot(self):
        guide = GUIDE.read_text()
        section = guide.split('## Report knowledge-base ingestion\n')[1].split('\n## ')[0]
        self.assertLess(section.index('present it before starting'), section.index('Wait for any required approval'))
        self.assertIn('reuse approval for the same scope', section)
        self.assertIn('distinct source IDs', section)
        self.assertIn('Count each file once', section)
        table = '\n'.join(line for line in section.splitlines() if line.startswith('|'))
        reported = table.replace('3 descriptions for 4 distinct source IDs | 3 / 4 | 75.0%',
                                 '5,872 descriptions for 5,963 distinct source IDs | 5,872 / 5,963 | 98.5%')
        reported = reported.replace('6 pages with text of 8 PDF pages | 6 / 8 | 75.0%',
                                    '14,300 pages with text of 25,858 PDF pages | 14,300 / 25,858 | 55.3%')
        self.assertIn('5,872 / 5,963', reported)
        self.assertIn('14,300 / 25,858', reported)
        for text in (reported, table):
            result = check(text, columns=['Operation', 'Output location', 'Count and denominator',
                                          'Ratio', 'Percentage'])
            header = next(c for c in result['checks'] if c['rule'] == 'request.columns')
            self.assertEqual(header['finding'], 'none_within_checked_scope')
            cells = [r['rendered'].strip() for r in result['inventory']['regions'] if not r.get('header')]
            self.assertEqual(len(cells), 25)
            self.assertEqual(cells[16], 'batch/records.json')
            self.assertIn('kb_fact', cells[21])
            self.assertEqual(cells[-2:], ['–', '–'])
            for offset in range(0, 20, 5):
                count, ratio, percent = cells[offset+2:offset+5]
                numerator, total = ratio.split(' / ')
                self.assertIn(numerator, count)
                self.assertIn(total, count)
                self.assertEqual(percent, f"{int(numerator.replace(',', '')) / int(total.replace(',', '')):.1%}")
