"""Tests of kb/extract.py on a temporary folder: HTML, Markdown, image-only PDF, split and merge."""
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
        self.assertEqual(json.loads((out / "ocr" / "images.json").read_text()), {"count": 0, "images": []})

    def test_missing_file_of_an_entry_stops(self):
        listing, out = make_sources(self.tmp, with_pdf=False)
        (self.tmp / "src" / "b.md").unlink()
        with self.assertRaisesRegex(ValueError, "no file"):
            extract.main(listing, out)

    @unittest.skipUnless(HAVE_POPPLER, "Poppler programs are missing")
    def test_image_only_pdf_gives_page_images_split_and_merge(self):
        listing, out = make_sources(self.tmp)
        manifest = extract.main(listing, out)
        entry = next(e for e in manifest["files"] if e["id"] == "scan")
        self.assertEqual(entry["page_classes"], ["image"] * 3)
        listed = json.loads((out / "ocr" / "images.json").read_text())
        self.assertEqual(listed["count"], 3)
        self.assertEqual([(i["source_id"], i["page"], i["kind"]) for i in listed["images"]],
                         [("scan", 1, "page"), ("scan", 2, "page"), ("scan", 3, "page")])
        first = listed["images"][0]
        self.assertTrue((out / first["image"]).is_file())
        self.assertEqual(first["docling"], "docling/scan.json")
        self.assertEqual(first["bbox"], [0, 0, 425.0, 550.0])
        self.assertEqual(extract.split(out, 2), [2, 1])
        groups = [json.loads((out / "ocr" / f"group-{n}" / "group.json").read_text()) for n in (1, 2)]
        self.assertEqual([[i["page"] for i in g["images"]] for g in groups], [[1, 3], [2]])
        self.assertEqual(extract.split(out, 4), [1, 1, 1, 0])
        self.assertFalse((out / "ocr" / "group-5").exists())
        with self.assertRaises(ValueError):
            extract.split(out, 0)
        # merge: one result file for page 2
        result = extract.result_path(out, listed["images"][1])
        result.write_text(json.dumps(dict(producer="agent-model-1", items=[
            dict(text="Heading", label="section_header", bbox=[10, 10, 210, 60]),
            dict(text="Body line", label="text", bbox=[10, 100, 425, 150]),
            dict(text="", label="text"), dict(text="odd", label="picture", page=2)])))
        report = extract.merge(out)
        self.assertEqual((report["merged"], report["items"], report["skipped_items"]), (1, 3, 1))
        self.assertEqual(report["missing"], [listed["images"][0]["id"], listed["images"][2]["id"]])
        document = json.loads((out / "docling" / "scan.json").read_text())
        texts = document["texts"]
        self.assertEqual([t["text"] for t in texts], ["Heading", "Body line", "odd"])
        self.assertEqual(texts[0]["label"], "section_header")
        self.assertEqual(texts[2]["label"], "text")
        self.assertEqual(texts[0]["prov"][0]["page_no"], 2)
        self.assertEqual(texts[0]["meta"]["ocr__producer"], "agent-model-1")
        self.assertEqual(texts[0]["meta"]["ocr__image"], "scan-p0002")
        box = texts[1]["prov"][0]["bbox"]
        self.assertEqual((box["l"], box["r"]), (10 * 425.0 / first["width_px"], 425 * 425.0 / first["width_px"]))
        manifest = json.loads((out / "manifest.json").read_text())
        entry = next(e for e in manifest["files"] if e["id"] == "scan")
        self.assertEqual(entry["docling_sha256"], extract.sha256_file(out / "docling" / "scan.json"))
        self.assertEqual(extract.merge(out)["already_merged"], 1)
        self.assertEqual(len(json.loads((out / "docling" / "scan.json").read_text())["texts"]), 3)
        # split: only the images without a valid result file
        self.assertEqual(extract.split(out, 2), [1, 1])
        # merge: a result file without the key producer is invalid and adds no item
        extract.result_path(out, listed["images"][0]).write_text(json.dumps(dict(
            producer_model_id="agent-model-1", items=[dict(text="Page one")])))
        report = extract.merge(out)
        self.assertEqual([i["id"] for i in report["invalid"]], [listed["images"][0]["id"]])
        self.assertIn("producer", report["invalid"][0]["reason"])
        self.assertEqual(report["missing"], [listed["images"][2]["id"]])
        self.assertEqual(len(json.loads((out / "docling" / "scan.json").read_text())["texts"]), 3)

    @unittest.skipUnless(HAVE_POPPLER, "Poppler programs are missing")
    def test_cli_extract_split_merge(self):
        listing, out = make_sources(self.tmp)
        base = [sys.executable, "-B", str(ROOT / "kb" / "extract.py")]
        done = subprocess.run(base + ["--source-list", str(listing), "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = subprocess.run(base + ["split", "--out", str(out), "--ocr-agents", "2"], capture_output=True, text=True)
        self.assertEqual(json.loads(done.stdout), {"groups": [2, 1]})
        done = subprocess.run(base + ["merge", "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(len(json.loads(done.stdout)["missing"]), 3)
        done = subprocess.run(base + ["--out", str(out)], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("--source-list", done.stderr)
        done = subprocess.run(base + ["split", "--out", str(out)], capture_output=True, text=True)
        self.assertIn("--ocr-agents", done.stderr)

    @unittest.skipUnless(HAVE_POPPLER and (FIX / "extract_fixture.pdf").exists() and extract.models_present(),
                         "Poppler programs, the PDF fixture or the Docling models are missing")
    def test_text_pdf_with_docling(self):
        src = self.tmp / "src"
        src.mkdir()
        shutil.copy(FIX / "extract_fixture.pdf", src / "t.pdf")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="t", path="src/t.pdf")])
        manifest = extract.main(listing, self.tmp / "out")
        self.assertEqual(manifest["files"][0]["page_classes"], ["text"])
        document = json.loads((self.tmp / "out" / "docling" / "t.json").read_text())
        self.assertTrue(document["texts"])
        self.assertEqual(json.loads((self.tmp / "out" / "ocr" / "images.json").read_text())["count"], 0)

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
        for text in ("tesseract", "acquisition_record", "use_bin", "--bin", ".acquisition.json", "urllib",
                     "max-ocr-agents", "_local", "tmp/"):
            self.assertNotIn(text, source, f"extract.py holds {text}")
        self.assertNotIn("write_source_list", source.replace("acquire.write_source_list", ""))
        acquire_source = (ROOT / "kb" / "acquire.py").read_text()
        for text in ("write_record", ".acquisition.json"):
            self.assertNotIn(text, acquire_source)


if __name__ == "__main__":
    unittest.main()
