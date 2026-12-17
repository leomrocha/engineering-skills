# Offline knowledge-base discovery index

Observation date: 2026-12-17. Implementation model: `gpt-6-luna`.

`kb/discovery.py` prepares external source evidence and imports it into the same SQLite file as the canonical knowledge base. It creates `discovery_source`, `discovery_record` and in-file FTS5 tables. It does not create ontology facts. The catalog MCP and HTTP servers open that SQLite file read-only; only these explicit offline commands write discovery rows.

## Preparing a bounded source selection

Prepare at most 100 sources from an existing source list by default. `--limit` accepts 1–1000, `--offset` selects the starting row, and `--resume` continues an existing selection whose input rows have not changed.

```sh
uv run --offline --no-sync python -B kb/discovery.py prepare-many \
  --source-list PATH_TO_SOURCE_LIST.jsonl \
  --out PATH_TO_PREPARATION_DIRECTORY \
  --limit 100 --offset 0
```

PDF extraction requires an explicit physical-page range, capped at 100 pages per selected source. Existing native page payloads can supply the text. Supply the matching page-state inventory and the payload receipt JSONL to validate the payload's whole-file SHA-256. A payload row with empty content and a different raw extraction digest remains unindexed only when the receipt matches and the per-page state agrees with `short_text_review`, `no_native_text` or `decode_review`. The output retains the original `native_extraction_sha256`, the empty UTF-8 content digest, and `payload_content_omitted=true`. A missing row triggers range extraction; a changed payload or digest mismatch fails the source preparation.

```sh
uv run --offline --no-sync python -B kb/discovery.py prepare-many \
  --source-list PATH_TO_SOURCE_LIST.jsonl \
  --out PATH_TO_PREPARATION_DIRECTORY \
  --source-kind pdf --pdf-pages 1-20 \
  --page-statuses PATH_TO_PAGE_STATES.jsonl \
  --native-page-payloads PATH_TO_PER_SOURCE_PAYLOADS \
  --native-page-receipts PATH_TO_PAYLOAD_RECEIPTS.jsonl \
  --language-overrides PATH_TO_REVIEWED_LANGUAGE_OVERRIDES.jsonl
```

The producer's page `language` remains `language_candidate`. The source-list `language` remains `language_declared`. Only a review row matching the source ID, source digest, physical page and raw extraction digest sets `language_reviewed` and the filterable `language`. A reviewed `mul` page can therefore retain its original `fr` heuristic candidate.

Image sources retain source metadata and an OCR-pending state; this command does not run OCR. Page inventory statuses describe extraction coverage and do not certify text fidelity. A prepared `native_text_verified` row requires explicit review evidence.

## Importing prepared records

Import one source batch:

```sh
uv run --offline --no-sync python -B kb/discovery.py import-batch \
  --db PATH_TO_CANONICAL_KB.sqlite3 --batch PATH_TO_PREPARED_BATCH
```

Import a bounded group from the `prepare-many` selection:

```sh
uv run --offline --no-sync python -B kb/discovery.py import-many \
  --db PATH_TO_CANONICAL_KB.sqlite3 \
  --selection PATH_TO_PREPARATION_DIRECTORY/discovery-selection.json \
  --limit 100
```

`import-many` installs or validates the schema once per command, obtains the same `<database>.source-batch.lock` used by the source-batch writer, imports each source in its own transaction and records each outcome in the selection file. A later invocation resumes sources without an `imported` outcome. Each batch must match its manifest record count, canonical JSONL SHA-256, source ID, edition ID and source digest. A failed batch does not prevent later selected batches from importing.

## Read-only catalog retrieval

Catalog integration uses the already-open alias-owned SQLite connection:

```python
search_discoveries(db, args, deadline=None) -> (rows, state)
get_discovery(db, source_id, edition_id=None, page=None, limit=100) -> record
```

`search_discoveries` accepts `query` or `term`, `page_size` or `limit`, `offset`, and source, edition, kind, language and status filters. It returns bounded rows with stable discovery ID, source and edition identity, source digest, physical page or row locator, status provenance, score, match explanation and bounded excerpt. The state reports index status, count, `has_more`, offset and outcome. `get_discovery` requires an edition when a source ID has multiple editions and returns bounded JSON-safe evidence. Both helpers use the caller's connection and perform no writes.

The index stores extracted search text and acquisition metadata in the canonical SQLite database. It never writes the original source files, duplicates canonical facts or runs OCR. Operators refresh it only through the explicit offline import command.
