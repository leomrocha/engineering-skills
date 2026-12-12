"""Test only synthetic proposed reference and rule rewrites."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/kb-identity"), str(ROOT / "kb")]

from preflight import identifiers, json_bytes, read_rules, record_id  # noqa: E402
from owl2rl import transitive_sql  # noqa: E402
from reasoning import compile_pattern, fact_id  # noqa: E402
from remap_review import declared_links, qualify, rewrite_rule_pattern, rewrite_target  # noqa: E402


class ReferenceRemapTest(unittest.TestCase):
    def test_composite_parent_tuple_order_and_implicit_columns(self):
        metadata = [[0, 1, "resource_revision", "target_revision", None],
                    [0, 0, "resource_revision", "target_id", None]]
        tables = {"resource_revision": {"primary_key": ["resource_id", "revision"]}}
        link, = declared_links(metadata, tables)
        self.assertEqual(link.source, ("target_id", "target_revision"))
        self.assertEqual(link.key, ("resource_id", "revision"))

    def test_ambiguous_or_missing_pair_does_not_produce_a_destination(self):
        h = ("typed", "version-one", "reviewable")
        index = {("pump", 1): {h, ("typed", "version-two", "reviewable")}}
        self.assertEqual(rewrite_target(index, ("pump", 1), {}), ("unresolved-ambiguous-target", None))
        self.assertEqual(rewrite_target(index, ("pump", 2), {}), ("unresolved-missing-target", None))
        self.assertEqual(rewrite_target(index, ("pump", None), {}), ("optional-null", None))
        with self.assertRaisesRegex(ValueError, "exact target version"):
            rewrite_target({("pump", 1): {h}}, ("pump", 1), {"version-one": "different-identity"})

    def test_edges_contain_rewritten_ids_for_exact_resource_revision(self):
        def archive_table(archive, name, columns, primary, values):
            raw = b"".join(json_bytes(row) + b"\n" for row in values)
            member = f"{name}.jsonl"
            archive.writestr(member, raw)
            return {"table": name, "columns": [[column] for column in columns],
                    "primary_key": list(primary), "member": member, "rows": len(values),
                    "sha256": hashlib.sha256(raw).hexdigest()}

        with TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.zip"
            with ZipFile(path, "w") as archive:
                parent = archive_table(archive, "resource_revision", ("resource_id", "revision", "kind"),
                                       ("resource_id", "revision"),
                                       [("pump", 1, "procedure"), ("pump", 2, "procedure")])
                child = archive_table(archive, "resource_link",
                                      ("resource_id", "revision", "relation", "target_id", "target_revision"),
                                      ("resource_id", "revision", "relation", "target_id", "target_revision"),
                                      [("pump", 1, "review", "pump", 2)])
            schema = {"resource_revision": {"foreign_keys": []}, "resource_link": {"foreign_keys": [
                [0, 1, "resource_revision", "target_revision", None],
                [0, 0, "resource_revision", "target_id", None],
            ]}}
            entry = {"target": "engineering-resources", "tables": [parent, child],
                     "file_sha256": "fixture", "rows": 3}
            with ZipFile(path) as archive:
                result = qualify(archive, "fixture", entry, schema, read_rules(), {})
            edge = result["edge_examples"]["projected"]
            identity, raw = identifiers("engineering-resources", "resource-version", ("pump", 2, "procedure"),
                                        json_bytes(("pump", 2, "procedure")) + b"\n")
            self.assertEqual(edge[7], (identity, record_id(identity, raw)))
            self.assertEqual(edge[2], ("target_id", "target_revision"))
            self.assertNotIn("pump", json_bytes(edge).decode())
            self.assertEqual(result["reference_slots"], [["resource_link", "projected", 1]])

    def test_actual_rule_compiler_preserves_literal_and_moves_local_resource(self):
        prior = "local:pump"
        proposed = "new:scoped-pump"
        pattern = {
            "body": [["?part", "check:hasAsset", prior], ["?part", "check:label", prior, "literal"]],
            "head": [prior, "check:inspect", "?part"],
        }
        revised = rewrite_rule_pattern(pattern, {prior: proposed})
        self.assertEqual(pattern["body"][0][2], prior)
        self.assertEqual(revised["body"][0][2], proposed)
        self.assertEqual(revised["body"][1][2], prior)

        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE active_fact(fact_id, subject, predicate, object, object_kind, datatype, language)")
            db.executemany("INSERT INTO active_fact VALUES (?,?,?,?,?,?,?)", [
                ("one", "part:1", "check:hasAsset", prior, "entity", None, None),
                ("two", "part:1", "check:label", prior, "literal", None, "en"),
                ("three", "part:2", "check:hasAsset", prior, "entity", None, None),
                ("four", "part:2", "check:label", prior, "entity", None, None),
            ])
            original, = db.execute(compile_pattern(**pattern))
            db.execute("UPDATE active_fact SET object=? WHERE object=? AND object_kind='entity'", (proposed, prior))
            self.assertEqual(db.execute(compile_pattern(**pattern)).fetchall(), [])
            translated, = db.execute(compile_pattern(**revised))
            self.assertEqual(translated, (proposed, *original[1:]))
            self.assertEqual(original[2], "part:1")
        with self.assertRaisesRegex(ValueError, "filter operand"):
            rewrite_rule_pattern({**pattern, "filters": [["?part", "=", prior]]}, {prior: proposed})

    def test_computed_premises_keep_legacy_ids_after_storage_id_change(self):
        predicate = "test:reaches"
        pairs = [("test:a", "test:b"), ("test:b", "test:c")]
        facts = [(fact_id(s, predicate, o), s, predicate, o, "entity") for s, o in pairs]
        old_ids = {row[0] for row in facts}
        proposed = {
            row[0]: record_id(*identifiers("engineering", "typed-assertion", row[1:], json_bytes(row)))
            for row in facts
        }
        with closing(sqlite3.connect(":memory:")) as db:
            db.create_function("fact_id", 4, fact_id)
            db.execute("CREATE TABLE active_fact(fact_id, subject, predicate, object, object_kind)")
            db.executemany("INSERT INTO active_fact VALUES (?,?,?,?,?)", facts)

            def premises_for_pair():
                return next(json.loads(row[4]) for row in db.execute(transitive_sql(predicate))
                            if (row[0], row[2]) == ("test:a", "test:c"))

            self.assertEqual(set(premises_for_pair()), old_ids)
            db.executemany("UPDATE active_fact SET fact_id=? WHERE fact_id=?",
                           [(value, key) for key, value in proposed.items()])
            after = set(premises_for_pair())
            self.assertEqual(after, old_ids)
            self.assertFalse(after & set(proposed.values()))

    def test_rewritten_full_text_key_joins_to_proposed_version(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE statements(version_id PRIMARY KEY, body)")
            db.execute("CREATE VIRTUAL TABLE statement_fts USING fts5(version_id UNINDEXED, body)")
            db.execute("INSERT INTO statements VALUES ('old-id', 'inspect the bolt')")
            db.execute("INSERT INTO statement_fts SELECT * FROM statements")
            command = (
                "SELECT s.version_id FROM statement_fts f JOIN statements s USING(version_id) "
                "WHERE statement_fts MATCH 'bolt'"
            )
            self.assertEqual(db.execute(command).fetchall(), [("old-id",)])
            identity, value = identifiers("engineering", "source-claim", ("old-id",), b"inspect the bolt")
            version = record_id(identity, value)
            db.execute("UPDATE statements SET version_id=?", (version,))
            self.assertEqual(db.execute(command).fetchall(), [])
            db.execute("UPDATE statement_fts SET version_id=?", (version,))
            self.assertEqual(db.execute(command).fetchall(), [(version,)])
