"""Tests of the reader of SQLite source files in kb/extract.py (database_rows): one row file OUT/rows/ID.jsonl and no
DoclingDocument file."""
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
from test_extract import invalid_lines  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
FIXTURE_A = FIX / "source_database_a.sql"
FIXTURE_B = FIX / "source_database_b.sql"
FIXTURE_C = FIX / "source_database_c.sql"

# Row locators of fixture A, in file order.
LOCATORS_A = [
    'brennik {"rowid":1}', 'brennik {"rowid":2}', 'brennik {"rowid":3}',
    'fennor {"fennor_n":1}', 'fennor {"fennor_n":2}', 'fennor {"fennor_n":3}', 'fennor {"fennor_n":4}',
    'fennor {"fennor_n":5}',
    'trumbek {"trumbek_kod":"a"}', 'trumbek {"trumbek_kod":"b"}',
    'vosk tarn {"tarn_b":1,"tarn_a":"ab"}', 'vosk tarn {"tarn_b":1,"tarn_a":"cd"}',
    'zarvo {"zarvo_nim":1}', 'zarvo {"zarvo_nim":2}',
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


def row_lines(out, source_id="dbx"):
    """The lines of the row file OUT/rows/ID.jsonl as dicts."""
    return list(extract.read_row_file(Path(out) / "rows" / f"{source_id}.jsonl"))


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

    def test_fixture_a_gives_one_line_per_row_with_the_row_locators_and_no_docling_file(self):
        manifest, out = self.run_one(FIXTURE_A)
        lines = row_lines(out)
        self.assertEqual([line["locator"] for line in lines], LOCATORS_A)
        self.assertEqual([line["table"] for line in lines], [locator.split(" {")[0] for locator in LOCATORS_A])
        row = next(line for line in lines if line["locator"] == 'zarvo {"zarvo_nim":1}')
        binary = f"<binary value: 3 bytes, SHA-256 {hashlib.sha256(bytes.fromhex('00FF10')).hexdigest()}>"
        self.assertEqual(row["columns"], [["zarvo_nim", "1"], ["plexa", "kelm"], ["quorb", "2.5"],
                                          ["druvel", binary]])
        two_lines = next(line for line in lines if line["locator"] == 'zarvo {"zarvo_nim":2}')
        self.assertEqual(two_lines["columns"], [["zarvo_nim", "2"], ["plexa", "vorn first line\nvorn second line"]])
        empty_row = next(line for line in lines if line["locator"] == 'brennik {"rowid":3}')
        self.assertEqual(empty_row["columns"], [])
        self.assertEqual(sorted(p.name for p in (out / "docling").iterdir()), [])

    def test_manifest_entry_of_fixture_a_lists_each_table_and_each_object_that_the_reader_does_not_read(self):
        manifest, out = self.run_one(FIXTURE_A)
        entry = manifest["files"][0]
        self.assertEqual(entry["class"], "structured")
        self.assertIsNone(entry["docling"])
        self.assertNotIn("docling_sha256", entry)
        self.assertEqual(entry["rows"], "rows/dbx.jsonl")
        self.assertEqual(entry["rows_sha256"], extract.sha256_file(out / "rows" / "dbx.jsonl"))
        self.assertEqual(entry["tools"], {"sqlite3": sqlite3.sqlite_version})
        tables = [{key: t[key] for key in ("table", "rows", "read", "key")} for t in entry["database"]["tables"]]
        zarvo = next(t for t in entry["database"]["tables"] if t["table"] == "zarvo")
        self.assertEqual(zarvo["columns"], ["zarvo_nim", "plexa", "quorb", "druvel"])
        self.assertTrue(zarvo["sql"].startswith("CREATE TABLE"))
        self.assertEqual(tables, [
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
        self.assertIn({"name": "zarvo_vu", "type": "view", "reason": "the rows repeat rows of tables"},
                      entry["database"]["not_read"])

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
                    {"table": "sample", "rows": size, "read": size, "key": ["id"], "columns": ["id"],
                     "sql": "CREATE TABLE sample (id INTEGER PRIMARY KEY)"}])
                self.assertEqual(entry["database_gaps"]["truncated_tables"], [])
                self.assertEqual([line["locator"] for line in extract.read_row_file(out / entry["rows"])],
                                 ['sample {"id":%d}' % i for i in range(1, size + 1)])

    def test_database_failure_preserves_previous_file_continues_and_retries(self):
        make_database(FIXTURE_A, self.src / "a.db")
        make_database(FIXTURE_B, self.src / "b.db")
        listing = write_list(self.tmp, [dict(id="a", path="src/a.db"), dict(id="b", path="src/b.db")])
        out = self.tmp / "out"
        target = out / "rows" / "a.jsonl"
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
        self.assertEqual(len(row_lines(out, "a")), sum(t["read"] for t in result["files"][0]["database"]["tables"]))

    def test_output_write_error_gets_the_reason_database_output_failed(self):
        class Full:
            def write(self, text):
                raise OSError(28, "No space left on device")

        with mock.patch.object(extract, "_publish", lambda target, write: write(Full())):
            with self.assertRaisesRegex(OSError, "database output failed: .*No space left on device"):
                self.run_one(FIXTURE_A)

    def test_run_without_a_row_source_creates_no_rows_folder(self):
        (self.src / "a.md").write_text("# Head\n\nBody text.\n", encoding="utf-8")
        listing = write_list(self.tmp, [dict(id="m", path="src/a.md")])
        out = self.tmp / "out"
        extract.main(listing, out)
        self.assertFalse((out / extract.ROWS_DIR).exists())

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
                self.assertEqual(manifest["files"][0]["class"], "structured")

    def logged_database(self, name="w.db", tables=("t",)):
        """A database src/NAME with one row of the table t in the file and two committed rows in its log."""
        connection = sqlite3.connect(self.src / name)
        self.addCleanup(connection.close)
        connection.execute("PRAGMA journal_mode=WAL")
        for table in tables:
            connection.execute(f"CREATE TABLE {table} (a TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO t VALUES ('1')")
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.executemany("INSERT INTO t VALUES (?)", [("2",), ("3",)])
        connection.commit()
        return connection

    def test_rows_of_the_write_ahead_log_enter_the_row_file(self):
        connection = self.logged_database()
        listing, out = write_list(self.tmp, [dict(id="w", path="src/w.db")]), self.tmp / "out"
        files = folder_state(self.src)
        # One read uses the index file of the program that writes. The other read finds the log without an index file.
        for index in (True, False):
            if not index:
                kept = {name: (self.src / name).read_bytes() for name in ("w.db", "w.db-wal")}
                connection.close()
                for name in ("w.db", "w.db-wal"):
                    (self.src / name).write_bytes(kept[name])
                files = folder_state(self.src)
            with self.subTest(index=index), mock.patch.object(extract.os, "link", mock.Mock(side_effect=AssertionError("a link"))):
                entry = extract.main(listing, self.tmp / f"out-{index}")["files"][0]
                self.assertEqual([(t["rows"], t["read"]) for t in entry["database"]["tables"]], [(3, 3)])
                self.assertEqual(entry["log_sha256"], extract.sha256_file(self.src / "w.db-wal"))
                self.assertNotIn("source_gaps", entry)
                self.assertEqual([p.name for p in (self.tmp / f"out-{index}" / "rows").iterdir()], ["w.jsonl"])
                self.assertEqual(folder_state(self.src), files)
        self.assertEqual({path.name for path in self.src.iterdir()}, {"w.db", "w.db-wal"})
        extract.main(listing, out)
        self.assertEqual(extract.main(listing, out)["kept"], ["w"])
        connection = sqlite3.connect(self.src / "w.db")
        self.addCleanup(connection.close)
        connection.execute("INSERT INTO t VALUES ('4')")
        connection.commit()
        again = extract.main(listing, out)
        self.assertEqual((again["extracted"], again["files"][0]["database"]["tables"][0]["read"]), (["w"], 4))

    def test_a_log_without_the_right_to_write_gives_the_reason_and_no_second_file(self):
        connection = self.logged_database()
        kept = {name: (self.src / name).read_bytes() for name in ("w.db", "w.db-wal")}
        connection.close()
        for name, content in kept.items():
            (self.src / name).write_bytes(content)
            (self.src / name).chmod(0o400)
        files = folder_state(self.src)
        manifest = extract.main(write_list(self.tmp, [dict(id="w", path="src/w.db")]), self.tmp / "out")
        self.assertIn("the right to write w.db", json.dumps(manifest))
        self.assertEqual(folder_state(self.src), files)
        self.assertEqual([p for p in (self.tmp / "out").rglob("w.db*")], [])

    def test_log_that_changes_during_the_read_gives_a_gap(self):
        self.logged_database()
        listing = write_list(self.tmp, [dict(id="w", path="src/w.db")])
        digests = iter(["a", "a", "b"])
        with mock.patch.object(extract, "log_digest", lambda src: next(digests)):
            manifest = extract.main(listing, self.tmp / "out")
        self.assertIn("another program changed the file w.db-wal", "\n".join(extract.report_lines(manifest)))

    def test_unfinished_write_gives_the_rows_and_a_gap(self):
        make_database(FIXTURE_A, self.src / "a.db")
        journal = self.src / "a.db-journal"
        journal.write_bytes(extract.JOURNAL_HEADER + b"\0" * 512)
        manifest, _ = self.run_one(FIXTURE_A, "a.db")
        self.assertEqual(manifest["files"][0]["class"], "structured")
        self.assertIn("a.db-journal holds an unfinished write", "\n".join(extract.report_lines(manifest)))
        journal.write_bytes(b"\0" * 512)
        self.assertEqual(extract._journal_gaps(self.src / "a.db"), [])

    def test_knowledge_base_tables_in_the_log_name_a_knowledge_base(self):
        connection = self.logged_database()
        self.assertFalse(extract.is_knowledge_base(self.src / "w.db"))
        for table in extract.KB_TABLES:
            connection.execute(f"CREATE TABLE {table} (a)")
        connection.commit()
        self.assertTrue(extract.is_knowledge_base(self.src / "w.db"))

    def test_two_runs_give_the_same_row_file(self):
        first, _ = self.run_one(FIXTURE_A, out="out1")
        second, _ = self.run_one(FIXTURE_A, out="out2")
        self.assertEqual(first["files"][0]["rows_sha256"], second["files"][0]["rows_sha256"])

    def test_fixture_b_gives_one_line_per_row(self):
        manifest, out = self.run_one(FIXTURE_B, "b.db")
        lines = row_lines(out)
        tables = manifest["files"][0]["database"]["tables"]
        self.assertEqual(len(tables), 3)
        self.assertEqual(len(lines), sum(t["read"] for t in tables))
        self.assertEqual(sum(t["read"] for t in tables), 7)
        locators = [line["locator"] for line in lines]
        self.assertIn('murtap {"murtap_y":1,"murtap_x":2}', locators)
        self.assertIn('kwazzle {"kwazzle_ref":"k-1"}', locators)
        self.assertIn('snorvel {"rowid":2}', locators)

    def test_null_key_value_adds_the_row_number_and_a_table_without_free_name_and_a_binary_key_are_recorded(self):
        manifest, out = self.run_one(FIXTURE_C, "c.sqlite")
        binary = f"<binary value: 2 bytes, SHA-256 {hashlib.sha256(bytes.fromhex('0102')).hexdigest()}>"
        locators = [line["locator"] for line in row_lines(out)]
        self.assertEqual(locators, [
            'gronch {"gronch_bin":"' + binary + '"}',
            'plimber {"plimber_kod":null,"rowid":1}', 'plimber {"plimber_kod":null,"rowid":2}',
            'plimber {"plimber_kod":"m","rowid":3}'])
        self.assertEqual(len(locators), len(set(locators)))
        entry = manifest["files"][0]
        self.assertEqual([{key: t[key] for key in ("table", "rows", "read", "key")}
                          for t in entry["database"]["tables"]], [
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
        self.assertEqual(entries["next"]["class"], "structured")
        lines = invalid_lines(out)
        self.assertEqual([(r["id"], r["status"]) for r in lines], [("broken", "invalid-source")])
        self.assertTrue(lines[0]["reason"].startswith("read failed: "))
        self.assertEqual(sorted(p.name for p in (out / "rows").iterdir()), ["next.jsonl"])
        self.assertEqual(sorted(p.name for p in (out / "docling").iterdir()), [])

    def test_entry_class_of_a_database_suffix_reads_no_file(self):
        for name in ("a.sqlite3", "b.SQLITE", "c.db"):
            self.assertEqual(extract.entry_class(self.tmp / "missing" / name), "structured")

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
        for module in ("extract.py", "passages.py", "build.py"):
            source = (ROOT / "kb" / module).read_text(encoding="utf-8")
            for name in sorted(names):
                self.assertIsNone(re.search(r"\b" + re.escape(name) + r"\b", source), f"{module} holds {name}")


def make_database_in_memory(sql_file):
    connection = sqlite3.connect(":memory:")
    connection.executescript(Path(sql_file).read_text(encoding="utf-8"))
    return connection


if __name__ == "__main__":
    unittest.main()
