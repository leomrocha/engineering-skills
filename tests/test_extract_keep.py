"""Tests of the keep rule of kb/extract.py main: a second run keeps the finished extraction of each source whose file
did not change, and the manifest keys extracted and kept."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))
sys.path.insert(0, str(ROOT / "tests"))

import acquire  # noqa: E402
import extract  # noqa: E402
from test_extract import make_sources  # noqa: E402
from test_extract_database import FIXTURE_A, FIXTURE_C, make_database  # noqa: E402

NEW_MARKDOWN = "# New head\n\nNew body text.\n"


def file_state(path):
    """Bytes and st_mtime_ns of the file path."""
    return Path(path).read_bytes(), Path(path).stat().st_mtime_ns


def add_entries(listing, *entries):
    acquire.write_source_list(listing, acquire.read_source_list(listing) + [dict(e) for e in entries])


def change_entry(listing, source_id, **values):
    """Set values in the source list entry source_id. A value None removes the key."""
    entries = acquire.read_source_list(listing)
    for entry in entries:
        if entry["id"] == source_id:
            for key, value in values.items():
                if value is None:
                    entry.pop(key, None)
                else:
                    entry[key] = value
    acquire.write_source_list(listing, entries)


class ExtractKeepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.aside = self.tmp / "aside"
        self.aside.mkdir()

    def add_markdown(self, listing, source_id="n"):
        (self.tmp / "src" / f"{source_id}.md").write_text(NEW_MARKDOWN, encoding="utf-8")
        add_entries(listing, dict(id=source_id, path=f"src/{source_id}.md"))

    def run_main(self, listing, out, extractions=None, pdf_record_runs=False):
        """Run extract.main with a wrapper around convert_other. Without pdf_record_runs, a call of pdf_record fails
        the test. Returns (manifest, names of the converted files)."""
        wrapper = mock.patch.object(extract, "convert_other", wraps=extract.convert_other)
        guard = mock.patch.object(extract, "pdf_record", side_effect=AssertionError("pdf_record of a kept PDF"))
        with wrapper as convert:
            if pdf_record_runs:
                manifest = extract.main(listing, out, extractions)
            else:
                with guard:
                    manifest = extract.main(listing, out, extractions)
        return manifest, [Path(call.args[0]).name for call in convert.call_args_list]

    def test_second_run_with_one_new_markdown_entry_converts_only_the_new_file(self):
        listing, out = make_sources(self.tmp)
        first = extract.main(listing, out)
        self.assertEqual(first["extracted"], ["a", "b", "c", "D", "scan"])
        self.assertEqual(first["kept"], [])
        before = {name: file_state(out / "docling" / name) for name in ("a.json", "b.json")}
        self.add_markdown(listing)
        manifest, converted = self.run_main(listing, out)
        self.assertEqual(converted, ["n.md"])
        self.assertEqual({name: file_state(out / "docling" / name) for name in before}, before)
        self.assertEqual(manifest["kept"], ["a", "b", "c", "D", "scan"])
        self.assertEqual(manifest["extracted"], ["n"])
        self.assertEqual(list(manifest), ["run_date", "extracted", "kept", "files"])
        self.assertEqual([e["id"] for e in manifest["files"]], ["a", "b", "c", "D", "scan", "n"])
        entries = {e["id"]: e for e in manifest["files"]}
        earlier = {e["id"]: e for e in first["files"]}
        for source_id in ("a", "b", "c", "D", "scan"):
            self.assertEqual(entries[source_id], earlier[source_id])
        self.assertEqual(entries["n"]["docling_sha256"], extract.sha256_file(out / "docling" / "n.json"))

    def test_kept_pdf_keeps_its_assembled_document_until_the_file_moves_aside(self):
        listing, out = make_sources(self.tmp)
        extract.main(listing, out)
        document = out / "docling" / "scan.json"
        document.write_text('{"name": "scan"}\n', encoding="utf-8")
        manifest = extract.read_manifest(out)
        entry = next(e for e in manifest["files"] if e["id"] == "scan")
        gaps = {"failed_pages": [2], "unresolved_overlaps": []}
        entry.update(docling="docling/scan.json", docling_sha256=extract.sha256_file(document), pdf_gaps=gaps)
        extract.write_json(out / "manifest.json", manifest, 2)
        second, _ = self.run_main(listing, out)
        kept = next(e for e in second["files"] if e["id"] == "scan")
        self.assertEqual((kept["docling"], kept["docling_sha256"], kept["pdf_gaps"]),
                         ("docling/scan.json", extract.sha256_file(document), gaps))
        self.assertEqual(kept["pdf"]["path"], str((self.tmp / "src" / "scan.pdf").absolute()))
        self.assertIn("scan", second["kept"])
        shutil.move(str(document), str(self.aside / "scan.json"))
        third, converted = self.run_main(listing, out)
        self.assertEqual(converted, [])
        moved = next(e for e in third["files"] if e["id"] == "scan")
        self.assertIsNone(moved["docling"])
        self.assertNotIn("docling_sha256", moved)
        self.assertNotIn("pdf_gaps", moved)
        self.assertEqual(moved["pdf"], kept["pdf"])
        self.assertIn("scan", third["kept"])

    def test_changed_bytes_under_the_same_id_give_a_new_conversion(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        extract.main(listing, out)
        source = self.tmp / "src" / "b.md"
        source.write_text(source.read_text(encoding="utf-8") + "\nAdded text.\n", encoding="utf-8")
        change_entry(listing, "b", sha256=extract.sha256_file(source))
        manifest, converted = self.run_main(listing, out)
        self.assertEqual(converted, ["b.md"])
        self.assertEqual(manifest["extracted"], ["b"])
        self.assertEqual(manifest["kept"], ["a", "c", "D"])
        entry = next(e for e in manifest["files"] if e["id"] == "b")
        self.assertEqual(entry["source_sha256"], extract.sha256_file(source))
        self.assertIn("Added text.", (out / "docling" / "b.json").read_text(encoding="utf-8"))

    def test_docling_file_moved_aside_gives_a_new_conversion_of_its_source(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        extract.main(listing, out)
        shutil.move(str(out / "docling" / "a.json"), str(self.aside / "a.json"))
        before = file_state(out / "docling" / "b.json")
        manifest, converted = self.run_main(listing, out)
        self.assertEqual(converted, ["a.html"])
        self.assertEqual(manifest["extracted"], ["a"])
        self.assertEqual(manifest["kept"], ["b", "c", "D"])
        self.assertTrue((out / "docling" / "a.json").is_file())
        self.assertEqual(file_state(out / "docling" / "b.json"), before)

    def test_docling_file_with_another_sha256_gives_a_new_conversion_of_its_source(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        first = extract.main(listing, out)
        (out / "docling" / "b.json").write_text('{"name": "other"}\n', encoding="utf-8")
        manifest, converted = self.run_main(listing, out)
        self.assertEqual(converted, ["b.md"])
        self.assertEqual(manifest["extracted"], ["b"])
        entry = next(e for e in manifest["files"] if e["id"] == "b")
        self.assertEqual(entry["docling_sha256"], next(e for e in first["files"] if e["id"] == "b")["docling_sha256"])

    def test_repair_truncated_database_once_and_keep_keyless_gap(self):
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        make_database(FIXTURE_C, self.tmp / "a.db")
        acquire.write_source_list(listing, [dict(id="a", path="a.db")])
        manifest = extract.main(listing, out)
        entry = manifest["files"][0]
        table = next(t for t in entry["database"]["tables"] if t["table"] == "plimber")
        table["read"] = 2
        entry["database_gaps"]["truncated_tables"].append({"table": "plimber", "rows": 3, "read": 2})
        extract.write_json(out / "manifest.json", manifest)
        repaired = extract.main(listing, out)
        self.assertEqual(repaired["extracted"], ["a"])
        self.assertEqual(repaired["files"][0]["database_gaps"]["truncated_tables"],
                         [{"table": "wubbet", "rows": 1, "read": 0}])
        self.assertEqual(extract.main(listing, out)["kept"], ["a"])

    def test_kept_database_source_runs_no_second_read(self):
        (self.tmp / "src").mkdir()
        make_database(FIXTURE_A, self.tmp / "src" / "a.sqlite3")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="dbx", path="src/a.sqlite3")])
        out = self.tmp / "out"
        first = extract.main(listing, out)
        before = file_state(out / "rows" / "dbx.jsonl")
        with mock.patch.object(extract, "database_rows", wraps=extract.database_rows) as reader:
            second = extract.main(listing, out)
        self.assertEqual(reader.call_count, 0)
        self.assertEqual((second["extracted"], second["kept"]), ([], ["dbx"]))
        earlier, kept = first["files"][0], second["files"][0]
        self.assertEqual((kept["database"], kept["database_gaps"]), (earlier["database"], earlier["database_gaps"]))
        self.assertEqual((kept["rows"], kept["rows_sha256"]), (earlier["rows"], earlier["rows_sha256"]))
        self.assertIsNone(kept["docling"])
        self.assertEqual(file_state(out / "rows" / "dbx.jsonl"), before)

    def database_source(self):
        """Write the database of FIXTURE_A as src/a.sqlite3 and a source list with the id dbx. Returns (listing, out,
        manifest of a first run)."""
        (self.tmp / "src").mkdir()
        make_database(FIXTURE_A, self.tmp / "src" / "a.sqlite3")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="dbx", path="src/a.sqlite3")])
        out = self.tmp / "out"
        return listing, out, extract.main(listing, out)

    def test_earlier_docling_entry_of_a_database_source_gets_a_new_read_into_a_row_file(self):
        listing, out, manifest = self.database_source()
        entry = manifest["files"][0]
        document = out / "docling" / "dbx.json"
        document.write_text('{"texts":[]}', encoding="utf-8")
        for key in ("rows", "rows_sha256"):
            entry.pop(key)
        entry.update({"class": "docling", "docling": "docling/dbx.json",
                      "docling_sha256": extract.sha256_file(document)})
        extract.write_json(out / "manifest.json", manifest)
        again = extract.main(listing, out)
        self.assertEqual((again["extracted"], again["kept"]), (["dbx"], []))
        entry = again["files"][0]
        self.assertEqual((entry["class"], entry["docling"], entry["rows"]), ("structured", None, "rows/dbx.jsonl"))
        self.assertEqual(entry["rows_sha256"], extract.sha256_file(out / "rows" / "dbx.jsonl"))

    def test_earlier_unsupported_entry_of_an_ntriples_source_gets_a_new_extraction(self):
        source = ROOT / "tests" / "fixtures" / "rdf-stream" / "stream.nt"
        (self.tmp / "src").mkdir()
        shutil.copy(source, self.tmp / "src" / "graph.nt")
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id="nt", path="src/graph.nt")])
        manifest = extract.main(listing, out)
        self.assertEqual(manifest["files"][0]["class"], "structured")
        manifest["files"][0]["class"] = "unsupported"
        extract.write_json(out / "manifest.json", manifest)
        again = extract.main(listing, out)
        self.assertEqual((again["extracted"], again["kept"]), (["nt"], []))
        self.assertEqual(again["files"][0]["class"], "structured")
        self.assertEqual(again["files"][0]["metadata"]["title"], "Stream fixture")

    def test_earlier_table_entry_without_the_metadata_header_of_a_metadata_block_gets_a_new_read(self):
        source = ROOT / "tests" / "fixtures" / "sssom" / "SSSOM-C031_examples--schema--record-ids.sssom.tsv"
        (self.tmp / "src").mkdir()
        shutil.copy(source, self.tmp / "src" / "map.sssom.tsv")
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id="t", path="src/map.sssom.tsv")])
        manifest = extract.main(listing, out)
        self.assertEqual((manifest["extracted"], manifest["kept"]), (["t"], []))
        kept = extract.main(listing, out)
        self.assertEqual((kept["extracted"], kept["kept"]), ([], ["t"]))
        for table in manifest["files"][0]["table"]:
            table["header"] = [line for line in table["header"] if not line.startswith(extract.METADATA_HEADER)]
        extract.write_json(out / "manifest.json", manifest)
        again = extract.main(listing, out)
        self.assertEqual((again["extracted"], again["kept"]), (["t"], []))
        self.assertTrue(any(line.startswith(extract.METADATA_HEADER)
                            for table in again["files"][0]["table"] for line in table["header"]))

    def test_database_row_file_moved_aside_gives_a_new_read(self):
        listing, out, first = self.database_source()
        shutil.move(out / "rows" / "dbx.jsonl", self.aside / "dbx.jsonl")
        again = extract.main(listing, out)
        self.assertEqual((again["extracted"], again["kept"]), (["dbx"], []))
        self.assertEqual((out / "rows" / "dbx.jsonl").read_bytes(), (self.aside / "dbx.jsonl").read_bytes())
        self.assertEqual(again["files"][0]["rows_sha256"], first["files"][0]["rows_sha256"])

    def test_extractions_folder_gets_the_new_file_only_and_a_missing_location_again(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        folder = self.tmp / "sources" / "kb-a"
        extract.main(listing, out, folder)
        copies = {name: file_state(folder / name) for name in ("a.json", "b.json")}
        self.add_markdown(listing)
        with mock.patch.object(extract, "record_extractions", wraps=extract.record_extractions) as record:
            manifest, converted = self.run_main(listing, out, folder)
        self.assertEqual(converted, ["n.md"])
        self.assertEqual([sorted(call.args[1]) for call in record.call_args_list], [["n"]])
        self.assertEqual({name: file_state(folder / name) for name in copies}, copies)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["a.json", "b.json", "n.json"])
        self.assertEqual(manifest["kept"], ["a", "b", "c", "D"])
        change_entry(listing, "a", extraction=None)
        self.assertIsNone(next(e for e in acquire.read_source_list(listing) if e["id"] == "a")["extraction"])
        with mock.patch.object(extract, "record_extractions", wraps=extract.record_extractions) as record:
            manifest, converted = self.run_main(listing, out, folder)
        self.assertEqual(converted, [])
        self.assertEqual([sorted(call.args[1]) for call in record.call_args_list], [["a"]])
        entries = {e["id"]: e for e in acquire.read_source_list(listing)}
        self.assertEqual({k: entries[k]["extraction"] for k in ("a", "b", "n")},
                         {"a": "sources/kb-a/a.json", "b": "sources/kb-a/b.json", "n": "sources/kb-a/n.json"})
        self.assertEqual(manifest["extracted"], [])
        before = listing.read_bytes()
        with mock.patch.object(extract, "record_extractions", wraps=extract.record_extractions) as record:
            self.run_main(listing, out, folder)
        self.assertEqual(record.call_count, 0)
        self.assertEqual(listing.read_bytes(), before)
        shutil.move(str(folder / "b.json"), str(self.aside / "b.json"))
        with mock.patch.object(extract, "record_extractions", wraps=extract.record_extractions) as record:
            manifest, converted = self.run_main(listing, out, folder)
        self.assertEqual(converted, [])
        self.assertEqual([sorted(call.args[1]) for call in record.call_args_list], [["b"]])
        self.assertTrue((folder / "b.json").is_file())
        self.assertEqual(manifest["extracted"], [])

    def test_new_title_of_a_kept_source_reaches_the_metadata(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        first = extract.main(listing, out)
        self.assertEqual(next(e for e in first["files"] if e["id"] == "b")["metadata"]["title"], "Doc B")
        change_entry(listing, "b", title="Title B new")
        manifest, converted = self.run_main(listing, out)
        self.assertEqual(converted, [])
        entry = next(e for e in manifest["files"] if e["id"] == "b")
        self.assertEqual(entry["metadata"]["title"], "Title B new")
        self.assertEqual(entry["metadata"]["publisher"], "Org B")
        self.assertIn("b", manifest["kept"])

    def test_entry_with_the_invalid_source_mark_gets_no_kept_entry(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        extract.main(listing, out)
        change_entry(listing, "b", status=acquire.INVALID_SOURCE, reason="HTTP status 404")
        manifest, _ = self.run_main(listing, out)
        self.assertEqual([e["id"] for e in manifest["files"]], ["a", "c", "D"])
        self.assertEqual(manifest["kept"], ["a", "c", "D"])
        lines = [json.loads(line) for line in (out / extract.EXTRACT_LOG).read_text().splitlines()]
        self.assertEqual([(r["id"], r["reason"]) for r in lines], [("b", "HTTP status 404")])

    def test_command_prints_the_entry_count_and_the_kept_count(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        command = [sys.executable, "-B", str(ROOT / "kb" / "extract.py"), "extract", "--source-list", str(listing),
                   "--out", str(out)]
        # The working directory self.tmp holds the default folder of the Docling extractions $PWD/_local/sources/NAME.
        done = subprocess.run(command, capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-1], "4 entries listed, 0 kept")
        self.add_markdown(listing)
        done = subprocess.run(command, capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-1], "5 entries listed, 4 kept")


if __name__ == "__main__":
    unittest.main()
