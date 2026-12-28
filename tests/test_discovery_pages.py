"""Verify that the records of one source come page by page from the key of the page before."""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import discovery


class SourcePages(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        path = Path(work.name).resolve() / 'pages.sqlite3'
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript((ROOT / 'kb' / 'discovery.sql').read_text())
            db.execute("INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,discovery_status,text_status,ocr_status,updated_at) "
                       "VALUES('s','e',?,'pdf','ready','complete','not_required','2026-01-01')", ('0' * 64,))
            # Each third record has no page number, and two records share each page number.
            db.executemany("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,locator,content,"
                           "discovery_status,text_status,ocr_status,created_at) VALUES(?,'s','e',?,'pdf',?,?,'text','ready','complete','not_required','2026-01-01')",
                           [(f'd-{n:04}', '0' * 64, None if n % 3 == 0 else n // 2, f'place {n * 7 % 1200:04}') for n in range(1200)])
        self.db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)

    def page(self, limit, offset):
        steps = [0]
        self.db.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 1)
        found = discovery.get_discovery(self.db, 's', record_limit=limit, offset=offset)
        self.db.set_progress_handler(None, 0)
        return [row['discovery_id'] for row in found['records']], steps[0]

    def test_each_page_gives_the_records_of_the_complete_list(self):
        whole = [row[0] for row in self.db.execute('SELECT discovery_id FROM discovery_record ORDER BY page_number,locator,discovery_id')]
        self.assertEqual(self.page(0, 0)[0], whole)
        self.assertEqual(self.page(20, 777)[0], whole[777:797])        # a first call at an offset
        pages = [self.page(20, offset) for offset in range(0, 1220, 20)]
        self.assertEqual([ident for ids, _ in pages for ident in ids], whole)
        self.assertLess(pages[59][1], 2 * pages[0][1])


if __name__ == '__main__':
    unittest.main()
