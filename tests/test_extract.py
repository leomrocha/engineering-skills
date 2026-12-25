"""Tests of kb/extract.py on a temporary folder: HTML, Markdown, the PDF metadata step, the plan, the windows,
the window files, the page conversion, the output check, the retry, the stitch, the recovery check and the
assembly."""
import contextlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import acquire  # noqa: E402
import extract  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
MARKDOWN = "---\ntitle: Doc B\npublisher: Org B\nedition: 2\n---\n# Head\n\nBody text.\n\n## Part\n\nMore text.\n"
TURTLE = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix dcterms: <http://purl.org/dc/terms/> .\n'
          '<http://c.example/onto> a owl:Ontology ; dcterms:title "Onto C" ; dcterms:publisher "Org C" ;\n'
          '  owl:versionInfo "3.0" .\n')


def make_pdf(path, pages, outline=(), title="Test PDF", crop_boxes=None):
    """Write a PDF file without a PDF library. pages: [(width, height, text)]. outline: [(title, page, children)];
    children has the same form."""
    objects = []

    def new():
        objects.append(b"")
        return len(objects)

    def put(number, body):
        objects[number - 1] = body.encode("latin-1") if isinstance(body, str) else body

    catalog, root, font, info = new(), new(), new(), new()
    put(font, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    put(info, f"<< /Title ({title}) /Author (Org P) >>")
    page_refs = []
    for page_index, (width, height, text) in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 {height - 72} Td ({text}) Tj ET".encode("latin-1")
        content = new()
        put(content, b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page = new()
        crop = f"/CropBox [{' '.join(str(value) for value in crop_boxes[page_index])}] " if crop_boxes else ""
        put(page, f"<< /Type /Page /Parent {root} 0 R /MediaBox [0 0 {width} {height}] {crop}"
                  f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>")
        page_refs.append(page)
    put(root, f"<< /Type /Pages /Kids [{' '.join(f'{n} 0 R' for n in page_refs)}] /Count {len(page_refs)} >>")

    def marks(entries, parent):
        numbers = [new() for _ in entries]
        for k, (name, page, children) in enumerate(entries):
            body = f"<< /Title ({name}) /Parent {parent} 0 R /Dest [{page_refs[page - 1]} 0 R /Fit]"
            if k:
                body += f" /Prev {numbers[k - 1]} 0 R"
            if k + 1 < len(numbers):
                body += f" /Next {numbers[k + 1]} 0 R"
            if children:
                first, last = marks(children, numbers[k])
                body += f" /First {first} 0 R /Last {last} 0 R /Count {len(children)}"
            put(numbers[k], body + " >>")
        return numbers[0], numbers[-1]

    if outline:
        outlines = new()
        first, last = marks(outline, outlines)
        put(outlines, f"<< /Type /Outlines /First {first} 0 R /Last {last} 0 R /Count {len(outline)} >>")
        put(catalog, f"<< /Type /Catalog /Pages {root} 0 R /Outlines {outlines} 0 R >>")
    else:
        put(catalog, f"<< /Type /Catalog /Pages {root} 0 R >>")
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        data += b"%010d 00000 n \n" % offset
    data += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, catalog, info, xref)
    Path(path).write_bytes(bytes(data))


def write_pdf_state(out, pdf, pages, short_pdf_pages, outline=(), page_sizes=None):
    """A manifest with one PDF entry `p` (without the metadata step) and its plan. page_sizes defaults to
    [612.0, 792.0] for each page. Returns the plan."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    record = {"path": str(pdf), "bytes": 0, "pages": pages,
              "page_sizes": page_sizes or [[612.0, 792.0]] * pages,
              "outline": list(outline), "info": {}}
    manifest = {"run_date": "2026-12-09", "files": [
        {"id": "p", "file": Path(pdf).name, "class": "docling", "source_sha256": "ab" * 32, "metadata": {},
         "docling": None, "tools": {}, "pdf": record}]}
    (out / "manifest.json").write_text(json.dumps(manifest))
    extract.plan(out, short_pdf_pages)
    return json.loads((out / "pdf" / "p" / "plan.json").read_text())


def prov(page, top=100):
    return [{"page_no": page, "bbox": {"l": 72, "t": top, "r": 300, "b": top + 12, "coord_origin": "TOPLEFT"},
             "charspan": [0, 10]}]


def text_item(text, page, label="text", top=100):
    provenance = prov(page, top)
    provenance[0]["charspan"] = [0, len(text)]
    return {"label": label, "text": text, "orig": text, "prov": provenance}


def write_output(window, texts, end, tables=(), pictures=(), empty_pages=(), start="window", sequence_end=False):
    """Write the agent output file of the window. texts, tables, pictures, end and empty_pages hold pages of the
    original PDF; the function writes them as pages of the window file, as an agent writes them."""
    data = {"producer": "model-x", "source_id": window["source_id"], "sequence": window["sequence"],
            "start_page": window["start_page"], "end_page": window["end_page"], "start": None, "end": end,
            "sequence_end": sequence_end, "texts": list(texts), "tables": list(tables), "pictures": list(pictures),
            "empty_pages": list(empty_pages), "not_found": []}
    data = extract.to_original(data, 1 - window["start_page"])
    data["start"] = window["start"] if start == "window" else start
    Path(window["output"]).write_text(json.dumps(data))
    return data


def make_sources(tmp, with_pdf=True):
    """Source files and the source list in the temporary folder tmp. Returns (list file, out folder)."""
    base = Path(tmp)
    src = base / "src"
    src.mkdir()
    shutil.copy(FIX / "extract_fixture.html", src / "a.html")
    (src / "b.md").write_text(MARKDOWN, encoding="utf-8")
    (src / "c.ttl").write_text(TURTLE, encoding="utf-8")
    (src / "D.java").write_text("class D {}\n", encoding="utf-8")
    entries = [dict(id="a", path="src/a.html", publisher="Org A", licence="CC-BY"),
               dict(id="b", path="src/b.md"),
               dict(id="c", path="src/c.ttl"),
               dict(id="D", path="src/D.java", title="Java file")]
    if with_pdf:
        shutil.copy(FIX / "image_only.pdf", src / "scan.pdf")
        entries.append(dict(id="scan", path="src/scan.pdf", title="Scan"))
    listing = base / "sources.jsonl"
    acquire.write_source_list(listing, entries)
    return listing, base / "out"


def invalid_lines(out):
    """The lines of OUT/extract-log.jsonl with the invalid source mark, as dicts in file order."""
    lines = [json.loads(line) for line in (Path(out) / extract.EXTRACT_LOG).read_text().splitlines()]
    return [line for line in lines if line["status"] == acquire.INVALID_SOURCE]


class ExtractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()  # main resolves each source path, for example /var to /private/var

    def batch_command(self, *args):
        import build
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(build.main(list(map(str, args))), 0)
        return json.loads(out.getvalue())

    def test_batch_unsupported_evidence_and_independent_text(self):
        import load_sources
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id=kind, path="paper." + kind) for kind in ("java", "jsp", "txt")])
        for kind in ("java", "jsp", "txt"):
            (self.tmp / ("paper." + kind)).write_text("A source sentence.")
            root = self.tmp / kind
            args = ("prepare-batch", "--source-list", listing, "--source-id", kind, "--out", root,
                    "--kb-revision", "test")
            result = self.batch_command(*args)
            if kind == "txt":
                self.assertGreater(result["span_count"], 0)
                self.assertEqual(result["extraction_errors"], [])
                continue
            self.assertEqual(result["extraction_status"], "unsupported")
            self.assertIn("." + kind, result["extraction_errors"][0]["reason"])
            self.assertEqual(self.batch_command(*args), result)
            path = root / "review.json"
            review = json.loads(path.read_text())
            self.assertEqual(review["evidence_gaps"], result["extraction_errors"])
            review["evidence_gaps"] = []
            path.write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError, "unsupported extraction"):
                load_sources.mark_batch_ready(root)
            self.assertEqual(self.batch_command(*args), result)
            self.assertEqual(json.loads(path.read_text())["evidence_gaps"], result["extraction_errors"])

    def test_reported_semantic_error_retries_and_span_coverage(self):
        listing = self.tmp / "sources.jsonl"
        make_pdf(self.tmp / "paper.pdf", [(612, 792, "Source.") for _ in range(4)])
        acquire.write_source_list(listing, [dict(id="paper", path="paper.pdf")])
        root = self.tmp / "batch"
        prepared = self.batch_command("prepare-batch", "--source-list", listing, "--source-id", "paper",
                                      "--out", root, "--kb-revision", "test", "--pdf-pages", "2-4")
        first = prepared["pdf_windows"][0]
        self.assertEqual(first["semantic_classification"], "unverified")
        text = text_item("Footer", 2, "code")
        text["prov"][0]["charspan"] = [0, 7]
        data = write_output(first, [text], {"page": 2, "text": "Footer"})
        data["source_review_errors"] = ["texts[0] footer labelled code"]
        original = Path(first["output"])
        original.write_text(json.dumps(data))
        before = original.read_bytes()
        retry = self.batch_command("advance-batch-pdf", "--batch", root)["pdf_windows"][0]
        self.assertIn("footer labelled code", str(retry["retry_defects"]))
        self.assertIn("texts[0].prov[0].charspan", str(retry["retry_defects"]))
        items = [text_item("Opening.", 2), text_item("Scope", 2, "section_header"),
                 dict(text_item("state-operator", 3), orig="state-\noperator")]
        write_output(retry, items, {"page": 3, "text": "state-operator"})
        following = self.batch_command("advance-batch-pdf", "--batch", root)["pdf_windows"][0]
        joined = dict(text_item("numericindifferent", 4), orig="numeric-\nindifferent")
        write_output(following, [text_item("Continuation.", 3, top=150), joined],
                     {"page": 4, "text": joined["text"]}, sequence_end=True)
        done = self.batch_command("advance-batch-pdf", "--batch", root)
        self.assertEqual(done["status"], "prepared")
        self.assertEqual(done["semantic_classification"], "unverified")
        self.assertEqual(original.read_bytes(), before)
        spans = json.loads((root / "out/spans/paper.json.spans.json").read_text())["spans"]
        self.assertEqual(spans[0]["physical_pages"], [2])
        self.assertEqual(spans[0]["locator"], "(front matter)")
        self.assertEqual(spans[0]["physical_locator"], "PDF physical page 2")
        self.assertEqual(spans[1]["physical_pages"], [2, 3, 4])
        self.assertEqual(done["extraction"]["pdf_gaps"]["hyphen_review"],
                         [{"item": "#/texts/4", "pages": [4], "printed": "numeric-indifferent",
                           "join": "numericindifferent"}])

    def test_single_text_provenance_character_count_and_split_item(self):
        valid = text_item("式𝑄", 1)
        invalid = text_item("1 Introduction", 1, "section_header")
        invalid["prov"][0]["charspan"] = [0, 15]
        split = text_item("ab", 1)
        split["prov"][0]["charspan"] = [0, 1]
        split["prov"].append(dict(prov(2)[0], charspan=[1, 2]))
        data = dict(texts=[valid, invalid, split], tables=[], pictures=[])
        self.assertEqual(extract.check_items(data), ["texts[1].prov[0].charspan: expected [0, 14], got [0, 15]"])
        split["prov"][1]["page_no"] = 1
        self.assertIn("texts[2].prov: expected one entry per page", extract.check_items(data))

    def test_html_markdown_structured_and_unsupported(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        before = listing.read_bytes()
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network call")):
            manifest = extract.main(listing, out)
        self.assertEqual(listing.read_bytes(), before)
        entries = {e["id"]: e for e in manifest["files"]}
        self.assertEqual({k: v["class"] for k, v in entries.items()},
                         {"a": "docling", "b": "docling", "c": "structured", "D": "unsupported"})
        html = json.loads((out / "docling" / "a.json").read_text())
        self.assertIn("The first paragraph.", [t["text"] for t in html["texts"]])
        self.assertNotIn("hidden()", json.dumps(html))
        md = json.loads((out / "docling" / "b.json").read_text())
        self.assertIn("Head", [t["text"] for t in md["texts"]])
        self.assertEqual(sorted(p.name for p in (out / "docling").iterdir()), ["a.json", "b.json"])
        self.assertIsNone(entries["c"]["docling"])
        self.assertEqual(entries["c"]["metadata"]["title"], "Onto C")
        self.assertEqual((entries["b"]["metadata"]["title"], entries["b"]["metadata"]["edition"]), ("Doc B", "2"))
        self.assertEqual((entries["a"]["metadata"]["publisher"], entries["a"]["metadata"]["licence"]),
                         ("Org A", "CC-BY"))
        self.assertEqual(entries["D"]["metadata"]["title"], "Java file")
        self.assertEqual(entries["a"]["docling_sha256"], extract.sha256_file(out / "docling" / "a.json"))

    def test_missing_file_of_an_entry_gets_the_invalid_source_mark_and_the_run_continues(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        missing = self.tmp / "src" / "b.md"
        missing.unlink()
        before = listing.read_bytes()
        manifest = extract.main(listing, out)
        self.assertEqual(listing.read_bytes(), before)
        self.assertEqual(sorted(e["id"] for e in manifest["files"]), ["D", "a", "c"])
        self.assertFalse((out / "docling" / "b.json").exists())
        lines = invalid_lines(out)
        self.assertEqual([(r["id"], r["status"], r["reason"], r["path"]) for r in lines],
                         [("b", "invalid-source", "file missing", str(missing))])

    def test_empty_file_gets_the_invalid_source_mark_in_the_source_list_and_the_log(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        empty = self.tmp / "src" / "e.html"
        empty.write_bytes(b"")
        with mock.patch.object(acquire.urllib.request, "build_opener", side_effect=AssertionError("network call")):
            result = acquire.fetch("https://publisher.example/e.html", empty, listing, "e")
        self.assertEqual((result["entry"]["status"], result["entry"]["reason"]), ("invalid-source", "empty file"))
        marked = {e["id"]: e for e in acquire.read_source_list(listing)}["e"]
        self.assertEqual((marked["status"], marked["reason"], marked["sha256"]),
                         ("invalid-source", "empty file", None))
        (self.tmp / "src" / "f.md").write_bytes(b"")
        entries = acquire.read_source_list(listing) + [dict(id="f", path="src/f.md")]
        acquire.write_source_list(listing, entries)
        before = listing.read_bytes()
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network call")):
            manifest = extract.main(listing, out)
        self.assertEqual(listing.read_bytes(), before)
        self.assertEqual(sorted(e["id"] for e in manifest["files"]), ["D", "a", "b", "c"])
        lines = invalid_lines(out)
        self.assertEqual([(r["id"], r["status"], r["reason"]) for r in lines],
                         [("e", "invalid-source", "empty file"), ("f", "invalid-source", "empty file")])
        self.assertEqual(lines[0]["path"], str(empty))

    def test_404_response_gives_exit_code_2_and_the_same_mark_in_the_extraction_log(self):
        # Command kb/acquire.py: an HTTP status 404 gives the entry the invalid source mark and exit code 2.
        # Command kb/extract.py: the entry gets one log line with the same mark and reason, and no manifest entry.
        listing, out = make_sources(self.tmp, with_pdf=False)
        missing = self.tmp / "src" / "g.html"
        url = "https://publisher.example/g.html"

        class MissingPage:
            def open(self, address, timeout):
                raise acquire.urllib.error.HTTPError(address, 404, "Not Found", None, None)

        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(acquire.urllib.request, "build_opener", return_value=MissingPage()), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), \
                self.assertRaises(SystemExit) as stop:
            acquire.main([url, "--path", str(missing), "--source-list", str(listing), "--id", "g"])
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual(json.loads(stderr.getvalue()), {"error": "invalid-source: HTTP status 404"})
        self.assertEqual(json.loads(stdout.getvalue())["entry"]["status"], "invalid-source")
        self.assertFalse(missing.exists())
        marked = {e["id"]: e for e in acquire.read_source_list(listing)}["g"]
        self.assertEqual((marked["status"], marked["reason"], marked["sha256"]),
                         ("invalid-source", "HTTP status 404", None))
        before = listing.read_bytes()
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network call")):
            manifest = extract.main(listing, out)
        self.assertEqual(listing.read_bytes(), before)
        self.assertEqual(sorted(e["id"] for e in manifest["files"]), ["D", "a", "b", "c"])
        lines = invalid_lines(out)
        self.assertEqual([(r["id"], r["status"], r["reason"], r["path"]) for r in lines],
                         [("g", "invalid-source", "HTTP status 404", str(missing))])

    def test_extraction_run_adds_the_location_of_each_extraction_to_its_entry(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        before = acquire.read_source_list(listing)
        folder = self.tmp / "sources" / "kb-a"
        extract.main(listing, out, folder)
        entries = {e["id"]: e for e in acquire.read_source_list(listing)}
        self.assertEqual({k: v["extraction"] for k, v in entries.items()},
                         {"a": "sources/kb-a/a.json", "b": "sources/kb-a/b.json", "c": None, "D": None})
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["a.json", "b.json"])
        for source_id in ("a", "b"):
            location = listing.parent / entries[source_id]["extraction"]
            self.assertEqual(location.read_bytes(), (out / "docling" / f"{source_id}.json").read_bytes())
        for entry in before:
            self.assertEqual({k: v for k, v in entries[entry["id"]].items() if k != "extraction"},
                             {k: v for k, v in entry.items() if k != "extraction"})

    def test_record_extractions_writes_the_location_of_a_pdf_extraction_and_rejects_an_unknown_id(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        document = self.tmp / "p.json"
        document.write_text('{"name": "p"}\n', encoding="utf-8")
        folder = self.tmp / "sources" / "kb-a"
        self.assertEqual(extract.record_extractions(listing, {"c": document}, folder), {"c": "sources/kb-a/c.json"})
        entries = {e["id"]: e for e in acquire.read_source_list(listing)}
        self.assertEqual(entries["c"]["extraction"], "sources/kb-a/c.json")
        self.assertIsNone(entries["a"]["extraction"])
        self.assertEqual((folder / "c.json").read_bytes(), document.read_bytes())
        with self.assertRaisesRegex(ValueError, "no entry with the id x"):
            extract.record_extractions(listing, {"x": document}, folder)

    def test_kb_extractions_reads_the_key_of_kb_json_relative_to_the_kb_folder(self):
        folder = self.tmp / "kb" / "kb-a"
        folder.mkdir(parents=True)
        default = Path.cwd() / "_local" / "sources" / "kb-a"
        self.assertEqual(extract.kb_extractions(folder), default)
        (folder / extract.KB_FILE).write_text(json.dumps({"domain": "kb-a"}))
        self.assertEqual(extract.kb_extractions(folder), default)
        (folder / extract.KB_FILE).write_text(json.dumps({"domain": "kb-a", "extractions": "../../sources/kb-a"}))
        self.assertEqual(extract.kb_extractions(folder), (self.tmp / "sources" / "kb-a").absolute())
        for value in ("", " ", 5):
            (folder / extract.KB_FILE).write_text(json.dumps({"extractions": value}))
            with self.assertRaisesRegex(ValueError, "key extractions"):
                extract.kb_extractions(folder)

    def test_kb_json_of_the_ontology_engineering_kb_names_the_sources_folder(self):
        self.assertEqual(extract.kb_extractions(ROOT / "kb" / "ontology-engineering"),
                         ROOT / "sources" / "ontology-engineering")

    def test_assembly_of_a_pdf_adds_the_location_of_its_extraction_to_its_entry(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, "Page one"), (612, 792, "Page two")])
        write_pdf_state(out, pdf, 2, 2)
        window = extract.next_windows(out, 2)[0]
        write_output(window, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."}, sequence_end=True)
        self.assertEqual(extract.check_output(window), [])
        extract.record_result(window, [])
        extract.stitch(out, "p")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="p", path="p.pdf", title="PDF P"), dict(id="q", path="q.md")])
        folder = self.tmp / "sources" / "kb-a"
        extract.assemble(out, "p", listing, folder)
        entries = {e["id"]: e for e in acquire.read_source_list(listing)}
        self.assertEqual(entries["p"]["extraction"], "sources/kb-a/p.json")
        self.assertIsNone(entries["q"]["extraction"])
        self.assertEqual(entries["p"]["title"], "PDF P")
        self.assertEqual((folder / "p.json").read_bytes(), (out / "docling" / "p.json").read_bytes())
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["p.json"])

    def test_metadata_step_of_a_pdf(self):
        listing, out = make_sources(self.tmp)
        pdf = self.tmp / "src" / "p.pdf"
        make_pdf(pdf, [(612, 792, "First page"), (612, 792, "Second page"), (400, 600, "Third page")],
                 [("Chapter 1", 1, [("Part 1.1", 2, [])]), ("Chapter 2", 3, [])])
        entries = acquire.read_source_list(listing) + [dict(id="p", path="src/p.pdf")]
        acquire.write_source_list(listing, entries)
        manifest = extract.main(listing, out)
        entry = {e["id"]: e for e in manifest["files"]}["p"]
        record = entry["pdf"]
        self.assertEqual(record["bytes"], pdf.stat().st_size)
        self.assertEqual(record["pages"], 3)
        self.assertEqual(record["page_sizes"], [[612.0, 792.0], [612.0, 792.0], [400.0, 600.0]])
        self.assertEqual(record["page_boxes"][0], {"crop_box": [0.0, 0.0, 612.0, 792.0],
                                                    "media_box": [0.0, 0.0, 612.0, 792.0]})
        self.assertEqual(record["outline"], [{"title": "Chapter 1", "level": 1, "page": 1},
                                             {"title": "Part 1.1", "level": 2, "page": 2},
                                             {"title": "Chapter 2", "level": 1, "page": 3}])
        self.assertEqual(record["info"]["Title"], "Test PDF")
        self.assertEqual(record["info"]["Author"], "Org P")
        self.assertEqual(record["path"], str(pdf))
        self.assertIsNone(entry["docling"])
        self.assertNotIn("page_classes", entry)
        self.assertFalse((out / "docling" / "p.json").exists())
        self.assertFalse((out / "docling" / "scan.json").exists())
        scan = {e["id"]: e for e in manifest["files"]}["scan"]["pdf"]
        self.assertEqual((scan["pages"], scan["page_sizes"][0], scan["outline"]), (3, [425.0, 550.0], []))
        self.assertFalse((out / "ocr").exists())

    def test_pdf_window_contract_carries_nonzero_inset_cropbox_frame(self):
        listing, out = make_sources(self.tmp)
        pdf = self.tmp / "src" / "inset.pdf"
        make_pdf(pdf, [(612.283, 858.898, "Inset page")], crop_boxes=[[8.504, 8.504, 603.779, 850.394]])
        acquire.write_source_list(listing, [dict(id="inset", path="src/inset.pdf")])
        manifest = extract.main(listing, out)
        page = manifest["files"][0]["pdf"]
        self.assertEqual(page["page_boxes"][0]["crop_box"], [8.504, 8.504, 603.779, 850.394])
        extract.plan(out)
        window = extract.open_windows(out)[0]
        self.assertEqual(window["page_boxes"], page["page_boxes"])
        self.assertEqual(window["page_sizes"], [[595.275, 841.89]])
        import pypdfium2
        cropped = pypdfium2.PdfDocument(window["window_file"])
        try:
            self.assertEqual([round(float(value), 3) for value in cropped[0].get_cropbox()],
                             [8.504, 8.504, 603.779, 850.394])
        finally:
            cropped.close()

    def test_pdf_metadata_resolves_parent_components_before_window_paths(self):
        source_dir = self.tmp / "inputs"
        batch_dir = self.tmp / "worker"
        source_dir.mkdir()
        batch_dir.mkdir()
        pdf = source_dir / "p.pdf"
        make_pdf(pdf, [(612, 792, "Page text")])
        listing = batch_dir / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="p", path="../inputs/p.pdf")])
        out = batch_dir / "out"
        manifest = extract.main(listing, out)
        record = manifest["files"][0]["pdf"]
        self.assertEqual(record["path"], str(pdf.resolve()))
        self.assertNotIn("..", Path(record["path"]).parts)
        extract.plan(out)
        windows = extract.open_windows(out)
        self.assertEqual(len(windows), 1)
        self.assertTrue(Path(windows[0]["window_file"]).is_file())

    def test_plan_of_short_and_long_pdfs(self):
        def record(pages, outline=()):
            return {"pages": pages, "outline": list(outline)}

        self.assertEqual(extract.sequences(record(4), 4), [{"sequence": 1, "start_page": 1, "end_page": 4}])
        self.assertEqual(extract.sequences(record(10), 4), [{"sequence": 1, "start_page": 1, "end_page": 10}])
        outline = [{"title": "Ch 1", "level": 1, "page": 2}, {"title": "Ch 1.1", "level": 2, "page": 3},
                   {"title": "Ch 2", "level": 1, "page": 6}, {"title": "Ch 3", "level": 1, "page": 9},
                   {"title": "No page", "level": 1, "page": None}]
        self.assertEqual([(s["start_page"], s["end_page"]) for s in extract.sequences(record(10, outline), 4)],
                         [(1, 1), (2, 5), (6, 8), (9, 10)])
        self.assertEqual(len(extract.sequences(record(4, outline), 4)), 1)
        plan = write_pdf_state(self.tmp / "out", self.tmp / "p.pdf", 10, 4, outline[2:4])
        self.assertEqual([(s["sequence"], s["start_page"], s["end_page"]) for s in plan["sequences"]],
                         [(1, 1, 5), (2, 6, 8), (3, 9, 10)])
        self.assertEqual((plan["source_id"], plan["short_pdf_pages"]), ("p", 4))
        with self.assertRaises(ValueError):
            extract.plan(self.tmp / "out", 0)

    def test_next_windows_hold_at_most_n_pages(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4)
        windows = extract.next_windows(out, 4)
        self.assertEqual(windows, [{"source_id": "p", "sequence": 1, "attempt": 1,
                                    "start_page": 1, "end_page": 4, "start": None,
                                    "window_file": str(out / "pdf" / "p" / "windows" / "000001-000004_p.pdf"),
                                    "output": str(out / "pdf" / "p" / "1-1-1.json"),
                                    "prompt": "skills/knowledge-curation/agents/pdf.md",
                                    "semantic_classification": "unverified", "retry_defects": [],
                                    "sequence_end_page": None, "page_sizes": [[612.0, 792.0]] * 4,
                                    "page_boxes": [None] * 4}])
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4, [{"title": "A", "level": 1, "page": 1},
                                                          {"title": "B", "level": 1, "page": 8}])
        self.assertEqual([(w["sequence"], w["start_page"], w["end_page"]) for w in extract.next_windows(out, 4)],
                         [(1, 1, 4), (2, 8, 10)])
        write_pdf_state(out, self.tmp / "p.pdf", 3, 4)
        self.assertEqual([(w["start_page"], w["end_page"]) for w in extract.next_windows(out, 4)], [(1, 3)])

    def test_check_output_finds_schema_continuity_and_coverage_defects(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4)
        window = extract.next_windows(out, 4)[0]
        texts = [text_item("Scope", 1, "section_header"), text_item("The pump moves water.", 1),
                 text_item("The valve stops the flow.", 3)]
        table = {"data": {"table_cells": [{"text": "a", "start_row_offset_idx": 0, "end_row_offset_idx": 1,
                                           "start_col_offset_idx": 0, "end_col_offset_idx": 1}],
                          "num_rows": 1, "num_cols": 1}, "prov": prov(2), "captions": [{"$ref": "#/texts/1"}]}
        picture = {"prov": prov(2, 300), "meta": {"description": {"text": "A pump", "created_by": "model-x"}}}
        end = {"page": 3, "text": "stops the flow."}
        write_output(window, texts, end, [table], [picture])
        self.assertEqual(extract.check_output(window), [])
        # schema: a text item without orig, a missing key
        write_output(window, [dict(texts[0]), {"label": "text", "text": "x", "prov": prov(1)}], end)
        self.assertTrue(any("TextItem" in d for d in extract.check_output(window)))
        data = write_output(window, texts, end, [table], [picture])
        del data["empty_pages"]
        Path(window["output"]).write_text(json.dumps(data))
        self.assertEqual(extract.check_output(window), ["1-1-1.json: no key empty_pages"])
        # continuity: another start, an end text that is not the end of the last text item, an end outside
        write_output(window, texts, end, [table], [picture], start={"page": 1, "text": "x"})
        self.assertTrue(any(d.startswith("start") for d in extract.check_output(window)))
        write_output(window, texts, {"page": 3, "text": "moves water."}, [table], [picture])
        self.assertTrue(any(d.startswith("end text") for d in extract.check_output(window)))
        write_output(window, texts, {"page": 5, "text": "stops the flow."}, [table], [picture])
        self.assertTrue(any("outside the window" in d for d in extract.check_output(window)))
        # coverage: page 2 without item and without empty_pages entry; empty_pages covers it
        write_output(window, texts, end)
        self.assertEqual(extract.check_output(window), ["page 2 has no item and is not listed in empty_pages"])
        write_output(window, texts, end, empty_pages=[2])
        self.assertEqual(extract.check_output(window), [])

    def test_pdf_handoff_prompt_and_docling_provenance_fields(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, "A.")])
        write_pdf_state(out, pdf, 1, 1)
        window = extract.next_windows(out)[0]

        prompt = Path(window["prompt"])
        if not prompt.is_absolute():
            prompt = ROOT / prompt
        content = prompt.read_text()
        common_fields = content.split("11. **Common item fields**", 1)[1].split(
            "12. **Text item fields**", 1)[0]
        self.assertIn("Put these three fields inside each entry", common_fields)
        for field in ("page_no", "bbox", "charspan"):
            self.assertRegex(common_fields, rf"(?m)^  - `{field}`:")
        self.assertIn("Do not put these keys at item root", common_fields)
        self.assertIn("strict `DoclingDocument` validation rejects them as extra item fields", common_fields)

        write_output(window, [text_item("A.", 1)], {"page": 1, "text": "A."}, sequence_end=True)
        self.assertEqual(extract.check_output(window), [])

        for field, value in (("page_no", 1), ("bbox", prov(1)[0]["bbox"]), ("charspan", [0, 2])):
            with self.subTest(root_field=field):
                data = write_output(window, [text_item("A.", 1)], {"page": 1, "text": "A."}, sequence_end=True)
                data["texts"][0][field] = value
                Path(window["output"]).write_text(json.dumps(data))
                diagnostics = extract.check_output(window)
                self.assertEqual(len(diagnostics), 1)
                self.assertIn(f"texts[0].{field}: Extra inputs are not permitted", diagnostics[0])
                self.assertIn(f"put at texts[0].prov[].{field}", diagnostics[0])

    def test_record_result_retry_and_failed_start_page(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4)
        window = extract.next_windows(out, 4)[0]
        # attempt 1 fails: retry with one page fewer from the same point
        extract.record_result(window, ["defect 1"])
        retry = extract.next_windows(out, 4)[0]
        self.assertEqual((retry["attempt"], retry["start_page"], retry["end_page"], retry["start"]), (2, 1, 3, None))
        self.assertEqual(Path(retry["output"]).name, "1-1-2.json")
        # attempt 2 fails: page 1 fails, the next window starts at page 2 with no cursor
        state = extract.record_result(retry, ["defect 2"])
        self.assertEqual(state["failed_pages"], [{"page": 1, "defects": ["defect 1", "defect 2"]}])
        following = extract.next_windows(out, 4)[0]
        self.assertEqual((following["attempt"], following["start_page"], following["end_page"],
                          following["start"]), (1, 2, 5, None))
        # an accepted window: the next window starts at the end cursor
        write_output(following, [text_item("Text two.", 2), text_item("Text three.", 3)],
                     {"page": 3, "text": "Text three."})
        extract.record_result(following, extract.check_output(following))
        cursor = extract.next_windows(out, 4)[0]
        self.assertEqual((cursor["start_page"], cursor["end_page"], cursor["start"]),
                         (3, 6, {"page": 1, "text": "Text three."}))
        with self.assertRaises(ValueError):
            extract.record_result(following, [])

    def test_record_result_pre_page_retry_and_output_names(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 1)
        # a one-page window without a page before it: no changed window, page 1 fails
        first = extract.next_windows(out, 1)[0]
        self.assertEqual((first["start_page"], first["end_page"]), (1, 1))
        state = extract.record_result(first, ["defect"])
        self.assertEqual([f["page"] for f in state["failed_pages"]], [1])
        # a one-page window with a page before it: retry with the pre-page and the same cursor (none)
        second = extract.next_windows(out, 1)[0]
        self.assertEqual((second["start_page"], second["end_page"]), (2, 2))
        extract.record_result(second, ["defect"])
        retry = extract.next_windows(out, 1)[0]
        self.assertEqual((retry["attempt"], retry["start_page"], retry["end_page"], retry["start"]),
                         (2, 1, 2, None))
        self.assertEqual(Path(retry["output"]).name, "1-1-2.json")
        # the next window starts on a page whose output name the sequence used: it gets another output name
        write_output(retry, [text_item("One.", 1), text_item("Two.", 2)], {"page": 2, "text": "Two."})
        extract.record_result(retry, extract.check_output(retry))
        following = extract.next_windows(out, 1)[0]
        self.assertEqual((following["start_page"], following["start"]), (2, {"page": 1, "text": "Two."}))
        self.assertEqual(Path(following["output"]).name, "1-2-1-2.json")
        write_output(following, [text_item("Two more.", 2)], {"page": 2, "text": "Two more."})
        extract.record_result(following, extract.check_output(following))
        self.assertEqual(Path(extract.next_windows(out, 1)[0]["output"]).name, "1-2-1-3.json")

    def test_one_page_window_and_its_retry_fail_the_page_and_the_next_window_starts_at_the_next_page(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 1)
        extract.record_result(extract.next_windows(out, 1)[0], ["defect 0"])
        window = extract.next_windows(out, 1)[0]
        self.assertEqual((window["attempt"], window["start_page"], window["end_page"]), (1, 2, 2))
        extract.record_result(window, ["defect 1"])
        retry = extract.next_windows(out, 1)[0]
        self.assertEqual((retry["attempt"], retry["start_page"], retry["end_page"]), (2, 1, 2))
        state = extract.record_result(retry, ["defect 2"])
        self.assertEqual(state["failed_pages"][-1], {"page": 2, "defects": ["defect 1", "defect 2"]})
        following = extract.next_windows(out, 1)[0]
        self.assertEqual((following["attempt"], following["start_page"], following["end_page"],
                          following["start"]), (1, 3, 3, None))

    def test_sequence_ends_only_when_the_agent_output_states_sequence_end(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 2)
        w1 = extract.next_windows(out, 2)[0]
        # sequence_end true in a window without the last page of the sequence: a defect
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."}, sequence_end=True)
        self.assertTrue(any(d.startswith("sequence_end is true") for d in extract.check_output(w1)))
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."}, sequence_end="yes")
        self.assertIn("sequence_end: no boolean", extract.check_output(w1))
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."})
        extract.record_result(w1, extract.check_output(w1))
        # the end cursor lies on the last page of the sequence, sequence_end false: the next window starts at the cursor
        w2 = extract.next_windows(out, 2)[0]
        write_output(w2, [text_item("B2.", 2, top=200), text_item("C.", 3)], {"page": 3, "text": "C."})
        state = extract.record_result(w2, extract.check_output(w2))
        self.assertFalse(state["ended"])
        w3 = extract.next_windows(out, 2)[0]
        self.assertEqual((w3["start_page"], w3["end_page"], w3["start"]), (3, 3, {"page": 1, "text": "C."}))
        write_output(w3, [text_item("D.", 3, top=200)], {"page": 3, "text": "D."}, sequence_end=True)
        state = extract.record_result(w3, extract.check_output(w3))
        self.assertTrue(state["ended"])
        self.assertEqual(extract.next_windows(out, 2), [])

    def test_sequence_end_page_lets_the_agent_end_the_sequence_with_no_failed_page(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 2)
        w1 = extract.next_windows(out, 2)[0]
        self.assertEqual((w1["start_page"], w1["end_page"], w1["sequence_end_page"]), (1, 2, None))
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."})
        extract.record_result(w1, extract.check_output(w1))
        # the window file holds pages 2 and 3 of the PDF: page 3 of the PDF counts 2 in the window file
        w2 = extract.next_windows(out, 2)[0]
        self.assertEqual((w2["start_page"], w2["end_page"], w2["sequence_end_page"]), (2, 3, 2))
        write_output(w2, [text_item("B2.", 2, top=200), text_item("C.", 3)], {"page": 3, "text": "C."},
                     sequence_end=True)
        self.assertEqual(extract.check_output(w2), [])
        state = extract.record_result(w2, [])
        self.assertTrue(state["ended"])
        self.assertEqual(state["failed_pages"], [])
        self.assertEqual(extract.next_windows(out, 2), [])

    def test_page_sizes_of_a_window_equal_the_manifest_sizes(self):
        out = self.tmp / "out"
        sizes = [[612.0, 792.0], [595.0, 842.0], [842.0, 595.0], [500.0, 700.0], [300.5, 400.25]]
        write_pdf_state(out, self.tmp / "p.pdf", 5, 2, page_sizes=sizes)
        w1 = extract.next_windows(out, 2)[0]
        self.assertEqual(w1["page_sizes"], sizes[0:2])
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."})
        extract.record_result(w1, extract.check_output(w1))
        w2 = extract.next_windows(out, 2)[0]
        self.assertEqual((w2["start_page"], w2["end_page"]), (2, 3))
        self.assertEqual(w2["page_sizes"], sizes[1:3])
        manifest = json.loads((out / "manifest.json").read_text())
        record = manifest["files"][0]["pdf"]
        self.assertEqual(w2["page_sizes"], record["page_sizes"][w2["start_page"] - 1:w2["end_page"]])

    def test_pre_page_retry_keeps_the_cursor(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 2)
        w1 = extract.next_windows(out, 2)[0]
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."})
        extract.record_result(w1, extract.check_output(w1))
        w2 = extract.next_windows(out, 2)[0]
        write_output(w2, [text_item("B2.", 2, top=200), text_item("C.", 3)], {"page": 3, "text": "C."})
        extract.record_result(w2, extract.check_output(w2))
        w3 = extract.next_windows(out, 2)[0]
        extract.record_result(w3, ["defect"])
        # the window file starts one page before the cursor page: the cursor page counts 2 in the window file
        retry = extract.next_windows(out, 2)[0]
        self.assertEqual((retry["attempt"], retry["start_page"], retry["end_page"], retry["start"]),
                         (2, 2, 3, {"page": 2, "text": "C."}))
        # an end cursor on the pre-page lies before the start cursor page
        write_output(retry, [text_item("B.", 2)], {"page": 2, "text": "B."})
        self.assertTrue(any("before the start cursor page" in d for d in extract.check_output(retry)))
        # the output of the retry starts at the cursor: the stitch finds no overlap
        write_output(retry, [text_item("D.", 3, top=200)], {"page": 3, "text": "D."}, sequence_end=True)
        self.assertEqual(extract.check_output(retry), [])
        state = extract.record_result(retry, [])
        self.assertTrue(state["ended"])
        self.assertEqual(state["accepted"][-1]["start"], {"page": 3, "text": "C."})
        with mock.patch.object(extract, "failed_page_text", return_value=[]):
            self.assertEqual(extract.stitch(out, "p")["overlaps"], [])

    def test_failed_page_text_stitch_recovery_and_assembly(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, "Page one"), (612, 792, "Page two text"), (612, 792, "Page three")])
        write_pdf_state(out, pdf, 3, 2)
        # window 1-2 accepted
        w1 = extract.next_windows(out, 2)[0]
        write_output(w1, [text_item("Scope", 1, "section_header"), text_item("A.", 1), text_item("B.", 2)],
                     {"page": 2, "text": "B."})
        extract.record_result(w1, extract.check_output(w1))
        # window 2-3 with cursor fails, retry 2-2 fails: page 2 fails
        w2 = extract.next_windows(out, 2)[0]
        extract.record_result(w2, ["defect"])
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        # window 3-3 fails, retry with the pre-page 2-3 is accepted and repeats B on page 2
        w3 = extract.next_windows(out, 2)[0]
        self.assertEqual((w3["start_page"], w3["end_page"]), (3, 3))
        extract.record_result(w3, ["defect"])
        w4 = extract.next_windows(out, 2)[0]
        self.assertEqual((w4["attempt"], w4["start_page"], w4["end_page"], w4["start"]), (2, 2, 3, None))
        write_output(w4, [text_item("B.", 2), text_item("C.", 2, top=200), text_item("D.", 3)],
                     {"page": 3, "text": "D."}, sequence_end=True)
        extract.record_result(w4, extract.check_output(w4))
        self.assertEqual(extract.next_windows(out, 2), [])
        failed = extract.failed_page_text(out, "p")
        self.assertEqual([f["page"] for f in failed], [2])
        self.assertIn("Page two text", failed[0]["text"])
        result = extract.stitch(out, "p")
        self.assertEqual(result["dropped"], {w4["output"]: {"texts": [0]}})
        self.assertEqual([(o["pages"], o["dropped"], o["resolved"]) for o in result["overlaps"]], [([2], 1, True)])
        recovery = extract.recovery_input(out, "p")
        window_file = out / "pdf" / "p" / "windows" / "000001-000003_p.pdf"
        before = out / "pdf" / "p" / "windows" / "000001-000003_p.1.before.json"
        self.assertEqual(recovery["outputs"], [{"failed_page": 2, "before": str(before), "after": None,
                                                "window_file": str(window_file), "start_page": 1, "end_page": 3,
                                                "window_pages": [2], "page_sizes": [[612.0, 792.0]] * 3,
                                                "page_boxes": [None] * 3}])
        self.assertNotIn("pdf", recovery)
        self.assertNotIn("stitch", recovery)
        self.assertNotIn(str(pdf), json.dumps(recovery))
        self.assertEqual(recovery["prompt"], "skills/knowledge-curation/agents/pdf-recovery.md")
        self.assertEqual(recovery["output"], str(out / "pdf" / "p" / "recovery.json"))
        # assembly without a recovery output: the failed page goes into pdf_gaps
        gaps = extract.assemble(out, "p")
        self.assertEqual([f["page"] for f in gaps["failed_pages"]], [2])
        from docling_core.types.doc import DoclingDocument
        target = out / "docling" / "p.json"
        document = DoclingDocument.model_validate(json.loads(target.read_text()))
        self.assertEqual([t.text for t in document.texts], ["Scope", "A.", "B.", "C.", "D."])
        self.assertEqual(document.texts[0].meta.pdf__producer, "model-x")
        self.assertEqual(sorted(document.pages), [1, 2, 3])
        entry = json.loads((out / "manifest.json").read_text())["files"][0]
        self.assertEqual((entry["docling"], entry["docling_sha256"]), ("docling/p.json", extract.sha256_file(target)))
        self.assertEqual(entry["pdf_gaps"], gaps)
        # recovery output with a defect, then a valid recovery output that gives page 2
        (out / "pdf" / "p" / "recovery.json").write_text(json.dumps({"producer": "model-y", "source_id": "p"}))
        self.assertTrue(extract.check_recovery(out, "p"))
        recovered = dict(text_item("Page two text", 2), meta={extract.WINDOW_META: window_file.name})
        (out / "pdf" / "p" / "recovery.json").write_text(json.dumps(
            {"producer": "model-y", "source_id": "p", "texts": [recovered], "tables": [], "pictures": [],
             "not_found": [{"page": 2, "description": "figure 1", "window_file": window_file.name}]}))
        self.assertEqual(extract.check_recovery(out, "p"), [])
        gaps = extract.assemble(out, "p")
        self.assertEqual(gaps["failed_pages"], [])
        self.assertEqual([p["description"] for p in gaps["not_found"]], ["figure 1"])
        document = DoclingDocument.model_validate(json.loads(target.read_text()))
        self.assertEqual([t.text for t in document.texts], ["Scope", "A.", "Page two text", "D."])

    def recovered_page_two(self, recovery_items):
        """Page 2 of 3 fails, and the recovery output holds recovery_items as (text, page or pages of the window file). Returns
        (pdf_gaps, texts of the document, OUT)."""
        out, pdf = self.tmp / "out", self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, "Page one"), (612, 792, "Page two"), (612, 792, "Page three")])
        write_pdf_state(out, pdf, 3, 1, [{"title": f"S{page}", "level": 1, "page": page} for page in (1, 2, 3)])
        for window in extract.next_windows(out, 1):
            page = window["start_page"]
            if page != 2:
                text = {1: "A.", 3: "D limit 14 kN."}[page]
                write_output(window, [text_item(text, page)], {"page": page, "text": text}, sequence_end=True)
                self.assertEqual(extract.check_output(window), [])
            extract.record_result(window, ["defect"] if page == 2 else [])
        for window in extract.next_windows(out, 1):
            extract.record_result(window, ["defect"])
        self.assertEqual(extract.next_windows(out, 1), [])
        extract.stitch(out, "p")
        name = extract.window_name(1, 3, "p.pdf")

        def recovery_item(text, pages):
            pages = pages if isinstance(pages, tuple) else (pages,)
            item = dict(text_item(text, pages[0]), meta={extract.WINDOW_META: name})
            return dict(item, prov=[prov for page in pages for prov in text_item(text, page)["prov"]])
        (out / "pdf" / "p" / "recovery.json").write_text(json.dumps(
            {"producer": "model-y", "source_id": "p", "tables": [], "pictures": [], "not_found": [],
             "texts": [recovery_item(text, page) for text, page in recovery_items]}))
        self.assertEqual(extract.check_recovery(out, "p"), [])
        gaps = extract.assemble(out, "p")
        document = json.loads((out / "docling" / "p.json").read_text())
        return gaps, [item["text"] for item in document["texts"]], out

    def test_recovery_item_of_a_page_without_a_gap_keeps_the_accepted_text(self):
        import build
        gaps, texts, out = self.recovered_page_two([("C.", 2), ("Page header", 3)])
        self.assertEqual(texts, ["A.", "C.", "D limit 14 kN."])
        self.assertEqual(gaps["failed_pages"], [])
        self.assertEqual(gaps["outside_gap"], [{"page": 3, "item": "#/texts/1", "text": extract.normalize("Page header")}])
        build.log_pdf_gaps(out, {"p": gaps})
        lines = [json.loads(line) for line in (out / "errors.jsonl").read_text().splitlines()]
        self.assertEqual([line["record"] for line in lines], ["page 3"])
        self.assertIn("the document keeps the accepted text of the page", lines[0]["reason"])

    def test_recovery_item_of_a_gap_page_and_another_page_enters_and_the_report_names_it(self):
        import build
        for number, pages in enumerate(((1, 2), (2, 3))):
            with self.subTest(pages=pages):
                self.tmp = Path(tempfile.mkdtemp(dir=self.tmp))
                gaps, texts, out = self.recovered_page_two([("Joint text", pages)])
                self.assertEqual(texts, ["A.", "Joint text", "D limit 14 kN."])
                self.assertEqual(gaps["failed_pages"], [])
                self.assertEqual(gaps["shared_pages"], [{"pages": list(pages), "text": extract.normalize("Joint text")}])
                build.log_pdf_gaps(out, {"p": gaps})
                [line] = [json.loads(line) for line in (out / "errors.jsonl").read_text().splitlines()]
                self.assertEqual(line["record"], f"pages {pages[0]}, {pages[1]}")
                self.assertIn("a text of these pages can occur two times", line["reason"])

    def test_recovery_without_an_item_of_the_gap_leaves_the_gap_and_each_accepted_page(self):
        gaps, texts, _ = self.recovered_page_two([("Page header", 3)])
        self.assertEqual(texts, ["A.", "D limit 14 kN."])
        self.assertEqual([page["page"] for page in gaps["failed_pages"]], [2])

    def pdf_run(self, listing, out, load):
        """Replace src/p.pdf by a PDF with the text load, run extract and plan, and return the open windows."""
        make_pdf(self.tmp / "p.pdf", [(612, 792, f"Maximum load {load}")])
        manifest = extract.main(listing, out)
        extract.plan(out)
        return manifest, extract.next_windows(out)

    def finish_pdf(self, out, window, load):
        write_output(window, [text_item(f"Maximum load {load}", 1)], {"page": 1, "text": f"Maximum load {load}"},
                     sequence_end=True)
        extract.record_result(window, extract.check_output(window))
        extract.stitch(out, "p")
        extract.assemble(out, "p")
        return [item["text"] for item in json.loads((out / "docling" / "p.json").read_text())["texts"]]

    def test_changed_pdf_gets_new_windows_and_the_earlier_state_stays(self):
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id="p", path="p.pdf")])
        digests = {}
        for load in ("10 kN", "5 kN"):
            manifest, windows = self.pdf_run(listing, out, load)
            self.assertEqual(len(windows), 1)
            self.assertEqual(self.finish_pdf(out, windows[0], load), [f"Maximum load {load}"])
            digests[load] = manifest["files"][0]["source_sha256"]
        earlier = out / "pdf-earlier" / "p" / digests["10 kN"]
        self.assertTrue((earlier / "progress.json").is_file())
        self.assertIn(f"the page texts of the earlier file lie in pdf-earlier/p/{digests['10 kN']}",
                      "\n".join(extract.report_lines(manifest)))
        # The first file and then the second file come back: each state returns with its finished work.
        for load, other in (("10 kN", "5 kN"), ("5 kN", "10 kN")):
            manifest, windows = self.pdf_run(listing, out, load)
            self.assertEqual(windows, [])
            extract.stitch(out, "p")
            extract.assemble(out, "p")
            self.assertIn(load, (out / "docling" / "p.json").read_text())
            self.assertEqual([path.name for path in (out / "pdf-earlier" / "p").iterdir()], [digests[other]])

    def test_assembly_refuses_page_texts_of_another_pdf_and_the_build_continues_with_the_other_pdf(self):
        import build
        out, pdf = self.tmp / "out", self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, "One")])
        write_pdf_state(out, pdf, 1, 2)
        manifest = extract.read_manifest(out)
        other = json.loads(json.dumps(manifest["files"][0]))
        manifest["files"].append(dict(other, id="q"))
        extract.write_json(out / "manifest.json", manifest)
        extract.plan(out, 2)
        for window in extract.next_windows(out, 2):
            write_output(window, [text_item("One", 1)], {"page": 1, "text": "One"}, sequence_end=True)
            extract.record_result(window, extract.check_output(window))
        extract.stitch(out, "p")
        extract.stitch(out, "q")
        manifest = extract.read_manifest(out)
        manifest["files"][0]["source_sha256"] = "cd" * 32
        extract.write_json(out / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "the page texts come from the PDF with the SHA-256 abab"):
            extract.assemble(out, "p")
        with mock.patch.object(extract, "record_extractions"):
            build.run_step("pdf-assemble", None, None, out, "d", state={})
        self.assertEqual(sorted(path.name for path in (out / "docling").iterdir()), ["q.json"])
        lines = [json.loads(line) for line in (out / "errors.jsonl").read_text().splitlines()]
        self.assertEqual([(line["source"], line["record"]) for line in lines], [("p", "page texts")])
        self.assertIn("no document of the present PDF exists", lines[0]["reason"])

    def test_state_of_an_earlier_program_stays_and_the_report_names_the_unknown_file(self):
        import build
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id="p", path="p.pdf")])
        _, windows = self.pdf_run(listing, out, "10 kN")
        self.finish_pdf(out, windows[0], "10 kN")
        plan_file = out / "pdf" / "p" / "plan.json"
        plan_data = extract.read_json(plan_file)
        del plan_data["source_sha256"]
        extract.write_json(plan_file, plan_data)
        extract.plan(out)
        self.assertEqual(extract.next_windows(out), [])
        self.assertIsNone(extract.read_json(plan_file)["source_sha256"])
        gaps = extract.assemble(out, "p")
        build.log_pdf_gaps(out, {"p": gaps})
        self.assertIn("the equality of that PDF and the present PDF is unknown", (out / "errors.jsonl").read_text())
        # A later change of the PDF moves the old page texts, and the present PDF gets new windows.
        manifest, windows = self.pdf_run(listing, out, "99 kN")
        self.assertEqual(len(windows), 1)
        self.assertIn("the page texts of the earlier file lie in pdf-earlier/p/", "\n".join(extract.report_lines(manifest)))
        self.assertEqual(self.finish_pdf(out, windows[0], "99 kN"), ["Maximum load 99 kN"])

    def test_first_run_after_an_earlier_program_with_a_changed_pdf_takes_no_old_text(self):
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id="p", path="p.pdf")])
        _, windows = self.pdf_run(listing, out, "10 kN")
        self.finish_pdf(out, windows[0], "10 kN")
        plan_file = out / "pdf" / "p" / "plan.json"
        plan_data = extract.read_json(plan_file)
        del plan_data["source_sha256"]
        extract.write_json(plan_file, plan_data)
        _, windows = self.pdf_run(listing, out, "99 kN")
        self.assertEqual(len(windows), 1)
        self.assertEqual(self.finish_pdf(out, windows[0], "99 kN"), ["Maximum load 99 kN"])

    def test_source_id_without_an_output_name_leaves_the_other_sources(self):
        for bad in ("a/b", "..", "x" * 260, "x" * 240, "é" * 126, 7):
            with self.subTest(bad=bad):
                folder = Path(tempfile.mkdtemp(dir=self.tmp))
                for name in ("g", "h", "bad"):
                    (folder / f"{name}.txt").write_text(name, encoding="utf-8")
                listing, out = folder / "sources.jsonl", folder / "out"
                acquire.write_source_list(listing, [dict(id="g", path="g.txt"), dict(id=bad, path="bad.txt"),
                                                    dict(id="h", path="h.txt")])
                manifest = extract.main(listing, out)
                self.assertEqual([entry["id"] for entry in manifest["files"]], ["g", "h"])
                lines = [json.loads(line) for line in (out / "errors.jsonl").read_text().splitlines()]
                self.assertEqual([(line["source"], line["record"]) for line in lines], [(bad, None)])
                self.assertIn(f"source {bad}: not read: {lines[0]['reason']}", extract.report_lines(manifest))

    def test_longest_accepted_source_id_gives_each_later_file_name(self):
        import load_sources
        limit = os.pathconf(self.tmp, "PC_NAME_MAX") - len(".json.spans.json")
        (self.tmp / "g.txt").write_text("text", encoding="utf-8")
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id=name, path="g.txt") for name in ("g", "x" * limit, "y" * (limit + 1))])
        manifest = extract.main(listing, out)
        self.assertEqual(list(manifest["not_read"]), ["y" * (limit + 1)])
        self.assertEqual(sorted(load_sources.write_spans(out)), ["g", "x" * limit])

    def test_unread_archive_members_stand_in_the_error_document(self):
        import zipfile
        with zipfile.ZipFile(self.tmp / "a.zip", "w") as bundle:
            bundle.writestr("a.csv", "a")
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        for gaps in (["member b.csv: bad data. The member gave no file"], None):
            acquire.write_source_list(listing, [dict(id="A1", path="a.zip", unpack_gaps=gaps)])
            manifest = extract.main(listing, out)
            printed = [line for line in extract.report_lines(manifest) if ", archive: " in line]
            self.assertEqual(printed, [f"source A1, archive: {gap}" for gap in gaps or []])

    def test_file_without_a_publisher_leaves_the_publisher_empty_and_the_report_says_it(self):
        base = self.tmp / "src"
        base.mkdir()
        make_pdf(base / "p.pdf", [(612, 792, "Page")], title="T")
        (base / "h.html").write_text('<head><title>H</title><meta name="author" content="A. Writer">'
                                     '<meta property="og:site_name" content="Site"></head><p>x</p>', encoding="utf-8")
        (base / "m.md").write_text("---\nauthor: B. Writer\n---\n# M\n", encoding="utf-8")
        (base / "o.ttl").write_text('<http://e.org/o> a <http://www.w3.org/2002/07/owl#Ontology> ; '
                                    '<http://purl.org/dc/terms/creator> "C. Maker" .\n', encoding="utf-8")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id=path.stem, path=f"src/{path.name}")
                                            for path in sorted(base.iterdir())])
        manifest = extract.main(listing, self.tmp / "out")
        found = {entry["id"]: entry["metadata"] for entry in manifest["files"]}
        self.assertEqual({key: value["publisher"] for key, value in found.items()}, dict.fromkeys("hmop"))
        self.assertEqual((found["h"]["author"], found["h"]["site_name"]), ("A. Writer", "Site"))
        self.assertEqual((found["m"]["author"], found["o"]["creator"], found["p"]["author"]),
                         ("B. Writer", "C. Maker", "Org P"))
        text = extract.report_lines(manifest)[-1]
        self.assertIn("no publisher in the file or in the source list, 4 sources", text)
        self.assertIn("m (the file states: author B. Writer)", text)

    def test_entry_registered_during_the_copy_of_an_extraction_stays_in_the_source_list(self):
        listing, document = self.tmp / "sources.jsonl", self.tmp / "a.json"
        document.write_text("{}", encoding="utf-8")
        acquire.write_source_list(listing, [dict(id="a", path="a.pdf")])
        copy = extract.shutil.copyfile

        def copy_and_register(source, target):
            acquire.upsert_entries(listing, [dict(id="b", path="b.pdf")])
            return copy(source, target)

        with mock.patch.object(extract.shutil, "copyfile", copy_and_register):
            extract.record_extractions(listing, {"a": document}, self.tmp / "x")
        self.assertEqual([(entry["id"], entry.get("extraction")) for entry in acquire.read_source_list(listing)],
                         [("a", "x/a.json"), ("b", None)])

    def test_parallel_runs_keep_the_extraction_of_each_source(self):
        from concurrent.futures import ThreadPoolExecutor
        listing, document = self.tmp / "sources.jsonl", self.tmp / "d.json"
        document.write_text("{}", encoding="utf-8")
        ids = [f"s{number}" for number in range(24)]
        acquire.write_source_list(listing, [dict(id=source_id, path=f"{source_id}.pdf") for source_id in ids])
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda source_id: extract.record_extractions(listing, {source_id: document}, self.tmp / "x"),
                          ids))
        self.assertEqual({entry["id"]: entry.get("extraction") for entry in acquire.read_source_list(listing)},
                         {source_id: f"x/{source_id}.json" for source_id in ids})
        with self.assertRaisesRegex(ValueError, "no entry with the id absent"):
            extract.record_extractions(listing, {"absent": document}, self.tmp / "x")

    def test_open_recovery_cuts_once_check_recovery_deletes_and_a_failed_cut_gives_no_window_file(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, "Page one"), (612, 792, "Page two text"), (612, 792, "Page three")])
        write_pdf_state(out, pdf, 3, 2)
        # window 1-2 accepted; page 2 fails; window 3-3 fails; the pre-page retry 2-3 is accepted
        w1 = extract.next_windows(out, 2)[0]
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."})
        extract.record_result(w1, extract.check_output(w1))
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        w4 = extract.next_windows(out, 2)[0]
        write_output(w4, [text_item("B.", 2), text_item("D.", 3)], {"page": 3, "text": "D."}, sequence_end=True)
        extract.record_result(w4, extract.check_output(w4))
        extract.stitch(out, "p")
        windows = out / "pdf" / "p" / "windows"
        window_file = windows / "000001-000003_p.pdf"
        # open_recovery cuts the window file of the gap
        recovery = extract.open_recovery(out, "p")
        self.assertEqual(recovery["outputs"][0]["window_file"], str(window_file))
        self.assertTrue(window_file.is_file())
        # the window file exists: a second call cuts no file
        with mock.patch.object(extract, "cut_window", side_effect=AssertionError("second cut")):
            self.assertEqual(extract.open_recovery(out, "p"), recovery)
        # check_recovery deletes the window file and the folder windows
        self.assertTrue(extract.check_recovery(out, "p"))
        self.assertFalse(window_file.exists())
        self.assertFalse(windows.exists())
        # a failed cut: recovery_cuts records it, window_file is None and cut_defects holds the defects
        with mock.patch.object(extract, "cut_window", return_value={2: ["cut: text differs"]}):
            recovery = extract.open_recovery(out, "p")
        self.assertIsNone(recovery["outputs"][0]["window_file"])
        self.assertEqual(recovery["outputs"][0]["cut_defects"], ["cut: text differs"])
        progress = json.loads((out / "pdf" / "p" / "progress.json").read_text())
        self.assertEqual(progress["recovery_cuts"], {window_file.name: ["cut: text differs"]})
        # code cuts the failed window file no second time
        with mock.patch.object(extract, "cut_window", side_effect=AssertionError("second cut")):
            self.assertEqual(extract.open_recovery(out, "p"), recovery)
        self.assertFalse(window_file.exists())

    def test_stitch_records_an_unresolved_overlap(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 2)
        w1 = extract.next_windows(out, 2)[0]
        write_output(w1, [text_item("A.", 1), text_item("B.", 2)], {"page": 2, "text": "B."})
        extract.record_result(w1, [])
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        extract.record_result(extract.next_windows(out, 2)[0], ["defect"])
        w4 = extract.next_windows(out, 2)[0]
        write_output(w4, [text_item("X.", 2), text_item("D.", 3)], {"page": 3, "text": "D."}, sequence_end=True)
        extract.record_result(w4, [])
        with mock.patch.object(extract, "failed_page_text", return_value=[]):
            result = extract.stitch(out, "p")
        self.assertEqual([(o["pages"], o["resolved"]) for o in result["overlaps"]], [([2], False)])
        recovery = extract.recovery_input(out, "p")
        windows = out / "pdf" / "p" / "windows"
        window_file = windows / "000001-000003_p.pdf"
        before, after = str(windows / "000001-000003_p.1.before.json"), str(windows / "000001-000003_p.1.after.json")
        self.assertEqual(recovery["outputs"], [{"overlap_pages": [2], "before": before, "after": after,
                                                "window_file": str(window_file),
                                                "start_page": 1, "end_page": 3, "window_pages": [2],
                                                "page_sizes": [[612.0, 792.0]] * 3,
                                                "page_boxes": [None] * 3}])
        self.assertEqual(recovery["overlaps"], [{"window_file": str(window_file), "before": before, "after": after,
                                                 "pages": [2], "dropped": 0, "resolved": False}])
        self.assertEqual(recovery["dropped"], {})

    def test_recovery_input_gives_the_page_numbers_of_the_recovery_window_file(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, f"Page {n} text") for n in range(1, 11)])
        sizes = [[600.0 + n, 800.0 + n] for n in range(1, 11)]
        write_pdf_state(out, pdf, 10, 4, page_sizes=sizes)
        folder = out / "pdf" / "p"
        # output of window 5-8 before the failed page 7, output of window 8-10 after it; pages of the window files
        before = {"source_id": "p", "sequence": 1, "start_page": 5, "end_page": 8, "start": None,
                  "end": {"page": 2, "text": "B."}, "producer": "model-x", "sequence_end": False,
                  "texts": [text_item("A.", 1), text_item("B.", 2), text_item("C.", 3), text_item("D.", 4)],
                  "tables": [{"label": "table", "prov": prov(2, 300), "captions": [{"cref": "#/texts/0"},
                                                                                    {"cref": "#/texts/1"}],
                              "data": {"table_cells": []}}],
                  "pictures": [], "empty_pages": [1, 3], "not_found": []}
        after = {"source_id": "p", "sequence": 1, "start_page": 8, "end_page": 10, "start": None,
                 "end": {"page": 3, "text": "F."}, "producer": "model-x", "sequence_end": True,
                 "texts": [text_item("E.", 1), text_item("F.", 3)], "tables": [], "pictures": [],
                 "empty_pages": [], "not_found": []}
        (folder / "1-5-1.json").write_text(json.dumps(before))
        (folder / "1-8-2.json").write_text(json.dumps(after))
        before_out, after_out = str(folder / "1-5-1.json"), str(folder / "1-8-2.json")
        extract.write_json(folder / "stitch.json", {
            "source_id": "p", "pdf": str(pdf),
            "outputs": [{"output": before_out, "sequence": 1, "start_page": 5, "end_page": 8, "start": None,
                         "end": {"page": 6, "text": "B."}},
                        {"output": after_out, "sequence": 1, "start_page": 8, "end_page": 10, "start": None,
                         "end": {"page": 10, "text": "F."}}],
            "dropped": {after_out: {"texts": [0]}},
            "overlaps": [{"before": before_out, "after": after_out, "pages": [8], "dropped": 1, "resolved": True}],
            "failed_pages": [{"sequence": 1, "page": 7, "defects": ["defect"], "text": "Page 7 text"}]})
        recovery = extract.open_recovery(out, "p")
        windows = folder / "windows"
        window_file = windows / "000006-000008_p.pdf"
        before_copy, after_copy = windows / "000006-000008_p.1.before.json", windows / "000006-000008_p.1.after.json"
        [side] = recovery["outputs"]
        self.assertEqual(side, {"failed_page": 7, "before": str(before_copy), "after": str(after_copy),
                                "window_file": str(window_file), "start_page": 6, "end_page": 8,
                                "window_pages": [2], "page_sizes": sizes[5:8], "page_boxes": [None] * 3})
        # the input holds no path of the original PDF and no path of stitch.json
        for text in (json.dumps(recovery), before_copy.read_text(), after_copy.read_text()):
            self.assertNotIn(str(pdf), text)
            self.assertNotIn("stitch.json", text)
        # the before items on the pages 6, 7 and 8 arrive with the pages 1, 2 and 3 of the recovery window file
        copied = json.loads(before_copy.read_text())
        self.assertEqual([(t["text"], t["prov"][0]["page_no"]) for t in copied["texts"]],
                         [("B.", 1), ("C.", 2), ("D.", 3)])
        self.assertEqual(copied["window_file"], window_file.name)
        self.assertEqual((copied["start"], copied["end"]), (None, {"page": 1, "text": "B."}))
        self.assertEqual(copied["empty_pages"], [2])
        # the caption of A. (page 5) goes out; the caption of B. names the position of B. in the copy
        self.assertEqual([t["prov"][0]["page_no"] for t in copied["tables"]], [1])
        self.assertEqual(copied["tables"][0]["captions"], [{"cref": "#/texts/0"}])
        copied = json.loads(after_copy.read_text())
        self.assertEqual([(t["text"], t["prov"][0]["page_no"]) for t in copied["texts"]], [("E.", 3)])
        self.assertEqual(copied["end"], None)
        # the dropped items and the overlaps name the copies and count in the recovery window file
        self.assertEqual(recovery["dropped"], {str(after_copy): {"texts": [0]}})
        self.assertEqual(recovery["overlaps"], [{"window_file": str(window_file), "before": str(before_copy),
                                                 "after": str(after_copy), "pages": [3], "dropped": 1,
                                                 "resolved": True}])
        # check_recovery deletes the window file, the copies and the folder windows
        self.assertTrue(window_file.is_file())
        self.assertTrue(extract.check_recovery(out, "p"))
        self.assertFalse(windows.exists())

    def test_window_copy_renumbers_a_ref_under_the_key_dollar_ref_and_keeps_the_key(self):
        data = {"source_id": "p", "producer": "model-x", "start": None, "end": {"page": 8, "text": "C."},
                "texts": [text_item("A.", 5), text_item("B.", 6), text_item("C.", 8)],
                "tables": [{"label": "table", "prov": prov(6, 300),
                            "captions": [{"$ref": "#/texts/1"}, {"$ref": "#/texts/0"}],
                            "data": {"table_cells": []}}],
                "pictures": [], "empty_pages": [7]}
        copied, positions = extract.window_copy(data, 6, 8, "000006-000008_p.pdf")
        self.assertEqual([t["text"] for t in copied["texts"]], ["B.", "C."])
        self.assertEqual(copied["tables"][0]["captions"], [{"$ref": "#/texts/0"}])
        self.assertEqual(positions["texts"], {1: 0, 2: 1})
        self.assertEqual(extract.check_items(copied), [])

    def test_two_entries_with_the_same_window_file_get_two_copies(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, f"Page {n} text") for n in range(1, 7)])
        write_pdf_state(out, pdf, 6, 4)
        folder = out / "pdf" / "p"

        def output(name, start_page, end_page, texts, end, sequence_end):
            data = {"source_id": "p", "sequence": 1, "start_page": start_page, "end_page": end_page, "start": None,
                    "end": end, "producer": "model-x", "sequence_end": sequence_end, "texts": texts, "tables": [],
                    "pictures": [], "empty_pages": [], "not_found": []}
            (folder / name).write_text(json.dumps(data))
            return str(folder / name)

        # output Y comes before the failed page 5; outputs X and Z overlap on page 5
        x = output("1-1-1.json", 1, 4, [text_item("X.", 4)], {"page": 4, "text": "X."}, False)
        y = output("1-5-1.json", 5, 5, [text_item("Y.", 1)], {"page": 1, "text": "Y."}, False)
        z = output("1-5-2.json", 5, 6, [text_item("Z.", 1), text_item("W.", 2)], {"page": 2, "text": "W."}, True)
        windows = [{"output": x, "sequence": 1, "start_page": 1, "end_page": 4, "start": None,
                    "end": {"page": 4, "text": "X."}},
                   {"output": y, "sequence": 1, "start_page": 5, "end_page": 5, "start": None,
                    "end": {"page": 5, "text": "Y."}},
                   {"output": z, "sequence": 1, "start_page": 5, "end_page": 6, "start": None,
                    "end": {"page": 6, "text": "W."}}]
        extract.write_json(folder / "stitch.json", {
            "source_id": "p", "pdf": str(pdf), "outputs": windows, "dropped": {},
            "overlaps": [{"before": x, "after": z, "pages": [5], "dropped": 0, "resolved": False}],
            "failed_pages": [{"sequence": 1, "page": 5, "defects": ["defect"], "text": "Page 5 text"}]})
        recovery, copies = extract.recovery_parts(out, "p")
        first, second = recovery["outputs"]
        self.assertEqual(first["window_file"], second["window_file"])
        self.assertNotEqual(first["before"], second["before"])
        self.assertEqual(Path(first["before"]).name, "000004-000006_p.1.before.json")
        self.assertEqual(Path(second["before"]).name, "000004-000006_p.2.before.json")
        self.assertEqual([t["text"] for t in copies[first["before"]]["texts"]], ["Y."])
        self.assertEqual([t["text"] for t in copies[second["before"]]["texts"]], ["X."])

    def test_check_output_finds_items_after_the_stop_point(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4)
        window = extract.next_windows(out, 4)[0]
        texts = [text_item("A.", 1), text_item("B.", 2)]
        end = {"page": 2, "text": "B."}
        table = {"label": "table", "data": {"table_cells": []}, "prov": prov(2, 300)}
        # a table below the end cursor text on the end cursor page
        write_output(window, texts, end, [table])
        self.assertEqual(extract.check_output(window),
                         ["tables[0]: the item comes after the last text item in reading order"])
        # a table with a prov on the page after the end cursor page
        table_3 = dict(table, prov=prov(2, 300) + prov(3, 100))
        write_output(window, texts, end, [table_3])
        defects = extract.check_output(window)
        self.assertIn("tables[0]: prov on page 3 after the end cursor page 2", defects)
        # a table above the end cursor text passes
        write_output(window, [text_item("A.", 1), text_item("B.", 2, top=400)], end, [table])
        self.assertEqual(extract.check_output(window), [])

    def test_window_name(self):
        self.assertEqual(extract.window_name(1, 1, "OC-S026.pdf"), "000001_OC-S026.pdf")
        self.assertEqual(extract.window_name(21, 25, "OC-S026.pdf"), "000021-000025_OC-S026.pdf")

    def test_cut_window_copies_the_pages_and_the_content_check_finds_a_difference(self):
        import pypdfium2
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, f"Page {n} text") for n in range(1, 6)])
        window_file = self.tmp / "windows" / extract.window_name(2, 4, "p.pdf")
        self.assertEqual(extract.cut_window(pdf, window_file, 2, 4), {})
        self.assertEqual(sorted(p.name for p in window_file.parent.iterdir()), ["000002-000004_p.pdf"])
        document = pypdfium2.PdfDocument(str(window_file))
        try:
            self.assertEqual(len(document), 3)
            page = document.get_page(0)
            textpage = page.get_textpage()
            self.assertIn("Page 2 text", textpage.get_text_range())
            textpage.close()
            page.close()
        finally:
            document.close()
        self.assertEqual(extract.window_differences(pdf, window_file, 2, 4), {})
        # page 1 of the window file holds the text of page 2 of the PDF: each page differs
        self.assertEqual(sorted(extract.window_differences(pdf, window_file, 1, 3)), [1, 2, 3])
        # a window file with another page count
        differences = extract.window_differences(pdf, window_file, 1, 2)
        self.assertTrue(all("holds 3 pages" in defects[0] for defects in differences.values()))

    def test_open_windows_cuts_once_deletes_after_the_check_and_records_a_failed_cut(self):
        out = self.tmp / "out"
        pdf = self.tmp / "p.pdf"
        make_pdf(pdf, [(612, 792, f"Page {n} text") for n in range(1, 7)])
        write_pdf_state(out, pdf, 6, 2)
        [window] = extract.open_windows(out, 2)
        self.assertTrue(Path(window["window_file"]).is_file())
        self.assertNotIn("pdf", window)
        # the window file exists: a second call cuts no file
        with mock.patch.object(extract, "cut_window", side_effect=AssertionError("second cut")):
            self.assertEqual(extract.open_windows(out, 2), [window])
        write_output(window, [text_item("One.", 1), text_item("Two.", 2)], {"page": 2, "text": "Two."})
        extract.record_result(window, extract.check_output(window))
        self.assertFalse(Path(window["window_file"]).exists())
        self.assertFalse((out / "pdf" / "p" / "windows").exists())
        # the cut of window 2-3 fails on page 3: page 3 fails, the next window starts at page 4 with no cursor
        with mock.patch.object(extract, "cut_window", side_effect=[{3: ["cut: text differs"]}, {}]):
            [following] = extract.open_windows(out, 2)
        self.assertEqual((following["start_page"], following["end_page"], following["start"]), (4, 5, None))
        progress = json.loads((out / "pdf" / "p" / "progress.json").read_text())
        self.assertEqual(progress["sequences"]["1"]["failed_pages"], [{"page": 3, "defects": ["cut: text differs"]}])

    def test_open_windows_resolves_tilde_in_serialized_pdf_path(self):
        import pypdfium2
        with tempfile.TemporaryDirectory(prefix="kb-tilde-home-") as home, \
                mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch.object(extract.paths, "_HOME_TEXT", re.compile(re.escape(home) + r"(?=/|$)")):
            with tempfile.TemporaryDirectory(prefix="kb-tilde-pdf-", dir=Path.home()) as source_folder:
                pdf = Path(source_folder) / "source.pdf"
                original = [(612, 792, f"Tilde path page {n}") for n in range(1, 8)]
                make_pdf(pdf, original)
                original_bytes = pdf.read_bytes()
                out = self.tmp / "tilde-out"
                write_pdf_state(out, pdf, 7, 7)
                plan_path = out / "pdf" / "p" / "plan.json"
                plan = json.loads(plan_path.read_text())
                self.assertTrue(plan["pdf"].startswith("~/"), plan["pdf"])
                with mock.patch.object(extract, "window_differences", return_value={}):
                    [window] = extract.open_windows(out, 7)
                document = pypdfium2.PdfDocument(str(window["window_file"]))
                try:
                    self.assertEqual(len(document), 7)
                    for number, (_, _, expected) in enumerate(original, 1):
                        page = document.get_page(number - 1)
                        text = page.get_textpage()
                        self.assertIn(expected, text.get_text_range())
                        text.close()
                        page.close()
                finally:
                    document.close()
                self.assertEqual(pdf.read_bytes(), original_bytes)

    def test_read_json_resolves_tilde_output_paths(self):
        with tempfile.TemporaryDirectory(prefix="kb-tilde-json-home-") as home:
            target = Path(home) / "batch" / "window-output.json"
            target.parent.mkdir()
            target.write_text(json.dumps({"source_id": "fixture", "page": 94}), encoding="utf-8")
            stored = "~/batch/window-output.json"
            with mock.patch.dict(os.environ, {"HOME": home}), \
                    mock.patch.object(extract.paths, "_HOME_TEXT", re.compile(re.escape(home) + r"(?=/|$)")):
                self.assertEqual(extract.read_json(stored), {"source_id": "fixture", "page": 94})

    def test_page_conversion_of_an_agent_output(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 30, 4, [{"title": "A", "level": 1, "page": 21}])
        window = extract.next_windows(out, 4)[1]
        self.assertEqual((window["start_page"], window["end_page"]), (21, 24))
        data = {"producer": "model-x", "source_id": "p", "sequence": 2, "start_page": 21, "end_page": 24,
                "start": None, "end": {"page": 2, "text": "Two."}, "sequence_end": False,
                "texts": [text_item("One.", 1), text_item("Two.", 2)],
                "tables": [], "pictures": [], "empty_pages": [], "not_found": [{"page": 2, "description": "x"}]}
        Path(window["output"]).write_text(json.dumps(data))
        self.assertEqual(extract.check_output(window), [])
        converted = extract.read_output(window)
        self.assertEqual([t["prov"][0]["page_no"] for t in converted["texts"]], [21, 22])
        self.assertEqual((converted["end"]["page"], converted["not_found"][0]["page"]), (22, 22))
        # an agent that writes the pages of the original PDF: the end page lies outside the window
        Path(window["output"]).write_text(json.dumps(dict(data, end={"page": 22, "text": "Two."})))
        self.assertTrue(any("outside the window" in d for d in extract.check_output(window)))
        # the start cursor of a window counts in the window file
        self.assertEqual(extract.shift_cursor({"page": 23, "text": "x"}, 1 - 23), {"page": 1, "text": "x"})

    def test_recovery_page_conversion_and_window_file_check(self):
        recovery = {"outputs": [{"failed_page": 12, "window_file": "/w/000011-000013_p.pdf", "start_page": 11,
                                 "end_page": 13, "window_pages": [2]},
                                {"failed_page": 30, "window_file": None, "start_page": 29, "end_page": 30,
                                 "window_pages": [2], "cut_defects": ["cut: x"]}]}
        item = dict(text_item("Twelve.", 2), meta={extract.WINDOW_META: "000011-000013_p.pdf"})
        data = {"texts": [item], "tables": [], "pictures": [],
                "not_found": [{"page": 3, "description": "x", "window_file": "/w/000011-000013_p.pdf"}]}
        self.assertEqual(extract.window_defects(data, recovery), [])
        converted = extract.recovery_to_original(data, recovery)
        self.assertEqual(converted["texts"][0]["prov"][0]["page_no"], 12)
        self.assertNotIn(extract.WINDOW_META, converted["texts"][0]["meta"])
        self.assertEqual(converted["not_found"], [{"page": 13, "description": "x"}])
        bad = dict(data, texts=[dict(text_item("X.", 4), meta={extract.WINDOW_META: "000011-000013_p.pdf"}),
                                dict(text_item("Y.", 1), meta={extract.WINDOW_META: "000029-000030_p.pdf"})])
        defects = extract.window_defects(bad, recovery)
        self.assertEqual(len(defects), 2)
        self.assertIn("outside the 3 pages", defects[0])
        self.assertIn("names no window file", defects[1])

    def test_cli_extract_and_plan(self):
        listing, out = make_sources(self.tmp)
        base = [sys.executable, "-B", str(ROOT / "kb" / "extract.py")]
        # The working directory self.tmp holds the default folder of the Docling extractions $PWD/_local/sources/NAME.
        done = subprocess.run(base + ["--source-list", str(listing), "--out", str(out), "--pdf-route", "windows"],
                              capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = subprocess.run(base + ["plan", "--out", str(out), "--short-pdf-pages", "2"], capture_output=True,
                              text=True)
        self.assertEqual(json.loads(done.stdout), {"sequences": {"scan": 1}})
        self.assertEqual(json.loads((out / "pdf" / "scan" / "plan.json").read_text())["sequences"],
                         [{"sequence": 1, "start_page": 1, "end_page": 3}])
        done = subprocess.run(base + ["--out", str(out)], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("--source-list", done.stderr)

    def test_cli_extract_takes_the_extractions_folder_of_kb_json_and_an_explicit_option_wins(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        (listing.parent / extract.KB_FILE).write_text(json.dumps({"extractions": "sources/kb-a"}))
        base = [sys.executable, "-B", str(ROOT / "kb" / "extract.py"), "--source-list", str(listing)]
        done = subprocess.run(base + ["--out", str(out)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        entries = {e["id"]: e for e in acquire.read_source_list(listing)}
        self.assertEqual({k: v["extraction"] for k, v in entries.items()},
                         {"a": "sources/kb-a/a.json", "b": "sources/kb-a/b.json", "c": None, "D": None})
        self.assertEqual(sorted(p.name for p in (self.tmp / "sources" / "kb-a").iterdir()), ["a.json", "b.json"])
        done = subprocess.run(base + ["--out", str(self.tmp / "out2"), "--extractions", str(self.tmp / "other")],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        entries = {e["id"]: e for e in acquire.read_source_list(listing)}
        self.assertEqual(entries["a"]["extraction"], "other/a.json")
        self.assertEqual(sorted(p.name for p in (self.tmp / "other").iterdir()), ["a.json", "b.json"])

    def test_pdf_metadata_gives_no_edition(self):
        pdf = self.tmp / "x.pdf"
        make_pdf(pdf, [(612, 792, "Page")], title="T")
        meta = extract.pdf_metadata(pdf)
        self.assertEqual((meta["title"], meta["publisher"], meta["edition"]), ("T", None, None))
        self.assertEqual(meta["author"], "Org P")

    def test_pdf_metadata_gives_the_authoring_program_no_publisher(self):
        import pypdfium2
        pdf = self.tmp / "x.pdf"
        make_pdf(pdf, [(612, 792, "Page")])
        with mock.patch.object(pypdfium2.PdfDocument, "get_metadata_dict", return_value={"Creator": "Writer"}):
            meta = extract.pdf_metadata(pdf)
        self.assertEqual((meta["publisher"], meta["created_with"], "author" in meta), (None, "Writer", False))

    def test_owl_file_in_turtle_and_parse_error_record(self):
        src = self.tmp / "src"
        src.mkdir()
        (src / "t.owl").write_text(
            '@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix dcterms: <http://purl.org/dc/terms/> .\n'
            '<http://t.example/o> a owl:Ontology ; dcterms:publisher "Org T" .\n', encoding="utf-8")
        (src / "bad.rdf").write_text("this is no RDF {", encoding="utf-8")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="t", path="src/t.owl"), dict(id="bad", path="src/bad.rdf")])
        manifest = extract.main(listing, self.tmp / "out")
        entries = {e["id"]: e for e in manifest["files"]}
        self.assertEqual(entries["t"]["metadata"]["publisher"], "Org T")
        self.assertNotIn("metadata_error", entries["t"])
        self.assertIsNone(entries["bad"]["metadata"]["publisher"])
        self.assertIn("xml:", entries["bad"]["metadata_error"])
        self.assertIn("turtle:", entries["bad"]["metadata_error"])

    def test_source_holds_no_ocr_program_download_or_acquisition_record(self):
        source = (ROOT / "kb" / "extract.py").read_text()
        for text in ("tesseract", "pdftoppm", "acquisition_record", "use_bin", "--bin", ".acquisition.json", "urllib",
                     "max-ocr-agents", "tmp/", "pdfinfo", "pdftotext", "shutil.which"):
            self.assertNotIn(text, source, f"extract.py holds {text}")
        # The folder _local of the code is only the default folder of the Docling extractions (kb_extractions).
        self.assertEqual(source.count('"_local"'), 1)
        self.assertEqual(extract.DEFAULT_EXTRACTIONS, ("_local", "sources"))
        self.assertNotIn("write_source_list", source.replace("acquire.write_source_list", ""))
        acquire_source = (ROOT / "kb" / "acquire.py").read_text()
        for text in ("write_record", ".acquisition.json"):
            self.assertNotIn(text, acquire_source)


if __name__ == "__main__":
    unittest.main()
