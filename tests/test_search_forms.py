"""One search for a request with page_size and for a request without it: counts, filters, time limits and reply sizes.

Every row is invented.
"""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(Path(__file__).resolve().parent)]
import catalog_search
import search_index
from external_sources import query_edition
from mcp_catalog import CATALOG_TOOLS, catalog_dispatch, open_catalog
from resource_mcp import validate_arguments
from settings import count_limit
from test_word_rules import Case as Rows, TOOLS, page, statement

MEDIA = ("INSERT INTO media_reference(media_reference_id,provider,record_id,canonical_uri,media_type,mime_type,title,language,"
         "observed_at,passage_id) VALUES(?,'fixture',?,?,?,'image/png',?,?,'2026-01-01','p')")


def media(db, ident, title, kind='drawing', language='en'):
    db.execute(MEDIA, (ident, ident, 'urn:media:' + ident, kind, title, language))


def names(reply):
    return [(row['kind'], row['id']) for row in reply['matches']]


class Case(Rows):
    def call(self, alias, term, **args):
        """The call gives no page_size of its own."""
        args = dict(dict(term=term, sources=[alias]), **args)
        validate_arguments('search_kbs', args, CATALOG_TOOLS)
        return self.dispatch(self.databases, 'search_kbs', args)


class Forms(Case):
    def test_a_request_without_page_size_reads_the_pages(self):
        self.fill((statement, 's', 'A pump'), (page, 'd', 'zirconium stands on a page only', 1))
        for alias in ('indexed', 'scanned'):
            reply = self.call(alias, 'zirconium')
            self.assertEqual((names(reply), reply['sources'][0]['outcome'], reply['page']['total']),
                             ([('discovery', 'd')], 'complete_with_results', 1))

    def test_each_reply_names_the_total_and_the_way_to_the_rest(self):
        self.fill(*[(statement, f's{number:04}', f'pump number{number}') for number in range(1200)])
        first = self.call('indexed', 'pump')
        self.assertEqual((len(first['matches']), first['page']['total'], first['page']['next_offset'], first['page']['has_more']),
                         (1000, 1200, 1000, True))
        self.assertEqual(first['query']['page_size'], 1000)
        # The query of the reply with the offset and the snapshot gives the rest.
        rest = self.dispatch(self.databases, 'search_kbs', dict(first['query'], offset=1000, snapshot=first['page']['snapshot']))
        self.assertEqual((len(rest['matches']), rest['page']['next_offset'], rest['page']['order']), (200, None, 'checked'))
        self.assertEqual(len(set(names(first) + names(rest))), 1200)
        whole = self.call('indexed', 'pump', page_size=0)
        self.assertEqual((len(whole['matches']), whole['page']['total'], whole['page']['has_more']), (1200, 1200, False))
        compact = self.call('indexed', 'pump', detail='references', reply_bytes=0)
        self.assertEqual((len(compact['matches']), compact['page']['total'], compact['page']['next_offset']), (100, 1200, 100))
        blind = self.call('indexed', 'pump', offset=1000)
        self.assertEqual((len(blind['matches']), blind['page']['order']), (200, 'not checked'))
        self.assertIn('no snapshot', blind['page']['order_reason'])
        self.assertEqual(names(self.call('indexed', 'pump', detail='references', page_size=5, offset=5)), names(first)[5:10])

    def test_each_argument_has_the_same_effect_in_both_forms(self):
        notes = json.dumps({'schema_version': 1, 'unit': 'mm', 'quantities': [{'name': 'width', 'value': 30, 'unit': 'mm'}]})
        fact = ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id,annotations) "
                "VALUES(?,'part','hasLabel',?,'literal','en','asserted','p',?)")
        self.fill((statement, 'en', 'pump alpha', 'en'), (statement, 'fr', 'pump beta', 'fr'), (statement, 'x', 'pomp'),
                  (page, 'd1', 'pump page', 1, 'en'), (page, 'd2', 'pump sheet', 2, 'fr'),
                  ("UPDATE discovery_record SET discovery_status='partial',text_status='native_text_verified' "
                   "WHERE discovery_id='d2'",),
                  (media, 'm1', 'pump drawing'), (media, 'm2', 'pump photo', 'image'),
                  (fact, 'f1', 'pump width', notes), (fact, 'f2', 'pump length', None),
                  ("INSERT INTO subject(subject_id,name) VALUES('q','Hydraulics')",),
                  ("INSERT INTO statement_subject(statement_id,subject_id) VALUES('en','q')",))
        plain = names(self.call('indexed', 'pump'))
        self.assertEqual(len(plain), 8)
        for argument, value in dict(kind='fact', kinds=['discovery'], language='fr', subject='Hydraulics', media_types=['image'],
                                    annotation_filters={'unit': 'mm'}, source_id='other', edition_id='other',
                                    source_kind='text', discovery_status='partial', text_status='extracted_text',
                                    mode='exact').items():
            with self.subTest(argument=argument):
                replies = [self.call('indexed', 'pump', **{argument: value}, **form) for form in ({}, dict(page_size=100))]
                self.assertEqual(names(replies[0]), names(replies[1]))
                self.assertLess(len(replies[0]['matches']), len(plain))
        for mode in ('phrase', 'prefix', 'substring', 'wildcard', 'typo'):
            with self.subTest(mode=mode):
                replies = [self.call('indexed', 'pump', mode=mode, **form) for form in ({}, dict(page_size=100))]
                self.assertEqual(names(replies[0]), names(replies[1]))
                self.assertTrue(replies[0]['matches'])
        self.assertIn(('statement', 'x'), names(self.call('indexed', 'pmop', mode='typo')))
        state = self.call('indexed', 'pump', subject='Hydraulics')['sources'][0]
        self.assertIn('page records hold no subject', state['reason'])

    def test_the_media_records_count_in_the_state(self):
        self.fill(*[(media, f'm{number:02}', f'pump drawing {number}') for number in range(45)])
        reply = self.call('indexed', 'pump')
        self.assertEqual((len(reply['matches']), reply['sources'][0]['match_count'], reply['page']['total'],
                          reply['sources'][0]['outcome']), (45, 45, 45, 'complete_with_results'))

    def test_the_size_of_a_compact_reply_is_a_choice(self):
        self.fill(*[(statement, f's{number:03}', 'pump ' + 'text ' * 50) for number in range(600)])
        whole = self.call('indexed', 'pump', detail='references', page_size=0, reply_bytes=0)
        self.assertEqual((len(whole['matches']), whole['page']['has_more']), (600, False))
        cut = self.call('indexed', 'pump', detail='references', page_size=500, reply_bytes=16384)
        self.assertLess(len(cut['matches']), 40)
        self.assertEqual((cut['page']['total'], cut['page']['next_offset']), (600, len(cut['matches'])))
        for value in (-1, True):
            with self.assertRaises(ValueError):
                self.dispatch(self.databases, 'search_kbs', dict(term='pump', sources=['indexed'], reply_bytes=value))

    def test_more_than_eight_sources_give_one_state_for_each(self):
        self.fill((statement, 's', 'pump'))
        sources = ['indexed', *(f'absent{number}' for number in range(11))]
        reply = self.call('indexed', 'pump', sources=sources, detail='references')
        self.assertEqual([row['kb'] for row in reply['sources']], sources)
        self.assertEqual(names(reply), [('statement', 's')])

    def test_a_compact_reply_gives_the_reason(self):
        self.fill((statement, 's', 'pump'), (page, 'd', 'pump', 1))
        for term, args in (('pmup', dict(mode='typo')), ('???', {})):
            full, compact = (self.call('indexed', term, detail=detail, **args)['sources'][0] for detail in ('full', 'references'))
            self.assertEqual(full['outcome'], 'incomplete')
            self.assertTrue(full['reason'])
            self.assertEqual(compact['reason'], full['reason'])

    def test_a_source_without_an_index_gives_the_reason_too(self):
        self.fill((statement, 's', 'pump'), (page, 'd', 'pump', 1))
        for term, args, cause in (('???', {}, 'query must be plain text'), ('pump', dict(mode='typo'), 'discovery search accepts'),
                                  ('pump', dict(subject='x'), 'page records hold no subject'),
                                  ('pump', dict(mode='hybrid'), 'vector search is OFF')):
            state, = self.call('scanned', term, detail='references', **args)['sources']
            self.assertEqual(state['outcome'], 'incomplete')
            self.assertTrue(state['reason'].startswith(cause), state['reason'])
            self.assertIn('search index is missing', state['reason'])
        state, = self.call('scanned', 'pump', detail='references')['sources']
        self.assertEqual((state['outcome'], state['reason']),
                         ('complete_with_results', 'search index is missing; bounded read-only fallback used'))

    def test_a_compact_page_of_rules_gives_the_dates_of_its_rules(self):
        rule = ("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id,valid_until) "
                "VALUES(?,1,'case',?,'act','p',?)")
        self.fill(*[(rule, f'case-{number:04}', f'A team tests part {number}', '2021-01-01' if number else None) for number in range(1000)])
        for size in (700, 0):
            seen, args = [], {}
            while True:
                reply = self.call('indexed', 'tests', kinds=['rule'], detail='references', page_size=size, **args)
                shown = [row['id'] for row in reply['matches']]
                self.assertTrue(shown)
                self.assertEqual([row['id'] for row in reply['dated']], [name for name in shown if name != 'case-0000'])
                self.assertIn(f"of the {len(shown)} records of this reply", reply['dated_text'])
                seen += shown
                if not reply['page']['has_more']:
                    break
                args = dict(offset=reply['page']['next_offset'], snapshot=reply['page']['snapshot'])
            self.assertEqual((len(seen), len(set(seen))), (1000, 1000))

    def test_a_count_limit(self):
        self.assertEqual([count_limit(value, 7) for value in (None, 0, 5)], [7, None, 5])
        for value in (-1, True, 2.5, '3'):
            with self.assertRaisesRegex(ValueError, '0 for no limit'):
                count_limit(value, 7)


class TimeLimits(Case):
    def slow(self, seconds):
        """A scan that finds one record, then waits. It ends at its deadline."""
        real = search_index.bounded_fallback

        def scan(db, alias, args, deadline, cap=None):
            end = time.monotonic() + seconds
            while time.monotonic() < min(end, deadline):
                time.sleep(.01)
            rows, state = real(db, alias, args, float('inf'), cap)
            if time.monotonic() >= deadline:
                state.update(outcome='incomplete', reason='search deadline reached')
            return rows, state
        return patch.object(search_index, 'bounded_fallback', scan)

    def test_a_slow_named_source_leaves_the_others_complete(self):
        self.fill((statement, 's', 'pump'))
        with self.slow(20), patch.object(catalog_search, 'SOURCE_SECONDS', .2):
            start = time.monotonic()
            reply = self.call('', 'pump', sources=['scanned', 'indexed'], page_size=10)
            self.assertLess(time.monotonic() - start, 10)
        states = {row['kb']: row for row in reply['sources']}
        self.assertEqual((states['scanned']['outcome'], states['indexed']['outcome']), ('incomplete', 'complete_with_results'))
        self.assertIn('after 1 matches', states['scanned']['action'])
        self.assertIn('sources ["scanned"] and time_limit 0', states['scanned']['action'])
        self.assertEqual(states['scanned']['fallback_reason'], 'search deadline reached')

    def test_time_limit_0_reads_the_complete_source(self):
        self.fill((statement, 's', 'pump'))
        with self.slow(1), patch.object(catalog_search, 'SEARCH_SECONDS', .1):
            self.assertEqual(self.call('scanned', 'pump', page_size=5)['outcome'], 'incomplete')
            self.assertEqual(self.call('scanned', 'pump', time_limit=.1)['outcome'], 'incomplete')
            self.assertEqual(self.call('scanned', 'pump')['outcome'], 'complete')       # a source list without page_size
            self.assertEqual(self.call('scanned', 'pumps', page_size=5, time_limit=0)['outcome'], 'complete')
        for value in (-1, float('nan'), float('inf'), True):
            with self.assertRaises(ValueError):
                self.dispatch(self.databases, 'search_kbs', dict(term='pump', sources=['indexed'], time_limit=value))

    def test_the_records_of_the_page_have_their_own_time(self):
        self.fill((statement, 's', 'pump'))
        with self.slow(20):
            reply = self.call('scanned', 'pump', page_size=5, time_limit=.3)
        self.assertEqual(names(reply), [('statement', 's')])
        self.assertNotIn('gaps', reply)


class Providers(Case):
    def edition(self, pages=3):
        path = self.root / 'pages.xml'
        path.write_text('<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">' + ''.join(
            f'<page><title>Pump {number}</title><id>{number}</id><revision><id>{number}</id><text>pump</text></revision></page>'
            for number in range(pages)) + '</mediawiki>')
        return dict(path=path, edition='fixture', source_url='https://example.invalid/', attribution='fixture')

    def test_the_records_of_an_edition_follow_and_count(self):
        self.fill((statement, 's', 'pump'))
        self.dispatch = catalog_dispatch({'indexed': {'tools': TOOLS}}, None, providers=dict(wikipedia=self.edition()))
        reply = self.call('', 'pump', sources=['indexed', 'wikipedia'], page_size=2)
        self.assertEqual([row['kb'] for row in reply['matches']], ['indexed', 'wikipedia'])
        self.assertEqual((reply['page']['total'], reply['page']['next_offset']), (4, 2))
        rest = self.call('', 'pump', sources=['indexed', 'wikipedia'], page_size=2, offset=2, snapshot=reply['page']['snapshot'])
        self.assertEqual((len(rest['matches']), rest['page']['has_more']), (2, False))
        self.assertEqual(self.dispatch(self.databases, 'search_kbs', dict(term='pump'))['page']['total'], 4)
        paged = self.dispatch(self.databases, 'search_kbs', dict(term='pump', page_size=5))
        self.assertEqual((paged['page']['total'], [row['kb'] for row in paged['skipped']]), (1, ['wikipedia']))
        self.assertIn('sources names a provider', paged['skipped'][0]['reason'])

    def test_a_local_edition_names_the_filters_without_an_effect(self):
        item = dict(edition='e', source_url='https://fixture.invalid', attribution='a', path=Path('x'))
        found = dict(kb='wikipedia', queried=True, outcome='complete_with_results', match_count=1, edition='e'), [dict(title='Pump')]
        for args, ignored in (({}, None), (dict(mode='auto'), None), (dict(kinds=['fact'], language='fr'), ['kinds', 'language']),
                              (dict(vector_models=['all']), ['vector_models'])):
            with patch.object(catalog_search, 'query_edition', return_value=(dict(found[0]), found[1])):
                state, rows = catalog_search.provider_matches('wikipedia', item, dict(args, term='pump'), None, lambda: False)
            self.assertEqual((len(rows), state.get('filters_not_applied')), (1, ignored))
            self.assertEqual('its matches ignore ' + ', '.join(ignored or ()) in state.get('reason', ''), bool(ignored))

    def test_the_time_limit_stops_the_read_of_an_edition(self):
        item = self.edition(20000)
        checks = iter([None] * 50)
        state, rows = query_edition('wikipedia', item, 'pump', lambda: next(checks, 'search deadline reached'))
        self.assertEqual((state['outcome'], state['reason'], state['read_units'], len(rows)),
                         ('incomplete', 'search deadline reached', 50, 50))
        self.dispatch = catalog_dispatch({}, None, providers=dict(wikipedia=item))
        reply = self.call('', 'pump', sources=['wikipedia'], time_limit=.05)
        state = reply['sources'][0]
        self.assertLess(state['read_units'], 20000)
        self.assertEqual(len(reply['matches']), min(1000, state['match_count']))
        self.assertIn('sources ["wikipedia"] and time_limit 0', state['action'])
        self.assertEqual(self.call('', 'pump', sources=['wikipedia'], time_limit=0)['page']['total'], 20000)
        triples = self.root / 'terms.nt'
        triples.write_text(''.join(f'<https://example.org/{number}> <https://example.org/name> "pump" .\n' for number in range(90)))
        checks = iter([None] * 7)
        state, rows = query_edition('dbpedia', dict(item, path=triples), 'pump', lambda: next(checks, 'search cancelled'))
        self.assertEqual((state['outcome'], state['reason'], state['read_units'], len(rows)), ('incomplete', 'search cancelled', 7, 7))


class Inventory(unittest.TestCase):
    def test_each_unavailable_source_gives_its_cause(self):
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder).resolve()
            paths = {name: root / f'{name}.sqlite3' for name in ('gone', 'locked', 'cut', 'other', 'good')}
            for name in ('locked', 'cut', 'other', 'good'):
                with closing(sqlite3.connect(paths[name])) as db:
                    if name == 'other':
                        db.execute('CREATE TABLE anything(x)')
                    else:
                        for schema in ('schema.sql', 'ontology.sql'):
                            db.executescript((ROOT / 'kb' / schema).read_text())
                        db.executemany("INSERT INTO subject(subject_id,name) VALUES(?,?)",
                                       [(str(number), 'Subject ' * 20) for number in range(400)])
                    db.commit()
            content = paths['cut'].read_bytes()
            paths['cut'].write_bytes(content[:4096] + b'x' * 4096 + content[8192:len(content) // 2])
            writer = stack.enter_context(closing(sqlite3.connect(paths['locked'], isolation_level=None)))
            writer.execute('BEGIN EXCLUSIVE')
            config = root / 'config.json'
            config.write_text(json.dumps({name: str(path) for name, path in paths.items()}))
            catalog, databases = open_catalog(config, stack)
            rows = catalog_dispatch(catalog, None)(databases, 'list_kbs', dict(detail='references', aliases=[*paths, 'absent']))
        rows = {row['kb']: row for row in rows['aliases']}
        self.assertEqual((rows['good']['availability'], 'reason' in rows['good']), ('available', False))
        self.assertEqual({name: row['action'].split(' ')[0] for name, row in rows.items() if 'action' in row},
                         dict(gone='restore', locked='repeat', cut='restore', other='load', absent='check'), rows)
        self.assertEqual(len({row['reason'] for name, row in rows.items() if name != 'good'}), 5)
        self.assertNotIn(folder, json.dumps(rows))


if __name__ == '__main__':
    unittest.main()
