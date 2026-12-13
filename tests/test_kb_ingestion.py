"""Verify independent source outputs and dates through the existing KB interfaces."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_ontology import AS_OF, new_db
import ingestion
import ontology
from passages import spans
from resource_store import distribution_digest, public_only


class ExtractionIngestionTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = new_db()
        self.addCleanup(self.db.close)
        self.db.execute('BEGIN')
        ingestion.install(self.db, ontology=True)
        self.db.commit()
        self.path = Path(self.directory.name) / 'output.md'
        self.path.write_text('# Review\nKnown section.\n')
        self.digest = sha256(self.path.read_bytes()).hexdigest()
        self.edition, self.section = self.db.execute("""
          SELECT edition_id,section_id FROM document_section WHERE section_id=(
            SELECT section_id FROM src_source_passage WHERE passage_id='psg:TEST-OD101-S3')
        """).fetchone()
        self.output = dict(edition_id=self.edition, text_sha256=self.digest, tool='fixture-render',
                           tool_version='1', arguments='markdown', heading=None,
                           extracted_on=AS_OF, verified_on=AS_OF, span_count=1)
        self.raw_sha = '9' * 64

    def register(self, origin, **changes):
        return ingestion.append_extraction(self.db, origin * 64, self.output | changes, raw_sha256=self.raw_sha)

    def verify(self, run, **kwargs):
        return ontology.verify_extraction(self.db, self.path, fmt='markdown',
                                          ingestion_run=run, on=AS_OF, **kwargs)

    def test_independent_same_output_replay_and_exact_verifier_selection(self):
        with self.db:
            first = self.register('1')
            second = self.register('2')
            self.assertNotEqual(first, second)
            before = self.db.execute('SELECT imported_at FROM src_ingestion_run WHERE run_id=?', (first,)).fetchone()
            self.assertEqual(self.register('1'), first)
            self.assertEqual(self.db.execute('SELECT imported_at FROM src_ingestion_run WHERE run_id=?',
                                             (first,)).fetchone(), before)
            with self.assertRaisesRegex(ValueError, 'origin already'):
                self.register('1', tool_version='changed')
            with self.assertRaisesRegex(ValueError, 'no matching'):
                self.verify(first, edition='another-edition')
            self.assertEqual(self.verify(second, edition=self.edition)['qualification'], 'verified-output')
            self.assertEqual(self.db.execute('SELECT verified_on FROM src_ingestion_run WHERE run_id=?',
                                             (first,)).fetchone(), (None,))
            self.assertEqual(self.db.execute('SELECT raw_sha256,output_sha256 FROM src_ingestion_run WHERE run_id=?',
                                             (second,)).fetchone(), (self.raw_sha, self.digest))

    def passage(self):
        item, = spans(self.path, 'markdown')[1]
        self.db.execute('INSERT INTO src_source_passage(passage_id,section_id,locator,span_sha256) VALUES(?,?,?,?)',
                        ('fixture-passage', self.section, item['locator'], item['span_sha256']))
        return item

    def test_wrong_same_edition_output_and_partial_null_foreign_key(self):
        with self.db:
            selected = self.register('1')
            self.verify(selected, edition=self.edition)
            passage = self.passage()
            marker = passage['locator'], passage['span_sha256']
            other_file = self.path.with_name('different.md')
            other_file.write_text('# Different output\nIndependent content.\n')
            other_digest = sha256(other_file.read_bytes()).hexdigest()
            other = self.register('2', text_sha256=other_digest, arguments='another configuration')
            ontology.verify_extraction(self.db, other_file, 'markdown', self.edition, AS_OF, other)
            with self.assertRaisesRegex(ValueError, 'exact verified output'):
                ingestion.bind_passage(self.db, 'fixture-passage', self.edition, other, self.digest, *marker, self.path)
            with self.assertRaisesRegex(ValueError, 'exact passage span'):
                ingestion.bind_passage(self.db, 'fixture-passage', self.edition, other, other_digest, *marker, other_file)
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute('INSERT INTO src_passage_ingestion VALUES(?,?,?,?,?,?,?)',
                                ('fixture-passage', self.section, self.edition, selected, None, *marker))
            args = ('fixture-passage', self.edition, selected, self.digest, *marker, self.path)
            ingestion.bind_passage(self.db, *args)
            ingestion.bind_passage(self.db, *args)
            self.assertEqual(ingestion.run_shares(self.db, self.edition, selected, self.digest)['span_share'], 1)
            self.assertEqual(ingestion.run_shares(self.db, self.edition, other, other_digest)['span_share'], 0)
            self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_discrepancy_stays_visible_and_legacy_span_default_stays_unchanged(self):
        before = ontology.document_shares(self.db)
        with self.db:
            first = self.register('1')
            second = self.register('2', text_sha256='2' * 64)
            outcome = self.verify(first)
            self.assertEqual(outcome['qualification'], 'conflicting-outputs')
            self.assertEqual(outcome['conflicting_runs'], [second])
            item = self.passage()
            with self.assertRaisesRegex(ValueError, 'conflicting outputs'):
                ingestion.bind_passage(self.db, 'fixture-passage', self.edition, first, self.digest,
                                       item['locator'], item['span_sha256'], self.path)
            self.db.execute("DELETE FROM src_source_passage WHERE passage_id='fixture-passage'")
            self.assertEqual(ontology.document_shares(self.db), before)

    def test_cli_verifies_the_requested_run_and_mcp_reads_exact_passage_evidence(self):
        from mcp_catalog import records

        selected = self.register('1')
        self.verify(selected, edition=self.edition)
        item = self.passage()
        ingestion.bind_passage(self.db, 'fixture-passage', self.edition, selected, self.digest,
                               item['locator'], item['span_sha256'], self.path)
        self.db.row_factory = sqlite3.Row
        hit = records(self.db, 'passage_source', {'id': 'fixture-passage'})
        evidence, = hit['ingestion_outputs']
        self.assertEqual((evidence['run_id'], evidence['output_sha256'], evidence['raw_sha256']),
                         (selected, self.digest, self.raw_sha))
        self.db.commit()
        stdout = StringIO()
        with patch.object(ontology, 'open_db', return_value=self.db), patch('sys.argv', [
            'ontology.py', '--db', ':memory:', 'verify-extraction', str(self.path), '--edition', self.edition,
            '--format', 'markdown', '--on', AS_OF, '--ingestion-run', selected,
        ]), redirect_stdout(stdout):
            ontology.main()
        self.assertEqual(json.loads(stdout.getvalue())['run_id'], selected)

    def test_event_value_and_as_of_validity_are_independent_of_import_time(self):
        from test_ontology import facts

        event = dict(facts(('urn:fixture:event', 'urn:fixture:occurredOn', '1980-04-03'))[0],
                     object_kind='literal', datatype='xsd:date')
        contract = dict(facts(('urn:fixture:contract', 'rdf:type', 'urn:fixture:Agreement'))[0],
                        valid_until='2027-01-01')
        ontology.load(self.db, {'facts': [event, contract]})
        with self.db:
            self.register('1')
            ontology.use_as_of(self.db, '2028-01-01')
            actual = self.db.execute("SELECT object,datatype,valid_until FROM current_fact "
                                     "WHERE predicate='urn:fixture:occurredOn'").fetchone()
            self.assertEqual(actual, ('1980-04-03', 'xsd:date', None))
            self.assertIsNone(self.db.execute("SELECT 1 FROM current_fact "
                                              "WHERE subject='urn:fixture:contract'").fetchone())
            self.assertEqual(self.db.execute("SELECT valid_until FROM kb_fact "
                                             "WHERE subject='urn:fixture:contract'").fetchone(),
                             ('2027-01-01',))

    def test_schema_and_rows_rollback_together(self):
        with closing(new_db()) as db:
            db.execute('BEGIN')
            ingestion.install(db, ontology=True)
            ingestion.append_extraction(db, '1' * 64, self.output)
            db.rollback()
            self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='src_ingestion_run'").fetchone())


class ResourceDateTests(unittest.TestCase):
    def test_observations_preserve_selection_and_project_checksum(self):
        with closing(new_db()) as db:
            import resource_store
            db.executescript((resource_store.ROOT / 'resources.sql').read_text())
            with db:
                db.execute("""INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,content_sha256)
                          VALUES('fixture',1,'protocol','Example','fixture','fixture','TEST-OD101-S3',?)""", ('1'*64,))
                db.execute("INSERT INTO resource_dates(resource_id,revision,reviewed_at,applicable_until) VALUES('fixture',1,?,?)",
                           (AS_OF, '2030-01-01'))
            before = distribution_digest(db)
            db.execute('BEGIN')
            ingestion.install(db, resources=True)
            key = ingestion.append_date_observation(db, 'fixture', 1, '3'*64, 'reviewed_at', '2026-12-12')
            self.assertEqual(ingestion.append_date_observation(db, 'fixture', 1, '3'*64,
                                                               'reviewed_at', '2026-12-12'), key)
            public_only(db)
            self.assertEqual(distribution_digest(db), before)
            self.assertEqual(db.execute("SELECT reviewed_at,applicable_until FROM resource_dates "
                                        "WHERE resource_id='fixture'").fetchone(), (AS_OF, '2030-01-01'))
            db.rollback()
