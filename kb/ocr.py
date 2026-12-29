"""Prepare offline OCR or reviewer transcription as validated DoclingDocument JSON.

This command renders one physical PDF page, optionally runs a locally installed
PaddleOCR model, and sends the resulting worker JSON through kb.extract.assemble.
It also writes a guarded discovery completion payload for the explicit offline
discovery importer. The command never writes to the discovery database.
"""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from checks import record_stop  # noqa: E402
from collection_store import lock_wait, name_unread  # noqa: E402
import discovery  # noqa: E402
import extract  # noqa: E402

SCHEMA = "engineering-skills-discovery-ocr-completion/1"
METHODS = {"offline_ocr", "agent_transcription"}
LANGUAGES = {"ja", "fr", "en"}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _row_snapshot(row):
    fields = ("discovery_id", "source_id", "edition_id", "source_sha256", "locator", "page_number",
              "content", "text_status", "ocr_status", "evidence_json", "language", "language_candidate",
              "language_reviewed", "language_declared", "language_status")
    return {field: row[field] for field in fields}


def _pending_row(db_path, discovery_id):
    path = Path(db_path).resolve(strict=True)
    uri = path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=lock_wait())) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        row = db.execute("SELECT * FROM discovery_record WHERE discovery_id=?", (discovery_id,)).fetchone()
        if row is None:
            raise ValueError("discovery page does not exist")
        if row["page_number"] is None or row["source_kind"] != "pdf":
            raise ValueError("OCR completion requires one physical PDF page record")
        if row["ocr_status"] != "pending" or row["content"].strip():
            raise ValueError("discovery page is not empty and OCR-pending")
        return dict(row)


def _page_dimensions(pdf_path, page_number):
    record = extract.pdf_record(pdf_path)
    if type(page_number) is not int or not 1 <= page_number <= record["pages"]:
        raise ValueError("physical page number lies outside the source PDF")
    return record, record["page_sizes"][page_number - 1], record["page_boxes"][page_number - 1]


def render_page(pdf_path, page_number, image_path, *, scale=2.5):
    """Render one physical PDF page into a temporary PNG and return pixel size and digest."""
    if not isinstance(scale, (int, float)) or not math.isfinite(scale) or not 0.5 <= scale <= 6:
        raise ValueError("render scale must be from 0.5 to 6 pixels per point")
    import pypdfium2
    pdf = pypdfium2.PdfDocument(str(Path(pdf_path).resolve(strict=True)))
    try:
        if type(page_number) is not int or not 1 <= page_number <= len(pdf):
            raise ValueError("physical page number lies outside the source PDF")
        page = pdf.get_page(page_number - 1)
        try:
            bitmap = page.render(scale=float(scale))
            image = bitmap.to_pil()
            image_path = Path(image_path)
            image_path.parent.mkdir(parents=True, exist_ok=True)
            image.save(image_path, format="PNG")
            return {"width": image.width, "height": image.height, "sha256": _sha256_file(image_path)}
        finally:
            page.close()
    finally:
        pdf.close()


def _model_info(detector_dir, recognizer_dir):
    directories = {"detector": Path(detector_dir).resolve(strict=True),
                   "recognizer": Path(recognizer_dir).resolve(strict=True)}
    result = {"id": "PP-OCRv6_medium"}
    for role, directory in directories.items():
        weights = directory / "inference.pdiparams"
        if not weights.is_file():
            raise ValueError(f"{role} model has no inference.pdiparams file")
        result[f"{role}_id"] = directory.name
        result[f"{role}_sha256"] = _sha256_file(weights)
    return result


def _parse_ocr_json(raw_path):
    try:
        result = json.loads(Path(raw_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"PaddleOCR output is not valid JSON: {error}") from error
    texts = result.get("rec_texts")
    boxes = result.get("rec_boxes")
    scores = result.get("rec_scores")
    if not isinstance(texts, list) or not isinstance(boxes, list) or not isinstance(scores, list):
        raise ValueError("PaddleOCR output needs rec_texts, rec_boxes, and rec_scores lists")
    if len(texts) != len(boxes) or len(texts) != len(scores):
        raise ValueError("PaddleOCR text, box, and score counts differ")
    regions = []
    for index, (text, box, score) in enumerate(zip(texts, boxes, scores)):
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"PaddleOCR region {index} has no text")
        if (not isinstance(box, list) or len(box) != 4 or
                any(type(value) not in (int, float) or not math.isfinite(value) for value in box)):
            raise ValueError(f"PaddleOCR region {index} has an invalid box")
        if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError(f"PaddleOCR region {index} has an invalid confidence score")
        regions.append({"text": text, "box": [float(value) for value in box], "confidence": float(score),
                        "reading_order": index})
    return regions


def _region_items(regions, image_size, page_size, provenance):
    sx, sy = page_size[0] / image_size[0], page_size[1] / image_size[1]
    width, height = image_size
    items = []
    for region in regions:
        x0, y0, x1, y1 = region["box"]
        x0, x1 = max(0.0, min(width, x0)), max(0.0, min(width, x1))
        y0, y1 = max(0.0, min(height, y0)), max(0.0, min(height, y1))
        if x1 <= x0 or y1 <= y0:
            raise ValueError("OCR region box has no visible area")
        text = region["text"].strip()
        meta = {**provenance, "pdf__reading_order": region["reading_order"],
                "pdf__confidence": region["confidence"]}
        items.append({"label": "text", "text": text, "orig": text,
                      "prov": [{"page_no": 1,
                                "bbox": {"l": round(x0 * sx, 3), "t": round(y0 * sy, 3),
                                         "r": round(x1 * sx, 3), "b": round(y1 * sy, 3),
                                         "coord_origin": "TOPLEFT"},
                                "charspan": [0, len(text)]}],
                      "meta": meta})
    return items


def _transcription_items(text, page_size, provenance):
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not normalized:
        return []
    width, height = page_size
    return [{"label": "text", "text": normalized, "orig": normalized,
             "prov": [{"page_no": 1,
                       "bbox": {"l": 0.0, "t": 0.0, "r": width, "b": height,
                                "coord_origin": "TOPLEFT"},
                       "charspan": [0, len(normalized)]}],
             "meta": {**provenance, "pdf__reading_order": 0}}]


def _write_docling_output(output_dir, *, source_pdf, source_record, page_number, items, producer):
    import extract as extraction
    output_dir = Path(output_dir).resolve()
    if output_dir.exists() and any((output_dir / name).exists() for name in ("manifest.json", "pdf", "docling")):
        raise ValueError("OCR output directory already contains extraction state")
    output_dir.mkdir(parents=True, exist_ok=True)
    source_id = source_record["source_id"]
    window_dir = output_dir / "pdf" / source_id / "windows"
    window_dir.mkdir(parents=True, exist_ok=True)
    window_output = window_dir / f"page-{page_number:06d}.json"
    texts = [item["text"] for item in items]
    window = {"producer": producer, "source_id": source_id, "sequence": 1,
              "start_page": page_number, "end_page": page_number, "start": None,
              "end": {"page": 1, "text": texts[-1]} if texts else None,
              "sequence_end": True, "texts": items, "tables": [], "pictures": [],
              "empty_pages": [] if texts else [1], "not_found": []}
    defects = extraction.check_items(window)
    if defects:
        raise ValueError("Docling text item validation failed: " + "; ".join(defects))
    extraction.write_json(window_output, window, 2)
    extraction.write_json(output_dir / "manifest.json", {
        "run_date": datetime.now(timezone.utc).date().isoformat(),
        "files": [{"id": source_id, "file": Path(source_pdf).name, "class": "docling",
                   "source_sha256": source_record["source_sha256"], "metadata": {}, "docling": None,
                   "pdf": extract.pdf_record(source_pdf)}]}, 2)
    extraction.plan(output_dir)
    extraction.write_json(output_dir / "pdf" / source_id / "stitch.json", {
        "outputs": [{"output": str(window_output), "sequence": 1, "start_page": page_number,
                     "end_page": page_number}],
        "dropped": {}, "overlaps": [], "failed_pages": []}, 2)
    gaps = extraction.assemble(output_dir, source_id)
    if gaps["failed_pages"] or gaps["not_found"] or gaps["unresolved_overlaps"]:
        raise ValueError("single-page Docling assembly reported a page gap")
    target = output_dir / "docling" / f"{source_id}.json"
    from docling_core.types.doc import DoclingDocument
    document = DoclingDocument.model_validate_json(target.read_text(encoding="utf-8"))
    if document.name != source_id or len(document.texts) != len(items):
        raise ValueError("assembled DoclingDocument identity or text count differs")
    if any(item.prov[0].page_no != page_number for item in document.texts):
        raise ValueError("assembled DoclingDocument page number differs from physical source page")
    return target, document


def _completion_payload(*, source_record, page_number, method, language, content, status,
                        page_payload_sha256, image_sha256, image_file, model, docling_relative, docling_sha256):
    prior = source_record["snapshot"]
    payload = {"schema": SCHEMA, "status": status,
               "source_id": prior["source_id"], "edition_id": prior["edition_id"],
               "source_sha256": prior["source_sha256"], "discovery_id": prior["discovery_id"],
               "locator": prior["locator"], "page_number": page_number,
               "expected_record_sha256": source_record["snapshot_sha256"],
               "method": method, "language_candidate": language or "",
               "text_status": "ocr_candidate" if status == "candidate" else prior["text_status"],
               "ocr_status": "complete" if status == "candidate" else "pending",
               "content": content, "content_sha256": _sha256_bytes(content.encode("utf-8")),
               "page_payload_sha256": page_payload_sha256,
               "image_sha256": image_sha256, "image_file": image_file, "model": model,
               "docling_file": docling_relative, "docling_sha256": docling_sha256}
    payload["completion_payload_sha256"] = _sha256_bytes(_json(payload).encode("utf-8"))
    return payload


def _load_pending(db_path, discovery_id, source_pdf, *, source_id=None, edition_id=None, page_number=None):
    row = _pending_row(db_path, discovery_id)
    if source_id is not None and row["source_id"] != source_id:
        raise ValueError("discovery page source ID differs from requested source")
    if edition_id is not None and row["edition_id"] != edition_id:
        raise ValueError("discovery page edition ID differs from requested edition")
    if page_number is not None and row["page_number"] != page_number:
        raise ValueError("discovery page locator differs from requested physical page")
    actual = _sha256_file(source_pdf)
    if row["source_sha256"] != actual:
        raise ValueError("source PDF SHA-256 differs from the pending discovery record")
    locator = f"PDF physical page {row['page_number']}"
    if row["locator"] != locator:
        raise ValueError("discovery page locator is not a physical PDF page locator")
    snapshot = _row_snapshot(row)
    return {"source_id": row["source_id"], "edition_id": row["edition_id"],
            "source_sha256": row["source_sha256"], "discovery_id": row["discovery_id"],
            "locator": row["locator"], "snapshot": snapshot,
            "snapshot_sha256": _sha256_bytes(_json(snapshot).encode("utf-8"))}


def prepare_docling_page(output_dir, *, source_pdf, source_id, source_sha256, page_number,
                         method, language, page_payload_sha256, image_size=None, image_path=None,
                         raw_result=None, transcription=None, model=None):
    """Assemble one OCR or transcribed page through the existing Docling extraction path."""
    if method not in METHODS:
        raise ValueError("method must be offline_ocr or agent_transcription")
    if language not in LANGUAGES:
        raise ValueError("language must be ja, fr, or en")
    source_pdf = Path(source_pdf).resolve(strict=True)
    if _sha256_file(source_pdf) != source_sha256:
        raise ValueError("source PDF SHA-256 differs from requested source")
    output_dir = Path(output_dir).resolve()
    if not isinstance(source_id, str) or not source_id or Path(source_id).name != source_id:
        raise ValueError("source ID must be a nonempty filename-safe value")
    source_record = {"source_id": source_id, "source_sha256": source_sha256}
    raw_dir = output_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    pdf_record, page_size, page_box = _page_dimensions(source_pdf, page_number)
    if method == "offline_ocr":
        if raw_result is None or image_size is None or not model:
            raise ValueError("offline OCR needs raw model output, image dimensions, and model identity")
        regions = _parse_ocr_json(raw_result)
        raw_result = Path(raw_result).resolve(strict=True)
        raw_copy = raw_dir / "paddleocr-result.json"
        if raw_result != raw_copy:
            shutil.copyfile(raw_result, raw_copy)
        raw_result_sha256 = _sha256_file(raw_copy)
        if image_path is None:
            raise ValueError("offline OCR needs the rendered page image file")
        image_path = Path(image_path).resolve(strict=True)
        image_copy = raw_dir / "page-image.png"
        if image_path != image_copy:
            shutil.copyfile(image_path, image_copy)
        if _sha256_file(image_copy) != page_payload_sha256:
            raise ValueError("rendered page image digest differs from its payload SHA-256")
        if not regions:
            items = []
            status = "pending"
            text = ""
        else:
            provenance = {"pdf__method": method, "pdf__language_candidate": language,
                          "pdf__source_id": source_id, "pdf__source_sha256": source_sha256,
                          "pdf__page_locator": f"PDF physical page {page_number}",
                          "pdf__payload_sha256": page_payload_sha256,
                          "pdf__crop_box": page_box["crop_box"], "pdf__media_box": page_box["media_box"],
                          "pdf__page_size_points": list(page_size), "pdf__model_id": model["id"],
                          "pdf__detector_sha256": model["detector_sha256"],
                          "pdf__recognizer_sha256": model["recognizer_sha256"]}
            items = _region_items(regions, image_size, page_size, provenance)
            text = "\n".join(item["text"] for item in items)
            status = "candidate" if text.strip() else "pending"
    else:
        if transcription is None or not isinstance(transcription, str):
            raise ValueError("agent transcription needs UTF-8 text")
        status = "candidate" if transcription.strip() else "pending"
        text = "\n".join(line.strip() for line in transcription.splitlines() if line.strip())
        raw_copy = raw_dir / "agent-transcription.txt"
        if not raw_copy.is_file():
            raw_copy.write_text(transcription, encoding="utf-8")
        raw_result_sha256 = _sha256_file(raw_copy)
        if raw_result_sha256 != page_payload_sha256:
            raise ValueError("agent transcription payload digest differs from its UTF-8 bytes")
        image_copy = None
        provenance = {"pdf__method": method, "pdf__language_candidate": language,
                      "pdf__source_id": source_id, "pdf__source_sha256": source_sha256,
                      "pdf__page_locator": f"PDF physical page {page_number}",
                      "pdf__payload_sha256": page_payload_sha256,
                      "pdf__crop_box": page_box["crop_box"], "pdf__media_box": page_box["media_box"],
                      "pdf__page_size_points": list(page_size)}
        items = _transcription_items(text, page_size, provenance)
    producer = (f"offline OCR {model['id']}" if method == "offline_ocr" else "agent transcription")
    target, document = _write_docling_output(output_dir, source_pdf=source_pdf, source_record=source_record,
                                      page_number=page_number, items=items, producer=producer)
    docling_relative = str(target.relative_to(output_dir))
    result = {"outcome": "candidate" if status == "candidate" else "pending",
              "source_id": source_id, "source_sha256": source_sha256, "page_number": page_number,
              "locator": f"PDF physical page {page_number}", "method": method,
              "language_candidate": language, "content": text, "docling_file": docling_relative,
              "docling_sha256": _sha256_file(target), "raw_file": str(raw_copy.relative_to(output_dir)),
              "raw_sha256": raw_result_sha256, "image_file": str(image_copy.relative_to(output_dir))
              if image_copy else None, "image_sha256": page_payload_sha256 if image_copy else None,
              "page_payload_sha256": page_payload_sha256, "model": model or {},
              "text_items": len(document.texts)}
    extract.write_json(output_dir / "ocr-state.json", result, 2)
    return result


def build_completion(output_dir, *, db_path, discovery_id, source_pdf, page_number,
                     method, language, page_payload_sha256, image_size=None, image_path=None, raw_result=None,
                     transcription=None, model=None):
    """Build DoclingDocument output and a guarded completion batch for an existing pending page."""
    source_pdf = Path(source_pdf).resolve(strict=True)
    row = _load_pending(db_path, discovery_id, source_pdf, page_number=page_number)
    result = prepare_docling_page(
        output_dir, source_pdf=source_pdf, source_id=row["source_id"], source_sha256=row["source_sha256"],
        page_number=page_number, method=method, language=language,
        page_payload_sha256=page_payload_sha256, image_size=image_size, image_path=image_path,
        raw_result=raw_result, transcription=transcription, model=model)
    output_dir = Path(output_dir).resolve()
    target = output_dir / result["docling_file"]
    completion = _completion_payload(
        source_record=row, page_number=page_number, method=method, language=language,
        content=result["content"], status=result["outcome"], page_payload_sha256=page_payload_sha256,
        image_sha256=result["image_sha256"], image_file=result["image_file"],
        model=model or {}, docling_relative=result["docling_file"],
        docling_sha256=result["docling_sha256"])
    completion["raw_file"] = result["raw_file"]
    completion["raw_sha256"] = result["raw_sha256"]
    completion["completion_payload_sha256"] = _sha256_bytes(
        _json({key: value for key, value in completion.items() if key != "completion_payload_sha256"})
        .encode("utf-8"))
    extract.write_json(output_dir / "ocr-completion.json", completion, 2)
    extract.write_json(output_dir / "ocr-state.json", {
        "outcome": result["outcome"],
        "source_id": row["source_id"], "edition_id": row["edition_id"],
        "discovery_id": discovery_id, "locator": row["locator"],
        "method": method, "docling_file": result["docling_file"],
        "docling_sha256": completion["docling_sha256"]}, 2)
    return completion


def run_ocr(*, db_path, discovery_id, source_pdf, output_dir, language,
            detector_dir=None, recognizer_dir=None, page_number=None, scale=2.5):
    """Render and run locally installed PP-OCRv6 using one CPU thread and local weights."""
    source_pdf = Path(source_pdf).resolve(strict=True)
    row = _pending_row(db_path, discovery_id)
    page_number = row["page_number"] if page_number is None else page_number
    row = _load_pending(db_path, discovery_id, source_pdf, page_number=page_number)
    model_root = Path.home() / ".paddlex" / "official_models"
    detector_dir = Path(detector_dir or model_root / "PP-OCRv6_medium_det").resolve(strict=True)
    recognizer_dir = Path(recognizer_dir or model_root / "PP-OCRv6_medium_rec").resolve(strict=True)
    model = _model_info(detector_dir, recognizer_dir)
    output_dir = Path(output_dir).resolve()
    raw_dir = output_dir / "raw"
    image_path = raw_dir / f"page-{page_number:06d}.png"
    image_info = render_page(source_pdf, page_number, image_path, scale=scale)
    raw_out = raw_dir / "paddleocr"
    raw_out.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "paddleocr", "ocr", "--input", str(image_path),
               "--save_path", str(raw_out), "--text_detection_model_dir", str(detector_dir),
               "--text_recognition_model_dir", str(recognizer_dir), "--use_doc_orientation_classify", "False",
               "--use_doc_unwarping", "False", "--use_textline_orientation", "False", "--device", "cpu",
               "--cpu_threads", "1", "--enable_mkldnn", "False"]
    run = subprocess.run(command, capture_output=True, text=True, check=False)
    (raw_dir / "paddleocr.stdout.txt").write_text(run.stdout, encoding="utf-8")
    (raw_dir / "paddleocr.stderr.txt").write_text(run.stderr, encoding="utf-8")
    if run.returncode != 0:
        raise RuntimeError(f"local PaddleOCR failed with exit code {run.returncode}: {run.stderr[-2000:]}")
    results = sorted(raw_out.glob("*_res.json"))
    if len(results) != 1:
        raise ValueError("PaddleOCR must emit exactly one result JSON file")
    return build_completion(output_dir, db_path=db_path, discovery_id=discovery_id,
                            source_pdf=source_pdf, page_number=page_number,
                            method="offline_ocr", language=language,
                            page_payload_sha256=image_info["sha256"], image_size=(image_info["width"],
                            image_info["height"]), image_path=image_path, raw_result=results[0], model=model)


def run_transcription(*, db_path, discovery_id, source_pdf, transcription_file, output_dir,
                      language, page_number=None):
    """Prepare reviewer transcription without importing or invoking OCR libraries."""
    source_pdf = Path(source_pdf).resolve(strict=True)
    row = _pending_row(db_path, discovery_id)
    page_number = row["page_number"] if page_number is None else page_number
    raw = Path(transcription_file).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("agent transcription file must be UTF-8") from error
    if not text.strip():
        raise ValueError("agent transcription file has no text")
    output_dir = Path(output_dir).resolve()
    raw_dir = output_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    payload_copy = raw_dir / "agent-transcription.txt"
    payload_copy.write_bytes(raw)
    return build_completion(output_dir, db_path=db_path, discovery_id=discovery_id,
                            source_pdf=source_pdf, page_number=page_number,
                            method="agent_transcription", language=language,
                            page_payload_sha256=_sha256_bytes(raw), transcription=text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    ocr = commands.add_parser("run", help="render a pending PDF page and run local CPU PP-OCRv6")
    ocr.add_argument("--db", required=True)
    ocr.add_argument("--discovery-id", required=True)
    ocr.add_argument("--source", required=True)
    ocr.add_argument("--page", type=int)
    ocr.add_argument("--language", choices=sorted(LANGUAGES), required=True)
    ocr.add_argument("--output", required=True)
    ocr.add_argument("--detector-dir")
    ocr.add_argument("--recognizer-dir")
    ocr.add_argument("--scale", type=float, default=2.5)
    transcription = commands.add_parser("transcribe", help="prepare reviewer-supplied page text without OCR")
    transcription.add_argument("--db", required=True)
    transcription.add_argument("--discovery-id", required=True)
    transcription.add_argument("--source", required=True)
    transcription.add_argument("--page", type=int)
    transcription.add_argument("--language", choices=sorted(LANGUAGES), required=True)
    transcription.add_argument("--text-file", required=True)
    transcription.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    name_unread(args.db)
    try:
        if args.command == "run":
            result = run_ocr(db_path=args.db, discovery_id=args.discovery_id, source_pdf=args.source,
                             output_dir=args.output, language=args.language, detector_dir=args.detector_dir,
                             recognizer_dir=args.recognizer_dir, page_number=args.page, scale=args.scale)
        else:
            result = run_transcription(db_path=args.db, discovery_id=args.discovery_id,
                                       source_pdf=args.source, transcription_file=args.text_file,
                                       output_dir=args.output, language=args.language,
                                       page_number=args.page)
        print(_json(result))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        record_stop(error)
        parser.exit(2, f"ocr: {error}\n")


if __name__ == "__main__":
    main()
