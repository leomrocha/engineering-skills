# Preparing OCR or transcription for a discovery page

[Engineering Skills](../README.md) › [Memory and knowledge](../DOCUMENTATION.md#memory-and-knowledge)

`kb/ocr.py` prepares text for one physical PDF page whose `discovery_record` row has empty content and `ocr_status='pending'`. The helper reads the canonical SQLite file through a read-only connection and writes all rendered images, raw recognition output, DoclingDocument JSON and completion metadata to the selected output directory. It does not update SQLite.

## Offline OCR

The OCR command requires an existing Python interpreter with PaddleOCR, PaddlePaddle and pypdfium2, plus local detector and recognizer weights. It uses CPU inference with one thread and disables MKL-DNN. The default model directories are `~/.paddlex/official_models/PP-OCRv6_medium_det` and `~/.paddlex/official_models/PP-OCRv6_medium_rec`; `--detector-dir` and `--recognizer-dir` select other local directories. The command below uses the selected local interpreter without installing packages:

```sh
uv run --offline --no-sync --no-project --python /path/to/python-with-paddleocr python -B kb/ocr.py run \
  --db /path/to/engineering.sqlite3 \
  --discovery-id 'discovery-id' \
  --source /path/to/original.pdf \
  --page 33 --language fr \
  --output /path/to/ocr-completion
```

The command verifies the source PDF SHA-256 against the existing discovery row, renders the requested physical page, and records the image digest and local model weight digests. It maps each recognition box from image pixels into PDF points relative to the visible CropBox top-left. Each Docling text item records `pdf__method='offline_ocr'`, the physical page number, PaddleOCR output order, actual recognition confidence, candidate language, model identity, source digest, rendered-page digest, CropBox, MediaBox and page size. `--language` records a candidate language; it does not select the recognizer. The command assembles and validates `docling/<source-id>.json` through `kb/extract.py` and records its SHA-256 in `ocr-completion.json`.

## Reviewer transcription

The reviewer may provide UTF-8 page text without importing or invoking OCR libraries. The shared project interpreter can run this route:

```sh
uv run --offline --no-sync python -B kb/ocr.py transcribe \
  --db /path/to/engineering.sqlite3 \
  --discovery-id 'discovery-id' \
  --source /path/to/original.pdf \
  --page 33 --language fr \
  --text-file /path/to/reviewed-page.txt \
  --output /path/to/transcription-completion
```

The transcription route records `pdf__method='agent_transcription'`, the UTF-8 payload digest and source/page provenance. It does not report an OCR model or recognition score. Both routes use `ocr_candidate`; candidate language does not replace a declared or reviewed language.

## Guarded offline import

After reviewing the DoclingDocument and completion evidence, run the existing explicit importer:

```sh
uv run --offline --no-sync python -B kb/discovery.py import-batch \
  --db /path/to/engineering.sqlite3 \
  --batch /path/to/ocr-completion
```

The importer validates completion, source, page, image/raw payload and DoclingDocument digests before taking the existing source-batch writer lock. Inside one write transaction it compares the pending row snapshot, preserves its stable discovery ID and declared/reviewed language, updates the page text and FTS index, and records method provenance. A stale completion fails without changing the page or FTS. An identical candidate retry succeeds without duplicating records. An empty result leaves the page pending. The importer never creates facts from OCR text.

The candidate status records extracted OCR or reviewer text; it does not certify transcription accuracy. Reviewers retain the raw OCR output or transcription file and decide whether to promote page text to a reviewed status through the existing curation workflow.
