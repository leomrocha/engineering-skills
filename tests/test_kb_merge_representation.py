"""Controls for existing tables that cannot preserve simultaneous fact versions."""
from contextlib import closing
import unittest

from test_ontology import AS_OF, facts, new_db
import ontology
import reasoning


class MergeRepresentationTests(unittest.TestCase):
    def test_same_typed_assertion_cannot_be_added_as_an_active_second_fact(self):
        triple = ('ex:x', 'rdf:type', 'ex:Parent')
        with closing(new_db()) as db:
            ontology.load(db, {'facts': facts(('ex:x', 'rdf:type', 'ex:Child'),
                                             ('ex:Child', 'rdfs:subClassOf', 'ex:Parent'))})
            reasoning.reason(db, AS_OF)
            derived = reasoning.stored_fact_id(db, (*triple, 'entity', None, None))
            origin, = db.execute('SELECT origin FROM kb_fact WHERE fact_id=?', (derived,)).fetchone()
            self.assertEqual(origin, 'derived')
            previous = db.execute('SELECT rule_id,version,run_id FROM kb_fact_trace WHERE fact_id=?',
                                  (derived,)).fetchone()
            db.execute('SAVEPOINT materialization')
            db.execute("""INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id)
                          VALUES('independent-input-version',?,?,?,'entity','asserted','psg:TEST-OD101-S4')""",
                       triple)
            self.assertEqual(db.execute('SELECT count(*) FROM current_fact WHERE subject=? AND predicate=? AND object=?',
                                        triple).fetchone()[0], 2)
            with self.assertRaisesRegex(ValueError, 'one stored typed fact'):
                reasoning.stored_fact_id(db, (*triple, 'entity', None, None))
            db.execute('ROLLBACK TO materialization')
            db.execute('RELEASE materialization')
            self.assertEqual(reasoning.stored_fact_id(db, (*triple, 'entity', None, None)), derived)
            self.assertEqual(db.execute('SELECT rule_id,version,run_id FROM kb_fact_trace WHERE fact_id=?',
                                        (derived,)).fetchone(), previous)


class ArchivedMembershipTests(unittest.TestCase):
    def test_archive_map_preserves_shared_key_versions_and_raw_timestamps(self):
        from hashlib import sha256
        from io import BytesIO
        from pathlib import Path
        import sys
        from zipfile import ZipFile

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'kb-identity'))
        from merge_membership import audit_sha, reconcile
        from preflight import json_bytes

        def create_member(archive, group, row):
            content = json_bytes(row) + b'\n'
            path = f'{group}/record.jsonl'
            archive.writestr(path, content)
            return {'member': path, 'table': 'record', 'rows': 1, 'sha256': sha256(content).hexdigest(),
                    'columns': [['key'], ['value'], ['_created_at']], 'primary_key': ['key']}

        wire, out = BytesIO(), BytesIO()
        with ZipFile(wire, 'w') as z:
            base = create_member(z, 'canonical', ['urn:fixture:key', 'ancien', 'time-1'])
            one = create_member(z, 'candidate-one', ['urn:fixture:key', 'nouveau', 'time-1'])
            two = create_member(z, 'candidate-two', ['urn:fixture:key', 'nouveau', 'time-2'])
        groups = {'canonical': {'canonical_bytes_for': 'fixture', 'tables': [base]},
                  'candidate-one': {'tables': [one]}, 'candidate-two': {'tables': [two]}}
        signature = audit_sha(('urn:fixture:key',))[:24], audit_sha(('nouveau',))[:24]
        cases = {(group, 'fixture', 'record'): {signature: ('changed', 'hold-same-key-variant')}
                 for group in ('candidate-one', 'candidate-two')}
        with ZipFile(wire) as z:
            receipt = reconcile(z, groups, cases, out)
        self.assertEqual(receipt['candidate_memberships_resolved'], 2)
        self.assertEqual(receipt['unresolved_memberships'], [])
        self.assertFalse(receipt['canonical_write_ready'])
        import json
        one, two = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(one['current_canonical_raw_sha256'], two['current_canonical_raw_sha256'])
        self.assertNotEqual(one['input_record_version'], two['input_record_version'])
        self.assertIsNone(one['active_destination'])
        self.assertEqual(audit_sha(({'$sqlite_blob_base64': 'AP8='},)), audit_sha(('00ff',)))
