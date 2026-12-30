"""Tests of the .txt reader of kb/extract.py (text_document) and of the default folder of the Docling extractions
(kb_extractions): $PWD/_local/sources/NAME without the key extractions of kb.json and without --extractions."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import acquire  # noqa: E402
import extract  # noqa: E402

# 3 paragraphs: a paragraph of 2 lines, a line with only white space between paragraphs, and 2 empty lines at the end.
TEXT = "First paragraph, line one.\nFirst paragraph, line two.  \n\nSecond paragraph.\n   \n\nThird paragraph.\n\n\n"


def items(document):
    """(text, locator) of each text item of the DoclingDocument document, in document order."""
    return [(item.text, getattr(item.meta, extract.LOCATOR_META, None)) for item, _ in document.iterate_items()]


class TextDocumentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_three_paragraphs_give_three_items_with_their_line_locators(self):
        src = self.tmp / "notes.txt"
        src.write_text(TEXT, encoding="utf-8")
        document = extract.text_document(src, "T1", extract.sha256_file(src))
        self.assertEqual(items(document), [
            ("First paragraph, line one.\nFirst paragraph, line two.", "line 1"),
            ("Second paragraph.", "line 4"),
            ("Third paragraph.", "line 7")])
        self.assertEqual((document.name, document.origin.filename, document.origin.mimetype),
                         ("T1", "notes.txt", extract.TEXT_MIMETYPE))

    def test_crlf_line_ends_and_a_byte_order_mark_keep_the_line_numbers(self):
        src = self.tmp / "crlf.txt"
        src.write_bytes(b"\xef\xbb\xbfAlpha\r\n\r\nBeta\r\nGamma\r\n")
        document = extract.text_document(src, "T2", extract.sha256_file(src))
        self.assertEqual(items(document), [("Alpha", "line 1"), ("Beta\nGamma", "line 3")])

    def test_a_form_feed_and_u2028_end_no_line(self):
        # Only LF, CR and CR LF end a line, as in the line count of grep -n: a page end of a text file (form feed)
        # moves no locator.
        src = self.tmp / "pages.txt"
        src.write_bytes("Page one.\n\x0c\nPage two.\n\nAlpha\u2028beta\x0bgamma\n\nLast.\n".encode("utf-8"))
        document = extract.text_document(src, "T3", extract.sha256_file(src))
        self.assertEqual(items(document), [("Page one.", "line 1"), ("Page two.", "line 3"),
                                           ("Alpha\u2028beta\x0bgamma", "line 5"), ("Last.", "line 7")])

    def test_a_utf16_or_utf32_file_with_a_byte_order_mark_decodes_with_that_encoding(self):
        for encoding in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            src = self.tmp / f"{encoding}.txt"
            src.write_bytes(("\ufeffÉté\n\nZweite Zeile\n").encode(encoding))
            document = extract.text_document(src, "T4", extract.sha256_file(src))
            self.assertEqual(items(document), [("Été", "line 1"), ("Zweite Zeile", "line 3")], encoding)

    def test_each_paragraph_gives_one_span_with_its_line_locator(self):
        import passages
        src = self.tmp / "notes.txt"
        src.write_text(TEXT, encoding="utf-8")
        target = self.tmp / "T1.json"
        extract.text_document(src, "T1", extract.sha256_file(src)).save_as_json(target)
        text, spans = passages.spans(target)
        self.assertEqual([span["locator"] for span in spans], ["line 1", "line 4", "line 7"])
        self.assertEqual([text[span["start"]:span["end"]] for span in spans],
                         ["First paragraph, line one.\nFirst paragraph, line two.\n", "Second paragraph.\n",
                          "Third paragraph.\n"])

    def test_txt_suffix_is_class_docling(self):
        self.assertEqual(extract.entry_class(Path("a.txt")), "docling")
        self.assertEqual(extract.entry_class(Path("a.TXT")), "docling")
        self.assertIn(".txt", extract.DOCLING_SUFFIXES)

    def test_extraction_writes_one_docling_file_and_a_second_run_keeps_it(self):
        (self.tmp / "notes.txt").write_text(TEXT, encoding="utf-8")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="T1", path="notes.txt", title="Notes")])
        out = self.tmp / "out"
        manifest = extract.main(listing, out)
        entry, = manifest["files"]
        self.assertEqual((entry["class"], entry["docling"]), ("docling", "docling/T1.json"))
        self.assertEqual(entry["docling_sha256"], extract.sha256_file(out / "docling" / "T1.json"))
        self.assertIn("docling-core", entry["tools"])
        self.assertEqual(entry["metadata"]["title"], "Notes")
        from docling_core.types.doc import DoclingDocument
        document = DoclingDocument.load_from_json(out / "docling" / "T1.json")
        self.assertEqual([locator for _, locator in items(document)], ["line 1", "line 4", "line 7"])
        manifest = extract.main(listing, out)
        self.assertEqual((manifest["extracted"], manifest["kept"]), ([], ["T1"]))

    def test_each_markup_text_gives_its_text_and_its_type_and_a_pgp_file_stays_unsupported(self):
        texts = {"a.rst": "Title\n=====\n\nThe load is 5 kN.\n", "b.Rmd": "# Title\n\nThe load is 5 kN.\n",
                 "c.asc": "= Title\n\nThe load is 5 kN.\n", "d.ORG": "* Title\n\nThe load is 5 kN.\n",
                 "e.asc": "\n-----BEGIN PGP SIGNATURE-----\n\nabcd\n-----END PGP SIGNATURE-----\n"}
        for name, text in texts.items():
            (self.tmp / name).write_text(text, encoding="utf-8")
        listing, out = self.tmp / "sources.jsonl", self.tmp / "out"
        acquire.write_source_list(listing, [dict(id=name[0], path=name) for name in texts])
        found = {row["id"]: row for row in extract.main(listing, out)["files"]}
        from docling_core.types.doc import DoclingDocument
        for name, form in (("a", "rst"), ("b", "rmd"), ("c", "asc"), ("d", "org")):
            self.assertEqual((found[name]["class"], found[name]["text_format"]), ("docling", form))
            document = DoclingDocument.load_from_json(out / found[name]["docling"])
            self.assertEqual(items(document)[-1], ("The load is 5 kN.", "line 4" if name == "a" else "line 3"))
        self.assertEqual((found["e"]["class"], found["e"]["class_reason"], found["e"]["docling"]),
                         ("unsupported", extract.PGP_REASON, None))
        self.assertEqual([row["reason"] for row in extract.inventory(listing)["unsupported"]], [extract.PGP_REASON])
        self.assertEqual(extract.main(listing, out)["kept"], [name[0] for name in texts])

    def test_each_form_of_a_pgp_file_is_unsupported_and_an_example_in_a_block_is_not(self):
        header = "-----BEGIN PGP SIGNATURE-----\n\nabcd\n-----END PGP SIGNATURE-----\n"
        forms = dict(a=header.encode("utf-16"), b=header.encode("utf-16-le"), c=b"\f" + header.encode(), d=("\xa0" + header).encode(),
                     e=b"\xa0" + header.encode(), f=("The signature of the file:\n" + header).encode(), g=header.encode("utf-8-sig"))
        guide = ("= Check a file\n\nThe file looks like this:\n\n----\n" + header + "----\n\nThe load is 5 kN.\n").encode()
        for name, data in dict(forms, h=guide).items():
            (self.tmp / f"{name}.asc").write_bytes(data)
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id=name, path=f"{name}.asc") for name in (*forms, "h")])
        rows = extract.inventory(listing)["unsupported"]
        self.assertEqual([(row["id"], row["reason"]) for row in rows], [(name, extract.PGP_REASON) for name in forms])

    def test_a_missing_or_changed_docling_file_gives_a_new_extraction(self):
        (self.tmp / "notes.txt").write_text(TEXT, encoding="utf-8")
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="T1", path="notes.txt")])
        out = self.tmp / "out"
        extract.main(listing, out)
        docling = out / "docling" / "T1.json"
        original = docling.read_bytes()
        docling.write_bytes(original + b" ")
        manifest = extract.main(listing, out)
        self.assertEqual((manifest["extracted"], manifest["kept"]), (["T1"], []))
        self.assertEqual(docling.read_bytes(), original)
        docling.unlink()
        manifest = extract.main(listing, out)
        self.assertEqual((manifest["extracted"], manifest["kept"]), (["T1"], []))
        self.assertEqual(docling.read_bytes(), original)


class TextEncodingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "out"

    def read(self, data, **entry):
        """(texts, gaps, printed text) of a source notes.txt with the bytes data."""
        (self.tmp / "notes.txt").write_bytes(data)
        listing = self.tmp / "sources.jsonl"
        acquire.write_source_list(listing, [dict(id="t", path="notes.txt", **entry)])
        manifest = extract.main(listing, self.out)
        document = json.loads((self.out / "docling" / "t.json").read_text(encoding="utf-8"))
        return ([item["text"] for item in document["texts"]], manifest["files"][0].get("source_gaps", []),
                "\n".join(extract.report_lines(manifest)))

    def test_file_without_a_stated_encoding_keeps_the_signs_and_names_the_open_point(self):
        texts, gaps, printed = self.read("Bore 20 µm ± 5 °C\n".encode("cp1252"))
        self.assertEqual(texts, ["Bore 20 µm ± 5 °C"])
        self.assertIn("the source list states no encoding (bytes: 3, lines: 1)", gaps[0])
        self.assertIn("a unit sign, a tolerance sign", gaps[0])
        self.assertIn("source t, content: " + gaps[0], printed)

    def test_stated_encoding_gives_no_gap(self):
        self.assertEqual(self.read("Bore 20 µm ± 5 °C\n".encode("cp1252"), encoding="windows-1252")[:2],
                         (["Bore 20 µm ± 5 °C"], []))
        self.assertEqual(self.read("Длина 5\n".encode("iso8859-5"), encoding="iso8859-5")[:2], (["Длина 5"], []))

    def test_unknown_encoding_name_gives_a_gap_and_the_text(self):
        texts, gaps, _ = self.read(b"Plain text\n", encoding="no-such-code")
        self.assertEqual(texts, ["Plain text"])
        self.assertIn("'no-such-code'", gaps[0])

    def test_encoding_name_without_a_text_decoder_gives_a_gap_and_the_text(self):
        source = Path(tempfile.mkdtemp()) / "a.txt"
        self.addCleanup(shutil.rmtree, source.parent)
        source.write_text("bore 20", encoding="utf-8")
        for name in ("undefined", "hex", "cp99"):
            with self.subTest(name=name):
                encoding, _, gaps = extract.text_encoding(source, name)
                self.assertEqual((encoding, len(gaps)), ("utf-8-sig", 1))
                self.assertIn(f"the encoding {name!r}, and no decoder of this name reads text", gaps[0])

    def test_one_wrong_byte_changes_no_other_sign(self):
        texts, gaps, _ = self.read("20 µm ± 5 °C\n".encode() + b"caf\xe9\n")
        self.assertEqual(texts, ["20 µm ± 5 °C\ncafé"])
        self.assertIn("(bytes: 1, lines: 2)", gaps[0])
        self.assertIn("read other signs as UTF-8 (lines: 1)", gaps[0])

    def test_byte_without_a_sign_gives_the_replacement_sign_and_a_gap(self):
        texts, gaps, _ = self.read(b"a \x81 b\n")
        self.assertEqual((texts, len(gaps)), (["a \ufffd b"], 1))
        texts, gaps, _ = self.read(b"a \x81 b\n", encoding="windows-1252")
        self.assertEqual(texts, ["a \ufffd b"])
        self.assertIn("the original characters are unknown (lines: 1)", gaps[0])

    def test_replacement_sign_of_the_source_gives_no_gap(self):
        self.assertEqual(self.read("a \ufffd b\n".encode())[:2], (["a \ufffd b"], []))

    def test_text_document_of_an_earlier_reader_stays_when_its_text_is_equal(self):
        for data, action in ((b"Plain text\n", "kept"), ("5 °C\n".encode("cp1252"), "extracted")):
            with self.subTest(action=action):
                self.read(data)
                manifest = extract.read_manifest(self.out)
                del manifest["files"][0]["reader"]
                extract.write_json(self.out / "manifest.json", manifest, 2)
                again = extract.main(self.tmp / "sources.jsonl", self.out)
                self.assertEqual(again[action], ["t"])
                self.assertIn("reader", again["files"][0])


class DefaultExtractionsFolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.kb = self.tmp / "kb" / "kb-a"
        self.kb.mkdir(parents=True)
        (self.kb / "notes.txt").write_text(TEXT, encoding="utf-8")
        self.listing = self.kb / "sources.jsonl"
        acquire.write_source_list(self.listing, [dict(id="T1", path="notes.txt")])
        self.work = self.tmp / "work"
        self.work.mkdir()

    def extract(self, out, *options):
        """Run the extract command with the current working directory self.work. Returns the location of the copy in
        the source list entry."""
        done = subprocess.run([sys.executable, "-B", str(ROOT / "kb" / "extract.py"), "--source-list",
                               str(self.listing), "--out", str(self.tmp / out), *options],
                              cwd=self.work, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return acquire.read_source_list(self.listing)[0]["extraction"]

    def test_no_key_gives_the_default_folder_under_the_working_directory(self):
        default = self.work / "_local" / "sources" / "kb-a"
        location = self.extract("out1")
        self.assertTrue((default / "T1.json").is_file())
        self.assertEqual((self.kb / location).resolve(), default / "T1.json")

    def test_the_key_and_the_option_each_change_the_folder(self):
        (self.kb / extract.KB_FILE).write_text(json.dumps({"domain": "kb-a", "extractions": "../../sources/kb-a"}))
        location = self.extract("out1")
        self.assertEqual(location, "../../sources/kb-a/T1.json")
        self.assertTrue((self.tmp / "sources" / "kb-a" / "T1.json").is_file())
        location = self.extract("out2", "--extractions", str(self.tmp / "chosen"))
        self.assertEqual((self.kb / location).resolve(), self.tmp / "chosen" / "T1.json")
        self.assertFalse((self.work / "_local").exists())

    def test_kb_extractions_gives_the_default_without_the_key(self):
        self.assertEqual(extract.kb_extractions(self.kb), Path.cwd() / "_local" / "sources" / "kb-a")


if __name__ == "__main__":
    unittest.main()
