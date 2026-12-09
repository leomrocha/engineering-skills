import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kb import extract

FIX = Path(__file__).resolve().parent / "fixtures"
HAVE_POPPLER = all((extract.BIN / n).exists() for n in ("pdftotext", "pdfinfo", "pdfimages", "pdftoppm"))


class ExtractTest(unittest.TestCase):
    def run_extract(self, tmp):
        src = Path(tmp) / "src"
        src.mkdir()
        for name in ("extract_fixture.html", "extract_fixture.pdf"):
            if (FIX / name).exists():
                shutil.copy(FIX / name, src / name)
        return extract.main(src, Path(tmp) / "out"), Path(tmp) / "out"

    def test_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            m, out = self.run_extract(tmp)
            entry = next(e for e in m["files"] if e["file"].endswith(".html"))
            path = out / "txt" / "extract_fixture.html.txt"
            text = path.read_text(encoding="utf-8")
            self.assertIn("#[h1 id=top] Title", text)
            self.assertIn("first paragraph", text)
            self.assertNotIn("hidden()", text)
            self.assertEqual(entry["output_sha256"], extract.sha256_file(path))

    def test_markdown_copy_and_acquisition_record_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "S1.md").write_text("# Head\n\nBody text.\n", encoding="utf-8")
            (src / "S1.md.acquisition.json").write_text('{"licence": "CC-BY"}', encoding="utf-8")
            m = extract.main(src, Path(tmp) / "out")
            self.assertEqual([e["file"] for e in m["files"]], ["S1.md"])
            self.assertEqual(m["files"][0]["metadata"]["title"], "Head")
            self.assertEqual(m["files"][0]["metadata"]["licence"], "CC-BY")
            path = Path(tmp) / "out" / "txt" / "S1.md.txt"
            self.assertEqual(path.read_text(encoding="utf-8"), "# Head\n\nBody text.\n")

    @unittest.skipUnless(HAVE_POPPLER and (FIX / "extract_fixture.pdf").exists(),
                         "poppler programs or the PDF fixture are missing")
    def test_pdf_and_determinism(self):
        with tempfile.TemporaryDirectory() as tmp:
            m, out = self.run_extract(tmp)
            entry = next(e for e in m["files"] if e["file"].endswith(".pdf"))
            path = out / "txt" / "extract_fixture.pdf.txt"
            self.assertEqual(entry["page_classes"], ["text"])
            self.assertIn("=== page 1 (text) ===", path.read_text())
            self.assertEqual(entry["image_count"], 0)
            first = path.read_bytes()
            m2 = extract.main(Path(tmp) / "src", Path(tmp) / "out")
            self.assertEqual(first, path.read_bytes())
            self.assertEqual(m["files"], m2["files"])
            json.loads((out / "manifest.json").read_text())

    def test_metadata_of_html_markdown_turtle(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "a.html").write_text(
                '<html><head><title> Page  Title </title><meta name="DC.publisher" content="Org A">'
                '<meta name="version" content="v1"><link rel="canonical" href="https://a.example/p"></head>'
                '<body><h1>T</h1></body></html>', encoding="utf-8")
            (src / "b.md").write_text("---\ntitle: \"Doc B\"\npublisher: Org B\nedition: 2\n"
                                      "url: https://b.example/\n---\n# Other\n", encoding="utf-8")
            (src / "c.ttl").write_text(
                '@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix dcterms: <http://purl.org/dc/terms/> .\n'
                '<http://c.example/onto> a owl:Ontology ; dcterms:title "Onto C" ; dcterms:publisher "Org C" ;\n'
                '  owl:versionInfo "3.0" ; dcterms:license <http://license.example/x> .\n', encoding="utf-8")
            (src / "c.ttl.acquisition.json").write_text(
                '{"download_url": "https://c.example/c.ttl", "licence": "MIT"}', encoding="utf-8")
            m = extract.main(src, Path(tmp) / "out")
            meta = {e["file"]: e["metadata"] for e in m["files"]}
            self.assertEqual(meta["a.html"], dict(
                title="Page Title", publisher="Org A", edition="v1", url="https://a.example/p", licence=None,
                download_url=None, sha256=extract.sha256_file(src / "a.html")))
            self.assertEqual((meta["b.md"]["title"], meta["b.md"]["publisher"], meta["b.md"]["edition"],
                              meta["b.md"]["url"]), ("Doc B", "Org B", "2", "https://b.example/"))
            self.assertEqual((meta["c.ttl"]["title"], meta["c.ttl"]["publisher"], meta["c.ttl"]["edition"],
                              meta["c.ttl"]["url"]), ("Onto C", "Org C", "3.0", "http://c.example/onto"))
            self.assertEqual((meta["c.ttl"]["licence"], meta["c.ttl"]["download_url"]),
                             ("MIT", "https://c.example/c.ttl"))
            self.assertIsNone(next(e for e in m["files"] if e["file"] == "c.ttl")["output"])

    def test_no_default_path_and_required_arguments(self):
        source = Path(extract.__file__).read_text(encoding="utf-8")
        for text in ("_local", "tmp/", "REGISTER", "DEFAULT_"):
            self.assertNotIn(text, source)
        done = subprocess.run([sys.executable, "-B", extract.__file__], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("--sources", done.stderr)


if __name__ == "__main__":
    unittest.main()
