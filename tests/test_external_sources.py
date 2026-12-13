"""Exercise provider readers through regular MCP and live response parsing offline."""
import bz2
import json
from pathlib import Path
import tempfile
import unittest

from test_mcp_catalog import client
from external_sources import dbpedia_page, wikipedia_page


class ExternalSources(unittest.TestCase):
    def test_local_providers_in_stdio(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            control = project / '.engineering-skills'
            control.mkdir()
            providers = {
                name: dict(path=filename, edition='fixture edition', source_url='https://example.org/fixture',
                           attribution='Fixture publisher')
                for name, filename in [('dbpedia', 'terms.nt.bz2'), ('wikipedia', 'pages.xml')]
            }
            (control / 'data.json').write_text(json.dumps({'providers': providers}))
            triple = b'<https://example.org/Beam> <https://example.org/name> "Beam"@en .\n'
            (project / 'terms.nt.bz2').write_bytes(bz2.compress(triple))
            (project / 'pages.xml').write_text(
                '<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">'
                '<page><title>Beam</title><id>1</id><revision><id>2</id><text>Member</text></revision>'
                '<revision><id>3</id><text deleted="deleted" /></revision></page></mediawiki>'
            )
            with client('mcp', '--data-root', project) as send:
                def call(name, **arguments):
                    reply = send('tools/call', dict(name=name, arguments=arguments))
                    self.assertFalse(reply['isError'], reply)
                    return reply['structuredContent']['result']

                self.assertEqual({item['kb'] for item in call('list_kbs')} & providers.keys(), providers.keys())
                reply = call('search_kbs', sources=['dbpedia', 'wikipedia'], term='beam')
                self.assertEqual(reply['outcome'], 'complete')
                self.assertEqual([s['outbound_attempts'] for s in reply['sources']], [0, 0])
                self.assertEqual([r['edition'] for r in reply['matches']], ['fixture edition'] * 2)
                self.assertEqual(reply['matches'][0]['record']['object'], '"Beam"@en')
                self.assertEqual(reply['matches'][1]['record']['revision_id'], '2')
                reply = call('search_kbs', sources=['wikipedia'], term='none')
                self.assertEqual(reply['sources'][0]['edition'], 'fixture edition')
                self.assertEqual(reply['sources'][0]['outcome'], 'complete_no_match')
                (project / 'terms.nt.bz2').write_bytes(bz2.compress(b'invalid ntriples'))
                reply = call('search_kbs', sources=['dbpedia', 'wikipedia'], term='beam')
                self.assertEqual(reply['sources'][0]['outcome'], 'unavailable')
                self.assertEqual(reply['sources'][0]['outbound_attempts'], 0)
                self.assertEqual(reply['matches'][0]['kb'], 'wikipedia')

    def test_wikipedia_continues_after_batchcomplete_and_reports_api_errors(self):
        cursor = {'sroffset': 10, 'continue': '-||'}
        rows, next_cursor, error = wikipedia_page(
            {'batchcomplete': True, 'continue': cursor, 'query': {'search': [{'pageid': 7}]}}
        )
        self.assertEqual((rows, next_cursor, error), ([{'pageid': 7}], cursor, None))
        self.assertEqual(wikipedia_page({'error': {'code': 'maxlag'}}), ([], None, 'maxlag'))

    def test_dbpedia_retains_rows_under_both_partial_indicators(self):
        rows = [{'iri': {'type': 'uri', 'value': 'https://example.org/result'}}]
        payload = {'results': {'bindings': rows}}
        for headers in [{'X-SPARQL-MaxRows': '10000'}, {'X-SQL-State': 'S1TAT'}, {}]:
            with self.subTest(headers=headers):
                self.assertEqual(dbpedia_page(payload, headers), (rows, 'incomplete' if headers else 'complete'))
