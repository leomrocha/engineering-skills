"""Tests of the reader of SQLite source files in kb/extract.py (database_document)."""
import hashlib
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import acquire  # noqa: E402
import extract  # noqa: E402
import passages  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
FIXTURE_A = FIX / "source_database_a.sql"
FIXTURE_B = FIX / "source_database_b.sql"
FIXTURE_C = FIX / "source_database_c.sql"

# Locators of the spans of fixture A, in document order.
LOCATORS_A = [
    "(database)",
    "brennik", 'brennik {"rowid":1}', 'brennik {"rowid":2}', 'brennik {"rowid":3}',
    "fennor", 'fennor {"fennor_n":1}', 'fennor {"fennor_n":2}', 'fennor {"fennor_n":3}', 'fennor {"fennor_n":4}',
    'fennor {"fennor_n":5}',
    "trumbek", 'trumbek {"trumbek_kod":"a"}', 'trumbek {"trumbek_kod":"b"}',
    "vosk tarn", 'vosk tarn {"tarn_b":1,"tarn_a":"ab"}', 'vosk tarn {"tarn_b":1,"tarn_a":"cd"}',
    "zarvo", 'zarvo {"zarvo_nim":1}', 'zarvo {"zarvo_nim":2}',
]


def make_database(sql_file, path):
    """Create the database file path from the SQL text of sql_file."""
    connection = sqlite3.connect(path)
    try:
        connection.executescript(Path(sql_file).read_text(encoding="utf-8"))
        connection.commit()
    finally:
        connection.close()
    return path


def write_list(base, entries):
    listing = Path(base) / "sources.jsonl"
    acquire.write_source_list(listing, entries)
    return listing


def folder_state(folder):
    return sorted(p.name for p in Path(folder).iterdir())


class ExtractDatabaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.src = self.tmp / "src"
        self.src.mkdir()

    def run_one(self, sql_file, name="a.sqlite3", out="out"):
        path = self.src / name
        if not path.exists():
            make_database(sql_file, path)
        listing = write_list(self.tmp, [dict(id="dbx", path=f"src/{name}")])
        manifest = extract.main(listing, self.tmp / out)
        return manifest, self.tmp / out

    def test_fixture_a_gives_one_span_per_database_table_and_row_with_the_row_locators(self):
        manifest, out = self.run_one(FIXTURE_A)
        text, spans = passages.spans(out / "docling" / "dbx.json", "docling")
        self.assertEqual([s["locator"] for s in spans], LOCATORS_A)
        row = next(s for s in spans if s["locator"] == 'zarvo {"zarvo_nim":1}')
        binary = f"<binary value: 3 bytes, SHA-256 {hashlib.sha256(bytes.fromhex('00FF10')).hexdigest()}>"
        self.assertEqual(text[row["start"]:row["end"]].split("\n"),
                         ['zarvo {"zarvo_nim":1}', "zarvo_nim: 1", "plexa: kelm", "quorb: 2.5", f"druvel: {binary}",
                          ""])
        two_lines = next(s for s in spans if s["locator"] == 'zarvo {"zarvo_nim":2}')
        self.assertEqual(text[two_lines["start"]:two_lines["end"]].split("\n"),
                         ['zarvo {"zarvo_nim":2}', "zarvo_nim: 2", "plexa: vorn first line", "vorn second line", ""])
        empty_row = next(s for s in spans if s["locator"] == 'brennik {"rowid":3}')
        self.assertEqual(text[empty_row["start"]:empty_row["end"]], 'brennik {"rowid":3}\n')
        self.assertTrue(all(s["key"] == s["anchor"] and s["anchor"].startswith("#/texts/") for s in spans))

    def test_manifest_entry_of_fixture_a_lists_each_table_and_each_object_that_the_reader_does_not_read(self):
        manifest, out = self.run_one(FIXTURE_A)
        entry = manifest["files"][0]
        self.assertEqual(entry["class"], "docling")
        self.assertEqual(entry["docling"], "docling/dbx.json")
        self.assertEqual(entry["docling_sha256"], extract.sha256_file(out / "docling" / "dbx.json"))
        self.assertEqual(entry["tools"], {"sqlite3": sqlite3.sqlite_version,
                                          "docling-core": entry["tools"]["docling-core"]})
        self.assertEqual(entry["database"]["tables"], [
            {"table": "brennik", "rows": 3, "read": 3, "key": ["rowid"]},
            {"table": "fennor", "rows": 5, "read": 5, "key": ["fennor_n"]},
            {"table": "trumbek", "rows": 2, "read": 2, "key": ["trumbek_kod"]},
            {"table": "vosk tarn", "rows": 2, "read": 2, "key": ["tarn_b", "tarn_a"]},
            {"table": "zarvo", "rows": 2, "read": 2, "key": ["zarvo_nim"]}])
        not_read = {(o["name"], o["type"]) for o in entry["database"]["not_read"]}
        self.assertEqual(not_read, {("glimf", "virtual"), ("glimf_config", "shadow"), ("glimf_content", "shadow"),
                                    ("glimf_data", "shadow"), ("glimf_docsize", "shadow"), ("glimf_idx", "shadow"),
                                    ("zarvo_vu", "view"), ("sqlite_schema", "table"),
                                    ("sqlite_sequence", "table")})
        self.assertEqual(entry["database_gaps"], {"truncated_tables": [], "tables_without_row_key": [],
                                                  "tables_with_null_key": []})
        document = json.loads((out / "docling" / "dbx.json").read_text())
        self.assertEqual(document["origin"]["mimetype"], extract.DATABASE_MIMETYPE)
        self.assertEqual(document["pages"], {})
        summary = document["texts"][1]["text"].split("\n")
        self.assertEqual(summary[0], "tables: 5")
        self.assertIn("not read: view zarvo_vu (the rows repeat rows of tables)", summary)

    def test_all_rows_across_batch_boundaries(self):
        for size in (0, 9999, 10000, 10001, 20000, 25001):
            with self.subTest(size=size):
                name = f"rows-{size}.db"
                db = sqlite3.connect(self.src / name)
                try:
                    db.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
                    db.executemany("INSERT INTO sample VALUES (?)", ((i,) for i in range(size, 0, -1)))
                    db.commit()
                finally:
                    db.close()
                manifest, out = self.run_one(FIXTURE_A, name)
                entry = manifest["files"][0]
                self.assertEqual(entry["database"]["tables"], [
                    {"table": "sample", "rows": size, "read": size, "key": ["id"]}])
                self.assertEqual(entry["database_gaps"]["truncated_tables"], [])
                document = json.loads((out / entry["docling"]).read_text())
                self.assertEqual(document["body"]["children"],
                                 [{"$ref": f"#/texts/{i}"} for i in range(len(document["texts"]))])
                self.assertEqual([item["meta"]["source__locator"] for item in document["texts"]
                                  if item.get("level") == 2],
                                 ['sample {"id":%d}' % i for i in range(1, size + 1)])
                del document

    def test_database_failure_preserves_previous_file_continues_and_retries(self):
        make_database(FIXTURE_A, self.src / "a.db")
        make_database(FIXTURE_B, self.src / "b.db")
        listing = write_list(self.tmp, [dict(id="a", path="src/a.db"), dict(id="b", path="src/b.db")])
        out = self.tmp / "out"
        target = out / "docling" / "a.json"
        target.parent.mkdir(parents=True)
        target.write_text('{"previous":true}')
        original = extract._row_locator

        def fail(table, key, values):
            if table == "fennor" and values[0] == 4:
                raise sqlite3.OperationalError("interrupted")
            return original(table, key, values)

        with mock.patch.object(extract, "DATABASE_BATCH_ROWS", 3), mock.patch.object(extract, "_row_locator", fail):
            result = extract.main(listing, out)
        self.assertEqual(result["extracted"], ["b"])
        self.assertEqual(json.loads(target.read_text()), {"previous": True})
        self.assertIn("table fennor, 3 of 5 rows: interrupted", (out / extract.EXTRACT_LOG).read_text())
        result = extract.main(listing, out)
        self.assertEqual((result["extracted"], result["kept"]), (["a"], ["b"]))
        self.assertEqual(json.loads(target.read_text())["name"], "a")

    def test_read_changes_no_source_byte_and_no_file_of_the_source_folder_also_in_journal_mode_wal(self):
        for name, wal in (("a.sqlite3", False), ("w.db", True)):
            with self.subTest(name=name):
                path = make_database(FIXTURE_A, self.src / name)
                if wal:
                    connection = sqlite3.connect(path)
                    self.assertEqual(connection.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                    connection.close()
                digest, files = extract.sha256_file(path), folder_state(self.src)
                manifest, out = self.run_one(FIXTURE_A, name, f"out-{name}")
                self.assertEqual(extract.sha256_file(path), digest)
                self.assertEqual(folder_state(self.src), files)
                self.assertEqual(manifest["files"][0]["class"], "docling")

    def test_two_runs_give_the_same_docling_file(self):
        first, _ = self.run_one(FIXTURE_A, out="out1")
        second, _ = self.run_one(FIXTURE_A, out="out2")
        self.assertEqual(first["files"][0]["docling_sha256"], second["files"][0]["docling_sha256"])

    def test_fixture_b_gives_one_span_for_the_database_one_per_table_and_one_per_row(self):
        manifest, out = self.run_one(FIXTURE_B, "b.db")
        _, spans = passages.spans(out / "docling" / "dbx.json", "docling")
        tables = manifest["files"][0]["database"]["tables"]
        self.assertEqual(len(tables), 3)
        self.assertEqual(len(spans), 1 + len(tables) + sum(t["read"] for t in tables))
        self.assertEqual(sum(t["read"] for t in tables), 7)
        locators = [s["locator"] for s in spans]
        self.assertIn('murtap {"murtap_y":1,"murtap_x":2}', locators)
        self.assertIn('kwazzle {"kwazzle_ref":"k-1"}', locators)
        self.assertIn('snorvel {"rowid":2}', locators)

    def test_null_key_value_adds_the_row_number_and_a_table_without_free_name_and_a_binary_key_are_recorded(self):
        manifest, out = self.run_one(FIXTURE_C, "c.sqlite")
        _, spans = passages.spans(out / "docling" / "dbx.json", "docling")
        binary = f"<binary value: 2 bytes, SHA-256 {hashlib.sha256(bytes.fromhex('0102')).hexdigest()}>"
        locators = [s["locator"] for s in spans]
        self.assertEqual(locators, [
            "(database)",
            "gronch", 'gronch {"gronch_bin":"' + binary + '"}',
            "plimber", 'plimber {"plimber_kod":null,"rowid":1}', 'plimber {"plimber_kod":null,"rowid":2}',
            'plimber {"plimber_kod":"m","rowid":3}',
            "wubbet"])
        self.assertEqual(len(locators), len(set(locators)))
        entry = manifest["files"][0]
        self.assertEqual(entry["database"]["tables"], [
            {"table": "gronch", "rows": 1, "read": 1, "key": ["gronch_bin"]},
            {"table": "plimber", "rows": 3, "read": 3, "key": ["plimber_kod", "rowid"]},
            {"table": "wubbet", "rows": 1, "read": 0, "key": []}])
        self.assertEqual(entry["database_gaps"], {"truncated_tables": [{"table": "wubbet", "rows": 1, "read": 0}],
                                                  "tables_without_row_key": ["wubbet"],
                                                  "tables_with_null_key": ["plimber"]})

    def test_file_without_the_header_is_unsupported_and_a_damaged_file_gets_the_invalid_source_mark(self):
        (self.src / "x.db").write_bytes(b"no database text\n" * 4)
        valid = make_database(FIXTURE_A, self.tmp / "valid.sqlite")
        data = bytearray(valid.read_bytes())
        data[100:] = b"\xab" * (len(data) - 100)
        (self.src / "broken.sqlite").write_bytes(bytes(data))
        make_database(FIXTURE_B, self.src / "next.db")
        listing = write_list(self.tmp, [dict(id="x", path="src/x.db"), dict(id="broken", path="src/broken.sqlite"),
                                        dict(id="next", path="src/next.db")])
        out = self.tmp / "out"
        manifest = extract.main(listing, out)
        entries = {e["id"]: e for e in manifest["files"]}
        self.assertEqual(sorted(entries), ["next", "x"])
        self.assertEqual((entries["x"]["class"], entries["x"]["class_reason"], entries["x"]["docling"]),
                         ("unsupported", "no SQLite header", None))
        self.assertEqual(entries["next"]["class"], "docling")
        lines = [json.loads(line) for line in (out / extract.EXTRACT_LOG).read_text().splitlines()]
        self.assertEqual([(r["id"], r["status"]) for r in lines], [("broken", "invalid-source")])
        self.assertTrue(lines[0]["reason"].startswith("read failed: "))
        self.assertEqual(sorted(p.name for p in (out / "docling").iterdir()), ["next.json"])

    def test_entry_class_of_a_database_suffix_reads_no_file(self):
        for name in ("a.sqlite3", "b.SQLITE", "c.db"):
            self.assertEqual(extract.entry_class(self.tmp / "missing" / name), "docling")

    def test_reader_code_holds_no_table_name_and_no_column_name_of_the_fixtures(self):
        names = set()
        for sql_file in (FIXTURE_A, FIXTURE_B, FIXTURE_C):
            connection = make_database_in_memory(sql_file)
            try:
                objects = [(row[1], row[2]) for row in connection.execute("PRAGMA table_list") if row[0] == "main"]
                for name, kind in objects:
                    if name.startswith("sqlite_"):
                        continue
                    names.add(name)
                    if kind != "shadow":
                        names.update(row[1] for row in connection.execute(
                            "SELECT * FROM pragma_table_xinfo(?)", (name,)) if row[6] == 0)
            finally:
                connection.close()
        self.assertIn("vosk tarn", names)
        self.assertIn("proddle", names)
        names -= set(extract.ROW_NUMBER_NAMES)  # SQLite names of the row number, no invented names
        for module in ("extract.py", "passages.py"):
            source = (ROOT / "kb" / module).read_text(encoding="utf-8")
            for name in sorted(names):
                self.assertIsNone(re.search(r"\b" + re.escape(name) + r"\b", source), f"{module} holds {name}")


def make_database_in_memory(sql_file):
    connection = sqlite3.connect(":memory:")
    connection.executescript(Path(sql_file).read_text(encoding="utf-8"))
    return connection


if __name__ == "__main__":
    unittest.main()
