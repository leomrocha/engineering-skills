"""Tests of the keep rule of kb/extract.py main: a second run keeps the finished extraction of each source whose file
did not change, and the manifest keys extracted and kept."""
import copy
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
from test_extract import invalid_lines, make_sources  # noqa: E402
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


def comparable_files(manifest, root):
    """The list files of manifest as JSON text with no run_date, extracted and kept, and with the folder root
    replaced by a fixed name, so that two runs in two folders compare equal."""
    return json.dumps(manifest["files"], sort_keys=True).replace(str(root), "ROOT")


def lines_without(path, *keys):
    """The JSON lines of the file path as dicts without the keys keys, or [] when the file does not exist."""
    path = Path(path)
    if not path.exists():
        return []
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [{k: v for k, v in line.items() if k not in keys} for line in lines]


def output_digests(out):
    """{path relative to out: SHA-256} of each output file of an extraction run. The manifest, the run log and the
    error document hold the time of the run. The test compares the lines of errors.jsonl with lines_without. The run
    log holds the lines of both runs of the kept folder, so the test compares no field of it."""
    skip = {"manifest.json", extract.EXTRACT_LOG, "errors.jsonl"}
    return {str(p.relative_to(out)): extract.sha256_file(p) for p in sorted(Path(out).rglob("*"))
            if p.is_file() and p.name not in skip}


class ExtractKeepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()  # main resolves each source path, for example /var to /private/var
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
        self.assertEqual(list(manifest), ["run_date", "run", "extracted", "kept", "files"])
        self.assertEqual([e["id"] for e in manifest["files"]], ["a", "b", "c", "D", "scan", "n"])
        entries = {e["id"]: e for e in manifest["files"]}
        earlier = {e["id"]: e for e in first["files"]}
        for source_id in ("a", "b", "c", "D", "scan"):
            self.assertEqual(entries[source_id], earlier[source_id])
        self.assertEqual(entries["n"]["docling_sha256"], extract.sha256_file(out / "docling" / "n.json"))

    def kept_and_fresh_runs(self):
        """One source list of five entries in two folders. In the folder kept, a run converted four entries and a
        second run kept them and converted the fifth entry. In the folder fresh, one run converted the five entries.
        Returns (kept root, kept out, kept manifest, fresh root, fresh out, fresh manifest)."""
        roots = []
        for name in ("kept", "fresh"):
            root = self.tmp / name
            root.mkdir()
            roots.append(root)
        kept_root, fresh_root = roots
        listing, kept_out = make_sources(kept_root, with_pdf=False)
        extract.main(listing, kept_out)
        self.add_markdown_in(kept_root, listing)
        kept, converted = self.run_main(listing, kept_out)
        self.assertEqual((converted, kept["extracted"], kept["kept"]), (["n.md"], ["n"], ["a", "b", "c", "D"]))
        listing, fresh_out = make_sources(fresh_root, with_pdf=False)
        self.add_markdown_in(fresh_root, listing)
        fresh = extract.main(listing, fresh_out)
        self.assertEqual((fresh["extracted"], fresh["kept"]), (["a", "b", "c", "D", "n"], []))
        return kept_root, kept_out, kept, fresh_root, fresh_out, fresh

    def add_markdown_in(self, root, listing, source_id="n"):
        (root / "src" / f"{source_id}.md").write_text(NEW_MARKDOWN, encoding="utf-8")
        add_entries(listing, dict(id=source_id, path=f"src/{source_id}.md"))

    def test_kept_run_with_one_new_entry_equals_a_fresh_run_of_the_same_source_list(self):
        kept_root, kept_out, kept, fresh_root, fresh_out, fresh = self.kept_and_fresh_runs()
        self.assertEqual(comparable_files(kept, kept_root), comparable_files(fresh, fresh_root))
        digests = output_digests(kept_out)
        self.assertEqual(sorted(digests), ["docling/a.json", "docling/b.json", "docling/n.json"])
        self.assertEqual(digests, output_digests(fresh_out))
        self.assertEqual(lines_without(kept_out / "errors.jsonl", "time"),
                         lines_without(fresh_out / "errors.jsonl", "time"))
        self.assertEqual(len(lines_without(kept_out / "errors.jsonl", "time")), 1)

    def test_comparison_of_a_kept_run_with_a_fresh_run_fails_when_kept_entry_returns_a_wrong_entry(self):
        original = extract.kept_entry

        def wrong(earlier, item, src, digest, kind, out_dir, *rest):
            entry = original(earlier, item, src, digest, kind, out_dir)
            if entry is not None:
                entry["source_sha256"] = "0" * 64
            return entry

        with mock.patch.object(extract, "kept_entry", side_effect=wrong):
            kept_root, kept_out, kept, fresh_root, fresh_out, fresh = self.kept_and_fresh_runs()
        self.assertNotEqual(comparable_files(kept, kept_root), comparable_files(fresh, fresh_root))
        self.assertEqual(output_digests(kept_out), output_digests(fresh_out))

    def test_comparison_of_a_kept_run_with_a_fresh_run_fails_when_kept_entry_keeps_the_entry_of_a_changed_source_file(self):
        def keep_all(earlier, item, src, digest, kind, out_dir, *rest):
            return copy.deepcopy(earlier) if earlier else None

        kept_root, fresh_root = self.tmp / "kept", self.tmp / "fresh"
        kept_root.mkdir()
        fresh_root.mkdir()
        listing, kept_out = make_sources(kept_root, with_pdf=False)
        extract.main(listing, kept_out)
        source = kept_root / "src" / "b.md"
        source.write_text(source.read_text(encoding="utf-8") + "\nAdded text.\n", encoding="utf-8")
        change_entry(listing, "b", sha256=extract.sha256_file(source))
        with mock.patch.object(extract, "kept_entry", side_effect=keep_all):
            kept = extract.main(listing, kept_out)
        fresh_listing, fresh_out = make_sources(fresh_root, with_pdf=False)
        shutil.copy(source, fresh_root / "src" / "b.md")
        change_entry(fresh_listing, "b", sha256=extract.sha256_file(source))
        fresh = extract.main(fresh_listing, fresh_out)
        self.assertEqual(kept["kept"], ["a", "b", "c", "D"])
        self.assertNotEqual(comparable_files(kept, kept_root), comparable_files(fresh, fresh_root))

    def test_entry_of_an_earlier_metadata_reader_gets_new_metadata_and_no_conversion(self):
        listing, out = make_sources(self.tmp)
        extract.main(listing, out)
        manifest = extract.read_manifest(out)
        for entry in manifest["files"]:
            if entry["id"] in ("b", "scan"):
                del entry["metadata_reader"]
                entry["source_metadata"]["publisher"] = "Writer"
        extract.write_json(out / "manifest.json", manifest, 2)
        second, converted = self.run_main(listing, out)
        self.assertEqual((converted, second["extracted"]), ([], []))
        entries = {entry["id"]: entry for entry in second["files"]}
        for source_id in ("b", "scan"):
            self.assertNotEqual(entries[source_id]["metadata"]["publisher"], "Writer")
            self.assertEqual(entries[source_id]["metadata_reader"], extract.METADATA_REVISION)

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
        lines = invalid_lines(out)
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


class ExtractRunLogTest(unittest.TestCase):
    """Run log OUT/extract-log.jsonl: a failed conversion, a stopped run and a line that does not parse."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "src").mkdir()
        self.listing = self.tmp / "sources.jsonl"
        self.out = self.tmp / "out"
        acquire.write_source_list(self.listing, [])

    def add_markdown(self, *source_ids, **values):
        """Add a Markdown source and a source list entry for each id of source_ids. values: further keys of each
        entry."""
        for source_id in source_ids:
            (self.tmp / "src" / f"{source_id}.md").write_text(f"# Head {source_id}\n\nBody {source_id}.\n",
                                                              encoding="utf-8")
        add_entries(self.listing, *[dict(id=source_id, path=f"src/{source_id}.md", **values)
                                    for source_id in source_ids])

    def run_main(self, stop=None, fail=None, extractions=None):
        """Run extract.main with a wrapper around convert_other. stop: the file name whose conversion raises
        KeyboardInterrupt (a stopped run). fail: the file name whose conversion raises RuntimeError. extractions:
        the folder of the Docling extractions. Returns (manifest or None after a stop, names of the converted
        files)."""
        original = extract.convert_other
        names = []

        def convert(path):
            names.append(Path(path).name)
            if Path(path).name == stop:
                raise KeyboardInterrupt
            if Path(path).name == fail:
                raise RuntimeError("converter broke")
            return original(path)

        with mock.patch.object(extract, "convert_other", side_effect=convert):
            try:
                return extract.main(self.listing, self.out, extractions), names
            except KeyboardInterrupt:
                return None, names

    def log_lines(self):
        text = (self.out / extract.EXTRACT_LOG).read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        return [json.loads(line) for line in text[:-1].split("\n")]

    def test_failed_conversion_of_one_source_gives_one_log_line_and_the_run_continues(self):
        self.add_markdown("m1", "m2", "m3")
        manifest, converted = self.run_main(fail="m2.md")
        self.assertEqual(converted, ["m1.md", "m2.md", "m3.md"])
        self.assertEqual([e["id"] for e in manifest["files"]], ["m1", "m3"])
        self.assertEqual(manifest["extracted"], ["m1", "m3"])
        lines = invalid_lines(self.out)
        self.assertEqual([(r["id"], r["reason"]) for r in lines],
                         [("m2", "conversion failed: RuntimeError: converter broke")])
        self.assertEqual(lines[0]["run"], manifest["run"])
        errors = [json.loads(line) for line in (self.out / "errors.jsonl").read_text().splitlines()]
        self.assertEqual([(e["step"], e["source"], e["record"]) for e in errors], [("extract", "m2", None)])
        self.assertFalse((self.out / "docling" / "m2.json").exists())
        manifest, converted = self.run_main()
        self.assertEqual(converted, ["m2.md"])
        self.assertEqual((manifest["kept"], manifest["extracted"]), (["m1", "m3"], ["m2"]))

    def test_each_finished_conversion_appends_one_log_line_with_its_manifest_entry(self):
        self.add_markdown("m1", "m2")
        manifest, _ = self.run_main()
        lines = self.log_lines()
        self.assertEqual([(r["id"], r["status"], r["reason"], r["run"]) for r in lines],
                         [("m1", extract.EXTRACTED, None, manifest["run"]), ("m2", extract.EXTRACTED, None,
                                                                             manifest["run"])])
        self.assertEqual([r["entry"] for r in lines], manifest["files"])
        manifest, converted = self.run_main()
        self.assertEqual(converted, [])
        self.assertEqual(len(self.log_lines()), 2)

    def test_run_after_a_stop_converts_only_the_sources_with_no_valid_log_line(self):
        self.add_markdown("m1", "m2", "m3", "m4")
        manifest, converted = self.run_main(stop="m3.md")
        self.assertIsNone(manifest)
        self.assertEqual(converted, ["m1.md", "m2.md", "m3.md"])
        self.assertFalse((self.out / "manifest.json").exists())
        self.assertEqual([r["id"] for r in self.log_lines()], ["m1", "m2"])
        before = {name: file_state(self.out / "docling" / name) for name in ("m1.json", "m2.json")}
        manifest, converted = self.run_main()
        self.assertEqual(converted, ["m3.md", "m4.md"])
        self.assertEqual((manifest["kept"], manifest["extracted"]), (["m1", "m2"], ["m3", "m4"]))
        self.assertEqual({name: file_state(self.out / "docling" / name) for name in before}, before)
        for entry in manifest["files"]:
            self.assertEqual(entry["docling_sha256"], extract.sha256_file(self.out / entry["docling"]))

    def test_stop_after_a_finished_run_takes_only_the_lines_of_the_stopped_run(self):
        self.add_markdown("m1", "m2")
        first, _ = self.run_main()
        self.add_markdown("m3", "m4", "m5")
        manifest, converted = self.run_main(stop="m4.md")
        self.assertIsNone(manifest)
        self.assertEqual(converted, ["m3.md", "m4.md"])
        self.assertEqual(json.loads((self.out / "manifest.json").read_text())["run"], first["run"])
        manifest, converted = self.run_main()
        self.assertEqual(converted, ["m4.md", "m5.md"])
        self.assertEqual((manifest["kept"], manifest["extracted"]), (["m1", "m2", "m3"], ["m4", "m5"]))
        self.assertGreater(manifest["run"], first["run"])

    def test_recovered_entry_with_a_changed_docling_file_gets_a_new_conversion(self):
        self.add_markdown("m1", "m2", "m3")
        self.run_main(stop="m3.md")
        (self.out / "docling" / "m1.json").write_text("{}", encoding="utf-8")
        manifest, converted = self.run_main()
        self.assertEqual(converted, ["m1.md", "m3.md"])
        self.assertEqual((manifest["kept"], manifest["extracted"]), (["m2"], ["m1", "m3"]))

    def test_document_and_manifest_output_errors_preserve_prior_bytes(self):
        self.add_markdown("a","b")
        csv = self.tmp / 'src/c.csv'
        csv.write_text('A,B\n1,2\n')
        add_entries(self.listing,dict(id='c',path='src/c.csv'))
        self.run_main()
        before = output_digests(self.out)
        manifest = (self.out/'manifest.json').read_bytes()
        (self.tmp/'src/a.md').write_text('# revised')
        def partial(target):
            target.write_bytes(b'partial')
            raise OSError(28,'no space')
        document = mock.Mock()
        document.save_as_json.side_effect = partial
        with mock.patch.object(extract,'convert_other',return_value=document):
            with self.assertRaisesRegex(OSError,'a.*docling'):
                extract.main(self.listing,self.out)
        self.assertEqual(before,output_digests(self.out))
        self.assertEqual(manifest,(self.out/'manifest.json').read_bytes())
        retry = extract.main(self.listing,self.out)
        self.assertEqual((retry['extracted'],retry['kept']),(['a'],['b','c']))
        (self.tmp/'src/a.md').write_text('# changed')
        csv.write_text('A,B\n5,6\n')
        before = output_digests(self.out)
        manifest = (self.out/'manifest.json').read_bytes()
        original = extract.write_json
        def fail(path,*args,**kwargs):
            if path.name == 'manifest.json':
                raise OSError(28,'no space')
            return original(path,*args,**kwargs)
        with mock.patch.object(extract,'write_json',fail):
            with self.assertRaisesRegex(OSError,'manifest'):
                extract.main(self.listing,self.out)
        self.assertEqual(before,output_digests(self.out))
        self.assertEqual(manifest,(self.out/'manifest.json').read_bytes())
        self.assertEqual(extract.main(self.listing,self.out)['kept'],['b'])

    def test_copy_and_registration_recover_after_interruption(self):
        self.add_markdown('a', custom='retain')
        copies = self.tmp / 'copies'
        extract.main(self.listing,self.out,copies)
        for i,(owner,method) in enumerate([(extract,'record_extractions'),(extract.shutil,'copyfile'),
                                           (acquire,'write_source_list')]):
            (self.tmp/'src/a.md').write_text(f'# change {i}')
            with mock.patch.object(owner,method,side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    extract.main(self.listing,self.out,copies)
            retry = extract.main(self.listing,self.out,copies)
            self.assertEqual(retry['kept'],['a'])
            self.assertEqual(extract.sha256_file(copies/'a.json'),retry['files'][0]['docling_sha256'])
            self.assertEqual(acquire.read_source_list(self.listing)[0]['custom'],'retain')
        (copies/'a.json').write_bytes(b'partial')
        self.assertEqual(extract.main(self.listing,self.out,copies)['kept'],['a'])
        self.assertEqual(extract.sha256_file(copies/'a.json'),retry['files'][0]['docling_sha256'])

    def test_build_propagates_output_error_and_recovers(self):
        import build
        self.add_markdown('a')
        self.out.mkdir()
        (self.out/'docling').write_bytes(b'cannot create output directory')
        with self.assertRaisesRegex(ValueError,'extract.py extract failed'):
            build.run_step('extract',None,self.listing,self.out,None,extractions=self.tmp/'copies')
        (self.out/'docling').unlink()
        self.assertEqual(build.run_step('extract',None,self.listing,self.out,None,
                                        extractions=self.tmp/'copies')['extracted'],['a'])

    def test_restart_reconciles_pending_replacement_by_manifest_run(self):
        self.add_markdown('a')
        first = extract.main(self.listing,self.out)
        target = self.out / first['files'][0]['docling']
        original = target.read_bytes()
        new = target.with_suffix('.tmp')
        for run,expected in [('unfinished',original),(first['run'],b'new')]:
            new.write_bytes(b'new')
            extract._publish_conversion(self.out,run,new,target)
            extract._recover_replacements(self.out)
            self.assertEqual(target.read_bytes(),expected)

    def test_malformed_nested_log_and_paths_keep_independent_sources(self):
        pdf = self.tmp / 'scan.pdf'
        shutil.copyfile(ROOT/'tests/fixtures/image_only.pdf',pdf)
        add_entries(self.listing,dict(id='scan',path='scan.pdf'))
        self.add_markdown('b')
        self.run_main(stop='b.md')
        log = self.out / extract.EXTRACT_LOG
        record = json.loads(log.read_bytes())
        record['entry']['pdf'] = [1]
        log.write_text(json.dumps(record)+'\n')
        result = extract.main(self.listing,self.out)
        self.assertEqual(result['extracted'],['scan','b'])
        self.assertTrue((self.out/'extract-log.damage.jsonl').exists())
        (self.tmp/'data.csv').write_text('key\n1\n')
        acquire.write_source_list(self.listing,[dict(id='bad',path=['x']),dict(id='nul',path='a\x00b'),
                                                dict(id='data',path='data.csv'),dict(id='b',path='src/b.md')])
        with mock.patch.dict(extract.TABLE_READERS,{'.csv':mock.Mock(side_effect=OSError('source unavailable'))}):
            self.assertEqual(extract.main(self.listing,self.out)['kept'],['b'])
        self.assertEqual(extract.main(self.listing,self.out)['extracted'],['data'])

    def test_removed_overrides_match_fresh_metadata(self):
        self.add_markdown('a','b',**{k:'withdrawn' for k in extract.METADATA_FIELDS})
        self.run_main(stop='b.md')
        for field in extract.METADATA_FIELDS:
            change_entry(self.listing, 'a', **{field:None})
            resumed = extract.main(self.listing,self.out)
            fresh = extract.main(self.listing,self.tmp / ('fresh-'+field))
            self.assertEqual(resumed['files'][0]['metadata'],fresh['files'][0]['metadata'])
            self.assertIn('a',resumed['kept'])

    def test_corruption_retains_raw_evidence_and_recovers_independent_entries(self):
        import base64
        self.add_markdown('a','b','c')
        self.run_main(stop='c.md')
        log = self.out / extract.EXTRACT_LOG
        a,b = log.read_bytes().splitlines(keepends=True)
        bad = json.dumps(dict(json.loads(a),id=[])).encode()+b'\n'
        broken = b'\xffbad\n'
        tail = b'{"incomplete"'
        log.write_bytes(a+bad+broken+b+tail)
        original = log.read_bytes()
        with mock.patch.object(extract,'save_damaged_log',side_effect=OSError('full')):
            with self.assertRaises(OSError):
                extract.check_log(self.out)
        self.assertEqual(log.read_bytes(),original)
        result = extract.main(self.listing,self.out)
        self.assertEqual(result['kept'],['a','b'])
        evidence = [json.loads(row) for row in (self.out/'extract-log.damage.jsonl').read_text().splitlines()]
        self.assertEqual([base64.b64decode(row['bytes']) for row in evidence],[bad,broken,tail])
        self.assertEqual([row['line'] for row in evidence],[2,3,5])
        self.assertEqual(evidence[-1]['kind'],'truncated-tail')

    def test_first_step_drops_a_log_line_that_does_not_parse(self):
        self.add_markdown("m1", "m2", "m3")
        self.run_main(stop="m3.md")
        with (self.out / extract.EXTRACT_LOG).open("a", encoding="utf-8") as stream:
            stream.write('{"time": "2026-12-20T10:00:00+00:00", "id": "m3", "sta')
        self.assertEqual([r["id"] for r in extract.check_log(self.out)], ["m1", "m2"])
        text = (self.out / extract.EXTRACT_LOG).read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        self.assertEqual([json.loads(line)["id"] for line in text.splitlines()], ["m1", "m2"])
        manifest, converted = self.run_main()
        self.assertEqual(converted, ["m3.md"])
        self.assertEqual([json.loads(line)["id"] for line in text.splitlines()] + ["m3"],
                         [r["id"] for r in self.log_lines()])

    def test_first_step_adds_the_line_end_of_a_valid_last_line(self):
        self.add_markdown("m1", "m2", "m3")
        self.run_main(stop="m3.md")
        path = self.out / extract.EXTRACT_LOG
        text = path.read_text(encoding="utf-8")
        path.write_text(text[:-1], encoding="utf-8")
        self.assertEqual([r["id"] for r in extract.check_log(self.out)], ["m1", "m2"])
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        manifest, converted = self.run_main()
        self.assertEqual(converted, ["m3.md"])
        self.assertEqual([r["id"] for r in self.log_lines()], ["m1", "m2", "m3"])
        self.assertEqual((manifest["kept"], manifest["extracted"]), (["m1", "m2"], ["m3"]))

    def test_first_step_keeps_a_line_with_a_unicode_line_separator(self):
        self.add_markdown("m1", title="Part\u2028One\u2029Two\u0085Three")
        self.add_markdown("m2")
        self.run_main()
        before = file_state(self.out / extract.EXTRACT_LOG)
        self.assertIn("\u2028", before[0].decode("utf-8"))
        self.assertEqual([r["id"] for r in extract.check_log(self.out)], ["m1", "m2"])
        self.assertEqual(file_state(self.out / extract.EXTRACT_LOG), before)
        manifest, converted = self.run_main()
        self.assertEqual(converted, [])
        self.assertEqual(manifest["kept"], ["m1", "m2"])

    def test_run_after_a_stop_copies_the_recovered_docling_file_to_the_extractions_folder(self):
        folder = self.tmp / "ext"
        folder.mkdir()
        (folder / "m1.json").write_text("{}", encoding="utf-8")
        self.add_markdown("m1", extraction="ext/m1.json")
        self.add_markdown("m2", "m3")
        manifest, converted = self.run_main(stop="m3.md", extractions=folder)
        self.assertIsNone(manifest)
        self.assertEqual(converted, ["m1.md", "m2.md", "m3.md"])
        stopped = (self.out / "docling" / "m1.json").read_bytes()
        self.assertEqual((folder / "m1.json").read_bytes(), b"{}")
        manifest, converted = self.run_main(extractions=folder)
        self.assertEqual(converted, ["m3.md"])
        self.assertEqual((manifest["kept"], manifest["extracted"]), (["m1", "m2"], ["m3"]))
        self.assertEqual((folder / "m1.json").read_bytes(), stopped)
        self.assertEqual((self.out / "docling" / "m1.json").read_bytes(), stopped)
        entries = {e["id"]: e for e in acquire.read_source_list(self.listing)}
        self.assertEqual({k: entries[k]["extraction"] for k in ("m1", "m2", "m3")},
                         {"m1": "ext/m1.json", "m2": "ext/m2.json", "m3": "ext/m3.json"})

    def test_log_without_a_line_that_does_not_parse_keeps_its_bytes(self):
        self.add_markdown("m1")
        self.run_main()
        before = file_state(self.out / extract.EXTRACT_LOG)
        extract.check_log(self.out)
        self.assertEqual(file_state(self.out / extract.EXTRACT_LOG), before)


if __name__ == "__main__":
    unittest.main()
