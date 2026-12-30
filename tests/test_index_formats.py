"""The compact format of the search index gives the matches, the order and the scores of the full format."""
import random
import sqlite3
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import test_search_refresh
from test_search_refresh import NEW, search_index

MODES = ('auto', 'exact', 'phrase', 'prefix', 'substring', 'wildcard', 'typo', 'question')
TEXTS = ('steel-bearing/number7 (roller) 12,5 mm', 'Stra\u00dfe caf\u00e9 \u03a9 na\u00efve co\u00f6perate', '\u8f74\u627f\u8f7d\u8377\u8ba1\u7b97\u65b9\u6cd5 ISO 281',
         '\u8ef8\u53d7\u306e\u5bff\u547d\u3092\u8a08\u7b97\u3059\u308b', '\u0e40\u0e1e\u0e25\u0e32\u0e40\u0e2b\u0e25\u0e47\u0e01', 'a "quoted" word, x_y_z and 50%', 'steel steel steel steel',
         '\u0909\u092a\u0915\u0930\u0923 \u0915\u0940 \u091c\u093e\u0901\u091a')


class Formats(unittest.TestCase):
    setUp, write = test_search_refresh.Refresh.setUp, test_search_refresh.Refresh.write
    FORMAT = 'full'

    def answers(self, format, questions):
        """The matches of each question, in their order, with their scores and fields."""
        found = {}
        path = {'full': self.index, 'compact': self.root / 'compact.sqlite3'}[format]
        with patch.object(search_index, '_cache_path', lambda _: path), closing(sqlite3.connect(self.path)) as source:
            for mode, term, more in questions:
                hits, state = search_index.match_keys(source, 'kb', dict(term=term, mode=mode, **more), changes=True)
                # A request without a usable word gives 'stale' in an older index of both formats.
                self.assertIn(state['index'], ('ready', 'stale', 'stale-with-changes'), (mode, term, state))
                fields = hits.fields(source, hits.rows)
                # The last digit of a computed bm25 can differ from SQLite.
                found[mode, term, repr(more)] = state['index'], [(*row[2:5], float(f'{row[5]:.12g}'), fields[row[2:5]]) for row in hits.rows]
        return found

    def questions(self):
        texts = [*TEXTS, 'steel bearing number12', 'Statement about a bearing', 'palier', 'Lager', 'f-007', 's-1', 'part', 'bearing part']
        terms = {*texts, *(word for text in texts for word in text.split()), 'bearng', 'numbr12', '---', ') 1', 'zzz', 'l b', '%', '_y_'}
        chance = random.Random(7)
        for text in texts:
            terms.update(text[at:at + size] for size in (2, 3, 4, 6, 9) for at in [chance.randrange(len(text))])
        result = [(mode, term, {}) for mode in MODES for term in sorted(terms) if term.strip()]
        result += [(mode, term, dict(kinds=['fact'])) for mode in MODES for term in ('bearing', 'steel', 'part')]
        return result + [('wildcard', term, {}) for term in ('*ear*g', 'st?el', '*r-b*', 'num*7', '*\u627f*', 'st*')]

    def same(self):
        questions = self.questions()
        full, compact = self.answers('full', questions), self.answers('compact', questions)
        for question in full:
            self.assertEqual(compact[question], full[question], question)
        for mode in MODES:
            self.assertGreater(sum(bool(rows) for (used, *_), (_, rows) in full.items() if used == mode), 3, mode)

    def test_both_formats_give_the_same_answers(self):
        self.write(*((f"INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id,_last_updated_at) "
                      "VALUES(?,'part','hasNote',?,'literal','asserted','p-1',?)", (f'g-{n}', text, NEW)) for n, text in enumerate(TEXTS)))
        search_index.build_index(self.path, self.index)
        search_index.build_index(self.path, self.root / 'compact.sqlite3', 'compact')
        self.same()
        # An older index of each format answers together with the changed records.
        self.write("UPDATE kb_fact SET object='steel gasket number12',_last_updated_at='2026-03-01T00:00:00.123456Z' WHERE fact_id='f-007'",
                   "UPDATE kb_lexical_form SET written_form='bearing part',_last_updated_at='2026-03-01T00:00:00.123456Z' "
                   "WHERE form_id=(SELECT min(form_id) FROM kb_lexical_form)",
                   "DELETE FROM kb_fact WHERE fact_id='g-0'")
        self.same()
        # A refresh keeps the format.
        for path, format in ((self.index, 'full'), (self.root / 'compact.sqlite3', 'compact')):
            self.assertEqual(search_index.build_index(self.path, path)['format'], format)
        self.same()

    def test_the_readers_of_the_names_and_of_the_word_counts_take_both_formats(self):
        import catalog_search
        import search_recovery
        found = []
        for format in ('full', 'compact'):
            search_index.build_index(self.path, None, format)
            with closing(sqlite3.connect(self.path)) as source:
                name = source.execute('SELECT f.written_form FROM kb_lexical_form f JOIN kb_meaning_form USING(form_id) JOIN kb_meaning m '
                                      'USING(meaning_id) JOIN kb_fact k ON k.subject=m.entity_id LIMIT 1').fetchone()[0]
                named = catalog_search.named_records(source, name)
            found.append((named, list(search_recovery.indexed_records({'kb': self.path}, ['bearing']))))
        self.assertTrue(any(kind == 'fact' for kind, *_ in found[0][0]))
        self.assertGreater(found[0][1][0][1][0], 0)
        self.assertEqual(*found)

    def test_a_new_file_has_the_full_format_and_the_argument_changes_it(self):
        def version():
            with closing(sqlite3.connect(self.index)) as db:
                tables = {row[0] for row in db.execute('SELECT name FROM sqlite_schema')}
                used = db.execute("SELECT value FROM search_state WHERE key='version'").fetchone()[0]
                return used, 'search_tri' in tables, 'search_parts' in tables
        self.assertEqual(version(), (search_index.INDEX_VERSION, True, False))
        self.assertEqual(search_index.build_index(self.path, self.index)['status'], 'current')
        with patch.object(search_index, '_store_names', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            search_index.build_index(self.path, self.index, 'compact')
        self.assertEqual(version(), (search_index.INDEX_VERSION, True, False))
        result = search_index.build_index(self.path, self.index, 'compact')
        self.assertEqual((result['index'], result['format'], result['read']), (str(self.index), 'compact', 'every document'))
        self.assertEqual(version(), (search_index.FORMATS['compact'], False, True))
        self.assertEqual(search_index.build_index(self.path, self.index)['status'], 'current')
        search_index.build_index(self.path, self.index, 'full')
        self.assertEqual(version(), (search_index.INDEX_VERSION, True, False))
        self.assertEqual({path.name for path in Path(self.root).glob('index*')}, {'index.sqlite3', 'index.sqlite3.lock'})
        with self.assertRaises(ValueError):
            search_index.build_index(self.path, self.index, 'other')

    def test_two_builds_change_the_format_one_after_the_other(self):
        started, go, results, real = threading.Event(), threading.Event(), [], search_index._index_rows

        def slow(*args, **more):
            started.set()
            go.wait(20)
            return real(*args, **more)

        def build():
            try:
                results.append(search_index.build_index(self.path, self.index, 'compact')['status'])
            except Exception as error:
                results.append(repr(error))

        def version():
            with closing(sqlite3.connect(self.index.as_uri() + '?mode=ro', uri=True, timeout=0)) as db:
                return db.execute("SELECT value FROM search_state WHERE key='version'").fetchone()[0], \
                    db.execute('SELECT count(*) FROM search_meta').fetchone()[0] > 0
        with patch.object(search_index, '_index_rows', slow):
            first, second = threading.Thread(target=build), threading.Thread(target=build)
            first.start()
            self.assertTrue(started.wait(20))
            second.start()
            second.join(.3)
            self.assertEqual((version(), second.is_alive()), ((search_index.INDEX_VERSION, True), True))
            go.set()
            while first.is_alive() or second.is_alive():
                self.assertIn(version(), ((search_index.INDEX_VERSION, True), (search_index.FORMATS['compact'], True)))
            first.join()
            second.join()
        self.assertEqual(results, ['ready', 'current'])


if __name__ == '__main__':
    unittest.main()
