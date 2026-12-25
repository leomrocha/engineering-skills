"""The exchange file of a merged common database, and a catalogue question without a date. Synthetic records."""
from contextlib import closing
import json
import sqlite3
import sys
import unittest

import test_resources
from test_resources import KB

sys.path.insert(0, str(KB))
import resource_store  # noqa: E402


class Receipt(test_resources.Resources):
    def merged(self):
        """The snapshot v1 with one statement that a merge added, and the receipt of this merge."""
        with closing(sqlite3.connect(self.common)) as db, db:
            before = resource_store.distribution_digest(db)
            db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) SELECT 'fixture alias','en',statement_id,section_id "
                       "FROM source_statement WHERE statement_id='SYNTHETIC-FIELDS'")
            db.execute(resource_store.MERGE_RECEIPT)
            db.execute('INSERT INTO kb_merge_receipt VALUES(?,?,?,?,?,?,?,?)',
                       ('engineering-consolidation-1', 'a', 'b', 'c', None, before, resource_store.distribution_digest(db), None))
        return self.common

    def test_a_merged_database_exports_and_restores_with_its_receipt(self):
        text = self.cli('catalog', self.merged(), 'jsonl', raw=True)
        lines = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([row['fields']['source_sha256'] for row in lines if row['table'] == 'kb_merge_receipt'], ['a'])
        stream, restored = self.folder / 'x.jsonl', self.folder / 'restored.sqlite3'
        stream.write_text(text)
        self.cli('catalog', restored, 'restore', stream, raw=True)
        self.assertEqual(self.cli('catalog', restored, 'jsonl', raw=True), text)

    def test_an_exchange_file_without_the_receipt_line_is_refused(self):
        text = self.cli('catalog', self.merged(), 'jsonl', raw=True)
        stream = self.folder / 'x.jsonl'
        stream.write_text(''.join(line + '\n' for line in text.splitlines() if json.loads(line)['table'] != 'kb_merge_receipt'))
        self.assertIn('differ from reviewed', self.cli('catalog', self.folder / 'restored.sqlite3', 'restore', stream, ok=False))

    def test_a_database_without_a_merge_exports_no_receipt(self):
        self.assertNotIn('kb_merge_receipt', self.cli('catalog', self.common, 'jsonl', raw=True))

    def test_applicability_of_a_question_without_a_date(self):
        with closing(sqlite3.connect(self.base)) as db, db:
            edition, = db.execute("SELECT edition_id FROM citation_path WHERE statement_id='SYNTHETIC-FIELDS'").fetchone()
            columns = [row[1] for row in db.execute('PRAGMA table_info(edition_timing)')]
            values = dict(edition_id=edition, applicable_from='2010-01-01', applicable_until='2015-01-01')
            required = [row[1] for row in db.execute('PRAGMA table_info(edition_timing)') if row[3] and row[1] not in values]
            values.update({name: 'fixture' for name in required})
            names = [name for name in columns if name in values]
            db.execute(f"INSERT INTO edition_timing({','.join(names)}) VALUES({','.join('?' * len(names))})", [values[n] for n in names])

        def find(*args):
            row, = self.cli('catalog', self.base, 'find', 'SYNTHETIC-FIELDS', '--method', 'exact', '--scope', 'fixture', *args)
            return row['applicability'], row.get('applicability_reason')
        self.assertEqual(find(), ('unknown', 'the question names no date; the edition applies from 2010-01-01; '
                                             'the edition applies until 2015-01-01'))
        self.assertEqual([find('--as-of', day) for day in ('2012-01-01', '2009-01-01', '2016-01-01')],
                         [('applicable', None), ('not_applicable', None), ('not_applicable', None)])


for name in [n for n in dir(test_resources.Resources) if n.startswith('test_')]:
    setattr(Receipt, name, None)     # the class takes the fixtures only

if __name__ == '__main__':
    unittest.main()
