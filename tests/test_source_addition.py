"""Tests of the rule of step seed of kb/load_sources.py for the addition of a source to a built knowledge base: a
kb_domain row whose chain of parent_domain_id ends at the row of --domain is a sub-domain and does not stop the step.
The tests work in a temporary folder with invented domain names."""
from contextlib import closing
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import load_sources  # noqa: E402
import ontology  # noqa: E402

DOMAIN = 'zelvo'


class SeedSubDomainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / 'out'
        self.out.mkdir()
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [])
        self.db = self.tmp / 'kb.sqlite3'
        ontology.open_db(self.db, 'init').close()
        self.seed()

    def seed(self, add_domain=False):
        return load_sources.run(self.out, self.listing, self.db, steps=('seed',), domain=DOMAIN,
                                add_domain=add_domain)

    def add_rows(self, *rows):
        """Insert kb_domain rows (domain_id, parent_domain_id) with no parent, then set each parent."""
        with closing(sqlite3.connect(self.db)) as db, db:
            for domain_id, _ in rows:
                db.execute('INSERT INTO kb_domain(domain_id,label) VALUES(?,?)', (domain_id, domain_id))
            for domain_id, parent in rows:
                db.execute('UPDATE kb_domain SET parent_domain_id=? WHERE domain_id=?', (parent, domain_id))

    def domains(self):
        with closing(sqlite3.connect(self.db)) as db:
            return [row for row in db.execute('SELECT domain_id,parent_domain_id FROM kb_domain ORDER BY 1')]

    def test_second_seed_accepts_a_sub_domain_row_and_its_sub_domain(self):
        self.add_rows(('zelvo-kram', DOMAIN), ('zelvo-kram-tusk', 'zelvo-kram'))
        result = self.seed()
        self.assertEqual(result['seed']['domain'], DOMAIN)
        self.assertEqual(self.domains(), [(DOMAIN, None), ('zelvo-kram', DOMAIN), ('zelvo-kram-tusk', 'zelvo-kram')])

    def test_row_without_parent_and_another_id_stops_the_step(self):
        self.add_rows(('plemix', None))
        with self.assertRaisesRegex(ValueError, '--add-domain'):
            self.seed()
        self.seed(add_domain=True)

    def test_row_whose_parent_chain_ends_at_another_root_stops_the_step(self):
        self.add_rows(('plemix', None), ('plemix-vorn', 'plemix'))
        with self.assertRaisesRegex(ValueError, 'plemix-vorn'):
            self.seed()

    def test_parent_chain_with_a_cycle_stops_the_step_and_ends(self):
        self.add_rows(('krova', 'trisk'), ('trisk', 'krova'))
        with self.assertRaisesRegex(ValueError, '--add-domain'):
            self.seed()

    def test_sub_domains_of_the_domain(self):
        self.add_rows(('zelvo-kram', DOMAIN), ('plemix', None), ('plemix-vorn', 'plemix'), ('krova', 'trisk'),
                      ('trisk', 'krova'))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(load_sources.sub_domains(db, DOMAIN), {'zelvo-kram'})


if __name__ == '__main__':
    unittest.main()
