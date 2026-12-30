"""Check the real catalogue wire protocol and offline vocabulary import."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from tests.test_mcp_catalog import KB, client, statement_source
from harness import vocabulary
from harness.flags import flags
from vocabulary_projection import lookup, meaning_id, project, publication


def result(reply):
    assert not reply["isError"], reply
    body = reply["structuredContent"]["result"]
    assert json.loads(reply["content"][0]["text"]) == body
    return body


class CatalogueProtocol(unittest.TestCase):
    @contextmanager
    def fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "fixture.sqlite3"
            config = root / "catalog.json"
            config.write_text(json.dumps({"sample": str(database)}))
            statement_source(database, [(f"sample-{n}", "fixture needle") for n in range(8)]).close()
            with closing(sqlite3.connect(database)) as db:
                db.executemany("INSERT INTO statement_relationship VALUES (?, 'depends_on', 'sample-0', 'fixture',NULL,NULL)",
                               [(f"sample-{n}",) for n in range(1,8)])
                db.commit()
            with client("mcp", "--config", config, "--data-root", root / "absent", cwd=root) as send:
                yield send, database

    def test_search_continuation_and_late_exact_expansion(self):
        with self.fixture() as (send, _):
            tools = {row["name"]: row for row in send("tools/list")["tools"]}
            schema = tools["search_kbs"]
            self.assertEqual(schema["capability_id"], "catalog-search")
            self.assertEqual(schema["read_versions"], ["1"])
            self.assertEqual(schema["write_versions"], [])
            self.assertEqual(schema["dispatch_versions"], [])
            self.assertEqual(schema["inputSchema"]["properties"]["operation_version"]["enum"], ["1"])
            args = dict(sources=["sample"], term="needle", kinds=["statement"], mode="auto",
                        detail="references", page_size=3)
            call = lambda name, args: send("tools/call", dict(name=name, arguments=args))
            legacy = result(call("search_kbs", args))
            self.assertNotIn("operation_version", legacy)
            self.assertNotIn("cursor", legacy["page"])
            self.assertEqual(legacy["page"]["next_offset"], 3)
            query = dict(args, operation_version="1")
            page = result(call("search_kbs", query))
            self.assertEqual(page["operation_version"], "1")
            self.assertEqual(page["encoding"], "json")
            self.assertEqual(page["page"]["coverage"], "paged")
            found = []
            while True:
                found.extend(page["matches"])
                cursor = page["page"]["cursor"]
                if cursor is None:
                    break
                page = result(call("search_kbs", dict(query, cursor=cursor)))
            self.assertEqual(len({row["id"] for row in found}), 8)
            self.assertEqual(page["page"]["coverage"], "complete")
            pointer = found[-1]["expand"]
            source = result(call(pointer["tool"], pointer["arguments"]))
            self.assertEqual(source["result"]["statement_id"], found[-1]["id"])
            self.assertEqual(source["source_revision"], found[-1]["source_revision"])
            self.assertEqual(source["record_sha256"], found[-1]["record_sha256"])
            self.assertEqual(source["operation_version"], "1")
            early = result(call("search_kbs", query))["page"]["cursor"]
            changed = call("search_kbs", dict(query, term="changed", cursor=early))
            self.assertTrue(changed["isError"])
            self.assertIn("snapshot mismatch", changed["structuredContent"]["result"]["reason"])
            short = call("search_kbs", dict(query, reply_bytes=6000))
            self.assertLessEqual(len(json.dumps(short, ensure_ascii=False).encode()), 6000)

    def test_invalid_version_cursor_and_record_pin_do_not_break_legacy(self):
        with self.fixture() as (send, _):
            call = lambda name, args: send("tools/call", dict(name=name, arguments=args))
            cases = [
                ("search_kbs", dict(operation_version="2"), "supports operation_version"),
                ("search_kbs", dict(operation_version="1", cursor={"offset": 4}), "cursor"),
                ("statement_source", dict(operation_version="1", kb="sample", id="sample-0"), "source_revision"),
                ("statement_source", dict(operation_version="1", kb="sample", id="sample-0",
                                          source_revision="0" * 64), "source revision changed"),
                ("impact", dict(operation_version="1", direction="forward"), "reverse direction"),
            ]
            for name, args, expected in cases:
                with self.subTest(name=name, args=args):
                    reply = call(name, args)
                    self.assertTrue(reply["isError"])
                    data = reply["structuredContent"]["result"]
                    self.assertEqual(json.loads(reply["content"][0]["text"]), data)
                    self.assertEqual(data["outcome"], "refused")
                    self.assertIn(expected, data["reason"])
            legacy = result(call("statement_source", dict(kb="sample", id="sample-0")))
            self.assertEqual(legacy["result"]["statement_id"], "sample-0")
            self.assertNotIn("operation_version", legacy)

    def test_impact_version_and_legacy_offset_from_mcp_and_cli(self):
        with self.fixture() as (send, db):
            args = dict(kb="sample", kind="statement", id="sample-0", relations=["depends_on"], limit=2)
            call = lambda args: result(send("tools/call", dict(name="impact", arguments=args)))
            legacy = call(args)["result"]
            options = dict(args, operation_version="1", direction="reverse")
            reply = call(options)
            first = reply["result"]
            self.assertEqual(reply["capability_id"], "catalog-dependency-expansion")
            self.assertEqual(first["direction"], "reverse")
            self.assertEqual(first["page"]["next_offset"], legacy["page"]["next_offset"])
            self.assertEqual(first["page"]["coverage"], "paged")
            next_result = call(dict(options, cursor=first["page"]["cursor"]))["result"]
            self.assertEqual(next_result["page"]["offset"], 2)
            proc = subprocess.run([sys.executable, "-B", KB / "resources.py", "--db", db, "impact"],
                                  input=json.dumps(options), capture_output=True, text=True, timeout=15, check=True)
            data = json.loads(proc.stdout)
            self.assertEqual(data["operation_version"], "1")
            self.assertEqual(data["direction"], "reverse")
            self.assertEqual(data["page"]["cursor"]["offset"], 2)


class VocabularyPublication(unittest.TestCase):
    def test_generated_import_round_trips_multilingual_meanings(self):
        import ontology
        from mcp_catalog import meanings

        contract = vocabulary.load()
        projection = project(contract)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "engineering.sqlite3"
            with closing(ontology.open_db(path, "init")) as db:
                ontology.load(db, projection["ontology_records"])
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                concept = next(row for row in contract["concepts"] if row["id"] == "activity.comparison")
                french = concept["translations"]["fr"]["label"]
                db.row_factory = sqlite3.Row
                rows = meanings(db, dict(term=french, language="fr"))
                match = next(row for row in rows if row["meaning_id"] == meaning_id(concept))
                self.assertEqual({definition["@language"] for definition in match["definitions"]}, {"en", "fr"})
                self.assertEqual(match["source_edition"], f"{contract['vocabulary_revision']}:{concept['revision']}")

                def read(args):
                    return {"result": meanings(db, args)}

                self.assertEqual(publication(contract, concept, read), "matched")
                self.assertEqual(publication(dict(contract, vocabulary_revision=999), concept, read), "mismatch")
                alternate = dict(concept, revision=999)
                self.assertEqual(publication(contract, alternate, read), "unpublished")

    def test_a_lookup_without_a_language_reads_each_vocabulary_language(self):
        def absent(_):
            raise ValueError("catalogue unavailable")

        def ids(term, **extra):
            return [row["id"] for row in lookup(dict(term=term, **extra), absent)["result"]]

        self.assertEqual(ids("architecture logicielle", language="en"), [])
        french = ids("architecture logicielle", language="fr")
        self.assertTrue(french)
        self.assertEqual(ids("architecture logicielle"), french)
        # A form of both languages gives each concept one time.
        both = ids("plan")
        self.assertEqual(both, sorted(set(ids("plan", language="en")) | set(ids("plan", language="fr"))))
        for wrong in ("de", None):
            with self.assertRaises(ValueError):
                ids("plan", language=wrong)

    def test_offline_meanings_without_catalogue_keeps_revision_and_publication_gap(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with client("mcp", "--data-root", root / "absent", cwd=root) as send:
                def lookup(term, **extra):
                    return result(send("tools/call", dict(name="meanings", arguments=dict(
                        kb="engineering", operation_version="1", definition_source="contract", term=term, **extra))))
                row, = lookup("activity.comparison")["result"]
                self.assertEqual(row["id"], "activity.comparison")
                self.assertEqual(row["publication"], "unavailable")
                self.assertEqual(row["check"]["information"], "INCOMPLETE")
                fr, = lookup(row["translations"]["fr"]["label"], language="fr", scope=row["scope"])["result"]
                self.assertEqual((fr["id"], fr["revision"]), (row["id"], row["revision"]))
                self.assertEqual(lookup("unrecorded fixture term")["status"], "unknown")
                self.assertEqual(lookup("plan")["status"], "ambiguous")
                self.assertEqual(lookup("activity.comparison", revision=999)["status"], "unknown")
                bad_date, = lookup("activity.comparison", as_of="no date")["result"]
                self.assertIn("date of the question", [item["field"] for item in bad_date["check"]["missing"]])

    def test_date_semantics_for_bundled_result(self):
        self.assertEqual(flags("PASS", sources=[{"applicable_until": "2026-01-01"}], asked="2026-01-01")["validity"][0]["validity"],
                         "VALID")
        self.assertEqual(flags("PASS", sources=[{"valid_until": "2026-01-01"}], asked="2026-01-01")["validity"][0]["validity"],
                         "EXPIRED")
        self.assertEqual(flags("PASS", sources=[{"valid_until": "2026-01-01"}])["information"], "INCOMPLETE")
        self.assertEqual(flags("PASS", asked="wrong date")["information"], "INCOMPLETE")
