"""Tests of kb/extract.py on a temporary folder: HTML, Markdown, the PDF metadata step, the plan, the windows,
the output check, the retry, the stitch, the recovery check and the assembly."""
import json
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
HAVE_POPPLER = all(shutil.which(n) for n in extract.PROGRAMS)
MARKDOWN = "---\ntitle: Doc B\npublisher: Org B\nedition: 2\n---\n# Head\n\nBody text.\n\n## Part\n\nMore text.\n"
TURTLE = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix dcterms: <http://purl.org/dc/terms/> .\n'
          '<http://c.example/onto> a owl:Ontology ; dcterms:title "Onto C" ; dcterms:publisher "Org C" ;\n'
          '  owl:versionInfo "3.0" .\n')


def make_pdf(path, pages, outline=(), title="Test PDF"):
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
    for width, height, text in pages:
        stream = f"BT /F1 12 Tf 72 {height - 72} Td ({text}) Tj ET".encode("latin-1")
        content = new()
        put(content, b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page = new()
        put(page, f"<< /Type /Page /Parent {root} 0 R /MediaBox [0 0 {width} {height}] "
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


def write_pdf_state(out, pdf, pages, short_pdf_pages, outline=()):
    """A manifest with one PDF entry `p` (without the metadata step) and its plan. Returns the plan."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    record = {"path": str(pdf), "bytes": 0, "pages": pages, "page_sizes": [[612.0, 792.0]] * pages,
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
    return {"label": label, "text": text, "orig": text, "prov": prov(page, top)}


def write_output(window, texts, end, tables=(), pictures=(), empty_pages=(), start="window"):
    """Write the agent output file of the window."""
    data = {"producer": "model-x", "source_id": window["source_id"], "sequence": window["sequence"],
            "first_page": window["first_page"], "last_page": window["last_page"],
            "start": window["start"] if start == "window" else start, "end": end, "texts": list(texts),
            "tables": list(tables), "pictures": list(pictures), "empty_pages": list(empty_pages), "not_found": []}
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


class ExtractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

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

    def test_missing_file_of_an_entry_stops(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        (self.tmp / "src" / "b.md").unlink()
        with self.assertRaisesRegex(ValueError, "no file"):
            extract.main(listing, out)

    @unittest.skipUnless(HAVE_POPPLER, "Poppler programs are missing")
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
        self.assertEqual(record["outline"], [{"title": "Chapter 1", "level": 1, "page": 1},
                                             {"title": "Part 1.1", "level": 2, "page": 2},
                                             {"title": "Chapter 2", "level": 1, "page": 3}])
        self.assertEqual(record["info"]["Title"], "Test PDF")
        self.assertEqual(record["info"]["Pages"], "3")
        self.assertEqual(record["path"], str(pdf))
        self.assertIsNone(entry["docling"])
        self.assertNotIn("page_classes", entry)
        self.assertFalse((out / "docling" / "p.json").exists())
        self.assertFalse((out / "docling" / "scan.json").exists())
        scan = {e["id"]: e for e in manifest["files"]}["scan"]["pdf"]
        self.assertEqual((scan["pages"], scan["page_sizes"][0], scan["outline"]), (3, [425.0, 550.0], []))
        self.assertFalse((out / "ocr").exists())

    def test_plan_of_short_and_long_pdfs(self):
        def record(pages, outline=()):
            return {"pages": pages, "outline": list(outline)}

        self.assertEqual(extract.sequences(record(4), 4), [{"sequence": 1, "first_page": 1, "last_page": 4}])
        self.assertEqual(extract.sequences(record(10), 4), [{"sequence": 1, "first_page": 1, "last_page": 10}])
        outline = [{"title": "Ch 1", "level": 1, "page": 2}, {"title": "Ch 1.1", "level": 2, "page": 3},
                   {"title": "Ch 2", "level": 1, "page": 6}, {"title": "Ch 3", "level": 1, "page": 9},
                   {"title": "No page", "level": 1, "page": None}]
        self.assertEqual([(s["first_page"], s["last_page"]) for s in extract.sequences(record(10, outline), 4)],
                         [(1, 1), (2, 5), (6, 8), (9, 10)])
        self.assertEqual(len(extract.sequences(record(4, outline), 4)), 1)
        plan = write_pdf_state(self.tmp / "out", self.tmp / "p.pdf", 10, 4, outline[2:4])
        self.assertEqual([(s["sequence"], s["first_page"], s["last_page"]) for s in plan["sequences"]],
                         [(1, 1, 5), (2, 6, 8), (3, 9, 10)])
        self.assertEqual((plan["source_id"], plan["short_pdf_pages"]), ("p", 4))
        with self.assertRaises(ValueError):
            extract.plan(self.tmp / "out", 0)

    def test_next_windows_hold_at_most_n_pages(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4)
        windows = extract.next_windows(out, 4)
        self.assertEqual(windows, [{"source_id": "p", "pdf": str(self.tmp / "p.pdf"), "sequence": 1, "attempt": 1,
                                    "first_page": 1, "last_page": 4, "start": None,
                                    "output": str(out / "pdf" / "p" / "1-1-1.json"),
                                    "prompt": "skills/knowledge-curation/agents/pdf.md"}])
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4, [{"title": "A", "level": 1, "page": 1},
                                                          {"title": "B", "level": 1, "page": 8}])
        self.assertEqual([(w["sequence"], w["first_page"], w["last_page"]) for w in extract.next_windows(out, 4)],
                         [(1, 1, 4), (2, 8, 10)])
        write_pdf_state(out, self.tmp / "p.pdf", 3, 4)
        self.assertEqual([(w["first_page"], w["last_page"]) for w in extract.next_windows(out, 4)], [(1, 3)])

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

    def test_record_result_retry_and_failed_first_page(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 10, 4)
        window = extract.next_windows(out, 4)[0]
        # attempt 1 fails: retry with one page fewer from the same point
        extract.record_result(window, ["defect 1"])
        retry = extract.next_windows(out, 4)[0]
        self.assertEqual((retry["attempt"], retry["first_page"], retry["last_page"], retry["start"]), (2, 1, 3, None))
        self.assertEqual(Path(retry["output"]).name, "1-1-2.json")
        # attempt 2 fails: page 1 fails, the next window starts at page 2 with no cursor
        state = extract.record_result(retry, ["defect 2"])
        self.assertEqual(state["failed_pages"], [{"page": 1, "defects": ["defect 1", "defect 2"]}])
        following = extract.next_windows(out, 4)[0]
        self.assertEqual((following["attempt"], following["first_page"], following["last_page"],
                          following["start"]), (1, 2, 5, None))
        # an accepted window: the next window starts at the end cursor
        write_output(following, [text_item("Text two.", 2), text_item("Text three.", 3)],
                     {"page": 3, "text": "Text three."})
        extract.record_result(following, extract.check_output(following))
        cursor = extract.next_windows(out, 4)[0]
        self.assertEqual((cursor["first_page"], cursor["last_page"], cursor["start"]),
                         (3, 6, {"page": 3, "text": "Text three."}))
        with self.assertRaises(ValueError):
            extract.record_result(following, [])

    def test_record_result_pre_page_retry_and_output_names(self):
        out = self.tmp / "out"
        write_pdf_state(out, self.tmp / "p.pdf", 3, 1)
        # a one-page window without a page before it: no changed window, page 1 fails
        first = extract.next_windows(out, 1)[0]
        self.assertEqual((first["first_page"], first["last_page"]), (1, 1))
        state = extract.record_result(first, ["defect"])
        self.assertEqual([f["page"] for f in state["failed_pages"]], [1])
        # a one-page window with a page before it: retry with the pre-page and no cursor
        second = extract.next_windows(out, 1)[0]
        self.assertEqual((second["first_page"], second["last_page"]), (2, 2))
        extract.record_result(second, ["defect"])
        retry = extract.next_windows(out, 1)[0]
        self.assertEqual((retry["attempt"], retry["first_page"], retry["last_page"], retry["start"]),
                         (2, 1, 2, None))
        self.assertEqual(Path(retry["output"]).name, "1-1-2.json")
        # the next window starts on a page whose output name the sequence used: it gets another output name
        write_output(retry, [text_item("One.", 1), text_item("Two.", 2)], {"page": 2, "text": "Two."})
        extract.record_result(retry, extract.check_output(retry))
        following = extract.next_windows(out, 1)[0]
        self.assertEqual((following["first_page"], following["start"]), (2, {"page": 2, "text": "Two."}))
        self.assertEqual(Path(following["output"]).name, "1-2-1-2.json")
        write_output(following, [text_item("Two more.", 2)], {"page": 2, "text": "Two more."})
        extract.record_result(following, extract.check_output(following))
        self.assertEqual(Path(extract.next_windows(out, 1)[0]["output"]).name, "1-2-1-3.json")

    @unittest.skipUnless(HAVE_POPPLER, "Poppler programs are missing")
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
        self.assertEqual((w3["first_page"], w3["last_page"]), (3, 3))
        extract.record_result(w3, ["defect"])
        w4 = extract.next_windows(out, 2)[0]
        self.assertEqual((w4["attempt"], w4["first_page"], w4["last_page"], w4["start"]), (2, 2, 3, None))
        write_output(w4, [text_item("B.", 2), text_item("C.", 2, top=200), text_item("D.", 3)],
                     {"page": 3, "text": "D."})
        extract.record_result(w4, extract.check_output(w4))
        self.assertEqual(extract.next_windows(out, 2), [])
        failed = extract.failed_page_text(out, "p")
        self.assertEqual([f["page"] for f in failed], [2])
        self.assertIn("Page two text", failed[0]["text"])
        result = extract.stitch(out, "p")
        self.assertEqual(result["dropped"], {w4["output"]: {"texts": [0]}})
        self.assertEqual([(o["pages"], o["dropped"], o["resolved"]) for o in result["overlaps"]], [([2], 1, True)])
        recovery = extract.recovery_input(out, "p")
        self.assertEqual(recovery["outputs"], [{"failed_page": 2, "before": w1["output"], "after": None}])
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
        (out / "pdf" / "p" / "recovery.json").write_text(json.dumps(
            {"producer": "model-y", "source_id": "p", "texts": [text_item("Page two text", 2)], "tables": [],
             "pictures": [], "not_found": [{"page": 2, "description": "figure 1"}]}))
        self.assertEqual(extract.check_recovery(out, "p"), [])
        gaps = extract.assemble(out, "p")
        self.assertEqual(gaps["failed_pages"], [])
        self.assertEqual([p["description"] for p in gaps["not_found"]], ["figure 1"])
        document = DoclingDocument.model_validate(json.loads(target.read_text()))
        self.assertEqual([t.text for t in document.texts], ["Scope", "A.", "Page two text", "D."])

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
        write_output(w4, [text_item("X.", 2), text_item("D.", 3)], {"page": 3, "text": "D."})
        extract.record_result(w4, [])
        with mock.patch.object(extract, "failed_page_text", return_value=[]):
            result = extract.stitch(out, "p")
        self.assertEqual([(o["pages"], o["resolved"]) for o in result["overlaps"]], [([2], False)])
        recovery = extract.recovery_input(out, "p")
        self.assertEqual(recovery["outputs"], [{"overlap_pages": [2], "before": w1["output"], "after": w4["output"]}])

    @unittest.skipUnless(HAVE_POPPLER, "Poppler programs are missing")
    def test_cli_extract_and_plan(self):
        listing, out = make_sources(self.tmp)
        base = [sys.executable, "-B", str(ROOT / "kb" / "extract.py")]
        done = subprocess.run(base + ["--source-list", str(listing), "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = subprocess.run(base + ["plan", "--out", str(out), "--short-pdf-pages", "2"], capture_output=True,
                              text=True)
        self.assertEqual(json.loads(done.stdout), {"sequences": {"scan": 1}})
        self.assertEqual(json.loads((out / "pdf" / "scan" / "plan.json").read_text())["sequences"],
                         [{"sequence": 1, "first_page": 1, "last_page": 3}])
        done = subprocess.run(base + ["--out", str(out)], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("--source-list", done.stderr)

    def test_pdf_metadata_gives_no_edition(self):
        tool = self.tmp / "bin" / "pdfinfo"
        tool.parent.mkdir()
        tool.write_text("#!/bin/sh\nprintf 'Title: T\\nSubject: Knowledge engineering\\nAuthor: Org\\n'\n")
        tool.chmod(0o755)
        with mock.patch.dict("os.environ", {"PATH": str(tool.parent)}):
            meta = extract.pdf_metadata(self.tmp / "x.pdf")
        self.assertEqual((meta["title"], meta["publisher"], meta["edition"]), ("T", "Org", None))

    def test_program_comes_from_path(self):
        with mock.patch.dict("os.environ", {"PATH": str(self.tmp)}):
            with self.assertRaisesRegex(FileNotFoundError, "PATH"):
                extract.program("pdfinfo")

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
                     "max-ocr-agents", "_local", "tmp/"):
            self.assertNotIn(text, source, f"extract.py holds {text}")
        self.assertNotIn("write_source_list", source.replace("acquire.write_source_list", ""))
        acquire_source = (ROOT / "kb" / "acquire.py").read_text()
        for text in ("write_record", ".acquisition.json"):
            self.assertNotIn(text, acquire_source)


if __name__ == "__main__":
    unittest.main()
