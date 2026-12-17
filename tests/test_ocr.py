"""Synthetic OCR and reviewer-transcription integration tests for KB discovery."""

import hashlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))
sys.path.insert(0, str(ROOT / "tests"))

import discovery
import extract
import ocr
import passages
from test_extract import make_pdf


class OCRIntegrationTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pdf = self.root / "source.pdf"
        make_pdf(self.pdf, [(200, 300, ""), (200, 300, "")], crop_boxes=[[10, 20, 190, 280]] * 2)
        self.source_sha256 = discovery._digest(self.pdf)
        self.source_id = "source-one"
        self.edition_id = "edition-A"
        self.language = "en"
        self.source_list = self.root / "sources.jsonl"
        self.source_list.write_text(json.dumps({
            "id": self.source_id, "path": self.pdf.name, "title": "Synthetic scan",
            "edition": self.edition_id, "language": self.language, "sha256": self.source_sha256,
        }) + "\n", encoding="utf-8")
        self.pages = self.root / "pending-pages.jsonl"
        self.pages.write_text("".join(json.dumps({
            "locator": f"PDF physical page {page}", "page_number": page,
            "content": "", "text_status": "no_native_text", "ocr_status": "pending",
            "evidence": {"synthetic_page_state": "no_native_text"},
        }) + "\n" for page in (1, 2)), encoding="utf-8")
        self.db_path = self.root / "canonical.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as db:
            with db:
                db.execute("CREATE TABLE asserted_fact(subject TEXT, predicate TEXT, object TEXT)")
                db.execute("INSERT INTO asserted_fact VALUES('existing','p','o')")
                discovery._install_schema(db)
        initial = self.root / "initial-batch"
        discovery.prepare_batch(self.source_list, self.source_id, initial, edition_id=self.edition_id,
                                page_records=self.pages, source_kind="pdf", text_status="metadata_only",
                                ocr_status="pending")
        discovery.import_batch(self.db_path, initial)
        self.page_id = discovery._stable_id(self.source_id, self.edition_id, "PDF physical page 2")

    def _rendered_fixture(self):
        image_path = self.root / "rendered-page.png"
        info = ocr.render_page(self.pdf, 2, image_path, scale=1.5)
        raw_path = self.root / "raw-result.json"
        raw_path.write_text(json.dumps({
            "rec_texts": ["Synthetic scan title", "Recognized timber line."],
            "rec_boxes": [[0, 0, info["width"] // 2, info["height"] // 10],
                          [0, info["height"] // 5, info["width"], info["height"] // 3]],
            "rec_scores": [0.91, 0.87],
        }), encoding="utf-8")
        model = {"id": "PP-OCRv6_medium", "detector_sha256": "a" * 64,
                 "recognizer_sha256": "b" * 64}
        return image_path, info, raw_path, model

    def _record(self, page=2):
        with closing(sqlite3.connect(self.db_path)) as db:
            db.row_factory = sqlite3.Row
            return dict(db.execute("SELECT * FROM discovery_record WHERE discovery_id=?",
                                   (discovery._stable_id(self.source_id, self.edition_id,
                                                        f"PDF physical page {page}"),)).fetchone())

    def test_offline_ocr_assembles_docling_imports_candidate_and_retries(self):
        image, info, raw, model = self._rendered_fixture()
        output = self.root / "ocr-batch"
        completion = ocr.build_completion(
            output, db_path=self.db_path, discovery_id=self.page_id, source_pdf=self.pdf,
            page_number=2, method="offline_ocr", language="en",
            page_payload_sha256=info["sha256"], image_size=(info["width"], info["height"]),
            image_path=image, raw_result=raw, model=model)
        self.assertEqual(completion["status"], "candidate")
        checked = discovery._validated_ocr_completion(output)
        self.assertEqual(checked["method"], "offline_ocr")
        document_path = output / completion["docling_file"]
        from docling_core.types.doc import DoclingDocument
        document = DoclingDocument.model_validate_json(document_path.read_text(encoding="utf-8"))
        self.assertEqual(document.texts[0].prov[0].page_no, 2)
        self.assertEqual(document.texts[0].meta.pdf__confidence, 0.91)
        self.assertEqual(document.texts[0].meta.pdf__method, "offline_ocr")
        self.assertEqual(document.texts[0].meta.pdf__reading_order, 0)
        self.assertAlmostEqual(document.texts[0].prov[0].bbox.r, 90.0)
        self.assertAlmostEqual(document.texts[0].prov[0].bbox.b, 26.0)
        self.assertEqual(document.texts[0].prov[0].bbox.coord_origin.value, "TOPLEFT")
        span_text, spans = passages.spans(document_path, "docling")
        self.assertIn("Recognized timber line.", span_text)
        self.assertTrue(spans)

        before_independent = self._record(page=1)
        first = discovery.import_batch(self.db_path, output)
        self.assertEqual((first["outcome"], first["text_status"], first["ocr_status"], first["retry"]),
                         ("complete", "ocr_candidate", "complete", False))
        candidate = self._record()
        self.assertEqual(candidate["content"], completion["content"])
        self.assertEqual(candidate["language"], "en")
        self.assertEqual(candidate["language_declared"], "en")
        self.assertEqual(candidate["language_candidate"], "en")
        self.assertEqual(candidate["language_status"], "declared")
        evidence = json.loads(candidate["evidence_json"])
        self.assertEqual(evidence["ocr_completion"]["method"], "offline_ocr")
        self.assertEqual(evidence["ocr_completion"]["docling_sha256"], completion["docling_sha256"])
        self.assertEqual(self._record(page=1), before_independent)
        with closing(sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows, state = discovery.search_discoveries(db, {"query": "Recognized timber", "page_size": 10})
            self.assertEqual(state["outcome"], "complete")
            self.assertEqual([row["discovery_id"] for row in rows], [self.page_id])
            self.assertEqual(rows[0]["text_status"], "ocr_candidate")
            self.assertEqual(db.execute("SELECT count(*) FROM asserted_fact").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT ocr_status FROM discovery_source WHERE source_id=?",
                                        (self.source_id,)).fetchone()[0], "pending")
            catalog = discovery.get_discovery(db, self.source_id, self.edition_id, page=2)
            self.assertEqual(catalog["text_status"], "ocr_candidate")
            self.assertEqual(catalog["records"][0]["text_status"], "ocr_candidate")
        retry = discovery.import_batch(self.db_path, output)
        self.assertTrue(retry["retry"])
        self.assertEqual(self._record(), candidate)

    def test_blank_output_remains_pending_and_bad_raw_result_does_not_change_source(self):
        image, info, raw, model = self._rendered_fixture()
        raw.write_text(json.dumps({"rec_texts": [], "rec_boxes": [], "rec_scores": []}), encoding="utf-8")
        before = self._record()
        blank = self.root / "blank-batch"
        completion = ocr.build_completion(
            blank, db_path=self.db_path, discovery_id=self.page_id, source_pdf=self.pdf,
            page_number=2, method="offline_ocr", language="en",
            page_payload_sha256=info["sha256"], image_size=(info["width"], info["height"]),
            image_path=image, raw_result=raw, model=model)
        self.assertEqual((completion["status"], completion["content"]), ("pending", ""))
        blank_result = discovery.import_batch(self.db_path, blank)
        self.assertEqual(blank_result["outcome"], "pending")
        self.assertEqual(self._record(), before)

        raw.write_text(json.dumps({"rec_texts": ["bad"], "rec_boxes": [], "rec_scores": [1.2]}),
                       encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "counts differ"):
            ocr.build_completion(
                self.root / "malformed-batch", db_path=self.db_path, discovery_id=self.page_id,
                source_pdf=self.pdf, page_number=2, method="offline_ocr", language="en",
                page_payload_sha256=info["sha256"], image_size=(info["width"], info["height"]),
                image_path=image, raw_result=raw, model=model)
        self.assertEqual(self._record(), before)

    def test_agent_transcription_uses_docling_without_ocr_dependency_or_score(self):
        text_path = self.root / "agent-transcription.txt"
        text_path.write_text("Reviewer transcription with physical page provenance.\n", encoding="utf-8")
        output = self.root / "transcription-batch"
        with patch("ocr.subprocess.run", side_effect=AssertionError("transcription must not invoke PaddleOCR")):
            completion = ocr.run_transcription(db_path=self.db_path, discovery_id=self.page_id,
                                               source_pdf=self.pdf, transcription_file=text_path,
                                               output_dir=output, language="en", page_number=2)
        self.assertEqual(completion["method"], "agent_transcription")
        self.assertIsNone(completion["image_file"])
        self.assertEqual(completion["model"], {})
        document_path = output / completion["docling_file"]
        from docling_core.types.doc import DoclingDocument
        document = DoclingDocument.model_validate_json(document_path.read_text(encoding="utf-8"))
        meta = document.texts[0].meta.model_dump(mode="json", exclude_none=True)
        self.assertEqual(meta["pdf__method"], "agent_transcription")
        self.assertNotIn("pdf__confidence", meta)
        self.assertIn("Reviewer transcription", passages.spans(document_path, "docling")[0])
        result = discovery.import_batch(self.db_path, output)
        self.assertEqual((result["text_status"], result["ocr_status"]), ("ocr_candidate", "complete"))
        self.assertEqual(self._record()["language_declared"], "en")

    def test_stale_pending_snapshot_rolls_back_without_fts_or_fact_changes(self):
        image, info, raw, model = self._rendered_fixture()
        output = self.root / "stale-batch"
        ocr.build_completion(output, db_path=self.db_path, discovery_id=self.page_id,
                             source_pdf=self.pdf, page_number=2, method="offline_ocr", language="en",
                             page_payload_sha256=info["sha256"], image_size=(info["width"], info["height"]),
                             image_path=image, raw_result=raw, model=model)
        with closing(sqlite3.connect(self.db_path)) as db:
            with db:
                db.execute("UPDATE discovery_record SET evidence_json=? WHERE discovery_id=?",
                           (json.dumps({"concurrent_evidence": "new"}), self.page_id))
        before = self._record()
        with self.assertRaisesRegex(ValueError, "stale"):
            discovery.import_batch(self.db_path, output)
        self.assertEqual(self._record(), before)
        with closing(sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows, _ = discovery.search_discoveries(db, {"query": "Recognized timber", "page_size": 10})
            self.assertFalse(rows)
            self.assertEqual(db.execute("SELECT count(*) FROM asserted_fact").fetchone()[0], 1)

    def test_source_ocr_status_keeps_failed_page_after_pending_page_completes(self):
        image, info, raw, model = self._rendered_fixture()
        output = self.root / "failed-page-batch"
        ocr.build_completion(output, db_path=self.db_path, discovery_id=self.page_id,
                             source_pdf=self.pdf, page_number=2, method="offline_ocr", language="en",
                             page_payload_sha256=info["sha256"], image_size=(info["width"], info["height"]),
                             image_path=image, raw_result=raw, model=model)
        failed_page = discovery._stable_id(self.source_id, self.edition_id, "PDF physical page 1")
        with closing(sqlite3.connect(self.db_path)) as db:
            with db:
                db.execute("UPDATE discovery_record SET text_status='ocr_failed',ocr_status='failed' "
                           "WHERE discovery_id=?", (failed_page,))
        result = discovery.import_batch(self.db_path, output)
        self.assertEqual(result["outcome"], "complete")
        with closing(sqlite3.connect(self.db_path)) as db:
            source_state = db.execute("SELECT ocr_status FROM discovery_source WHERE source_id=?",
                                      (self.source_id,)).fetchone()[0]
        self.assertEqual(source_state, "failed")


if __name__ == "__main__":
    import unittest
    unittest.main()
