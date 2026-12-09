import json
import shutil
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

    def test_markdown_copy_and_register_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "S1.md").write_text("# Head\n\nBody text.\n", encoding="utf-8")
            (src / "REGISTER.md").write_text("# Register\n", encoding="utf-8")
            m = extract.main(src, Path(tmp) / "out")
            self.assertEqual([e["file"] for e in m["files"]], ["S1.md"])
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


if __name__ == "__main__":
    unittest.main()
