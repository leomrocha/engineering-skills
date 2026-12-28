# Offline knowledge-base discovery index

[Engineering Skills](../README.md) › [Memory and knowledge](../DOCUMENTATION.md#memory-and-knowledge)

[Index code declarations and preserve evidence across independent PDF selections](knowledge-source-intake.md)

Observation date: 2026-12-17. Implementation model: `gpt-6-luna`.

`kb/discovery.py` prepares external source evidence and imports it into the same SQLite file as the canonical knowledge base. It creates `discovery_source`, `discovery_record` and in-file FTS5 tables. It does not create ontology facts. The catalog MCP and HTTP servers open that SQLite file read-only; only these explicit offline commands write discovery rows.

## Preparing a bounded source selection

For UTF-8 reStructuredText (`.rst`), preparation uses the existing heading reader. The locator includes the section ordinal, part number and heading path. The evidence gives the complete passage digest and the source digest. Directives remain source text. Preparation does not execute them. For an older metadata-only batch, prepare a fresh selection of the affected files and import it to add the missing passages. Resume skips previously prepared entries.

Prepare at most 100 sources from an existing source list by default. `--limit` accepts 1–1000, `--offset` skips eligible sources after filtering by kind (zero starts with the first match), and `--resume` continues an existing selection whose input rows have not changed. For image selection, start with `--source-kind image --offset 0`. The classifier uses the registered asset type, media type, recognized file format and filename suffix in that order. GIF and SVG count as images. For an extensionless image, declare the type or format. For a base64 inline image, register the HTML file in `path`, its digest in `file_sha256`, the exact embedded data URI in `download_url` and the decoded image digest in `sha256`. Preparation checks the parent, locates the URI and validates the decoded bytes. The batch records the parent digest and URI byte offset without indexing the encoded payload. Selection does not verify its pixels or perform OCR.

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

When HTML conversion fails, discovery reads the saved UTF-8 page with the local HTML parser. It retains the conversion failure, source digest, normalized text digest and per-part digest. The HTML language attribute is a candidate. The register supplies the declared language. Static body text excludes scripts, styles, templates and hidden elements. The result remains partial because the parser does not run scripts or render CSS. A missing body or invalid encoding requires review of the original file.

Image sources retain source metadata and an OCR-pending state; this command does not run OCR. Page inventory statuses describe extraction coverage and do not certify text fidelity. A prepared `native_text_verified` row requires explicit review evidence.

## Importing prepared records

Import one source batch:

```sh
uv run --offline --no-sync python -B kb/discovery.py import-batch \
  --db PATH_TO_CANONICAL_KB.sqlite3 --batch PATH_TO_PREPARED_BATCH
```

A text file that holds a data table gives no page: a file whose lines have the same count of tabs, `|` or `;`, or one fixed length. Its batch has the status `partial`, and the reason names the shape and `kb/table_import.py`. Load the rows of such a file as structured data. For a reading text with this shape, set the key `"data_table": false` in its line of the source list. A part of a reading text with more than 20,000 characters gives several pages, cut at the end of a line, with the locators `LOCATOR, part 1`, `LOCATOR, part 2`. No text is lost.

A knowledge base that already holds a page of such a table keeps it until `remove-source` removes the source.

Import a bounded group from the `prepare-many` selection:

```sh
uv run --offline --no-sync python -B kb/discovery.py import-many \
  --db PATH_TO_CANONICAL_KB.sqlite3 \
  --selection PATH_TO_PREPARATION_DIRECTORY/discovery-selection.json \
  --limit 100
```

`import-many` installs or validates the schema once per command, obtains the same `<database>.source-batch.lock` used by the source-batch writer, imports each source in its own transaction and records each outcome in the selection file. A later invocation resumes sources without an `imported` outcome. After import, repeat the search in the same session. The catalog checks the requested local database and its write-ahead log before reusing a reader. A change triggers a fresh capability check, so the first discovery import needs no manual `list_kbs` call.

Both import commands split JSON Lines records at LF and preserve Unicode separators such as U+2028 inside strings. Each batch must match its manifest record count, canonical JSONL SHA-256, source ID, edition ID and source digest. A failed batch does not prevent later selected batches from importing.

When the target database contains ontology views that call `as_of_date()`, place `checks.json` beside the database and set its `as_of` field to the KB date in ISO `YYYY-MM-DD` form, for example `{"as_of":"2026-12-23"}`. The import commands register that date on their SQLite connection before schema validation. If the file or date is missing or invalid, correct `checks.json` and rerun the same `import-batch` command or `import-many` selection; `import-many` resumes sources that do not have an `imported` outcome. A database without ontology views that call `as_of_date()` does not require `checks.json` for discovery imports.

## Read-only catalog retrieval

Catalog integration uses the already-open alias-owned SQLite connection:

```python
search_discoveries(db, args, deadline=None) -> (rows, state)
get_discovery(db, source_id, edition_id=None, page=None, limit=None, offset=0, record_id=None, text_offset=0,
              evidence_offset=None, evidence_limit=160_000, record_limit=1000) -> record
```

`get_discovery` gives 10,000 characters of a text when the request names a page or a record, and 1,000 characters of each text in a list. `limit`, `evidence_limit` and `record_limit` accept any count, and 0 means no limit. `content_length` counts the characters of the complete text, and `next_text_offset` leads to the rest.

`search_discoveries` accepts `query` or `term`, `page_size` or `limit`, `offset`, and source, edition, kind, language and status filters. `match_discoveries` returns every match in its order, and `search_discoveries` reads one page of it. No count limits the matches or the added forms. When more than nine pages hold every word of the query, the search does not add the pages that hold some of the words. `subject_words_omitted` then names the words; search one of them to reach those pages. The queries start from FTS5 matches, then join record rows by row ID before applying metadata filters. It also resolves an exact `disc:` plus 64-character lowercase hexadecimal discovery ID. It returns rows with stable discovery ID, source and edition identity, source digest, physical page or row locator, status provenance, score, match explanation and bounded excerpt. The state reports index status, count, `has_more`, offset and outcome. `get_discovery` requires an edition when a source ID has multiple editions and returns 1000 records in each reply. `record_limit` sets another value. `total` and `next_offset` lead to the other records, and `next_text_offset` leads to the rest of a text. A reply shortens a text of the evidence and metadata to `limit` characters (default 1000) and a list to 1000 entries. `evidence_truncated` or `metadata_truncated` marks the cut. A call with `evidence_offset` gives the stored JSON text in parts of `evidence_limit` characters, and `next_evidence_offset` or `next_metadata_offset` leads to the next part. Both helpers use the caller's connection and perform no writes.

The index stores extracted search text and acquisition metadata in the canonical SQLite database. Its importer does not write original source files or duplicate canonical facts. `kb/ocr.py` prepares one pending physical PDF page outside SQLite as a validated DoclingDocument and guarded completion payload; the explicit offline importer applies that payload to the existing discovery record. See [the OCR page workflow](kb-ocr.md).

## Preventing row-time schema changes

`discovery_source` and `discovery_record` keep the exact column lists in `kb/discovery.sql`. `row_write.time_tables()` still enumerates these ordinary tables for schema-copy and merge callers. `row_write.add_time_columns()` skips them because the catalog checks their exact layout with `resource_store.public_only()`. Other ordinary tables continue to receive `_created_at` and `_last_updated_at` during ontology upgrades.

## Guarded recovery for accidental row-time columns

The knowledge-base owner may recover the same incident only when inspection proves that the two discovery tables have exactly the expected `kb/discovery.sql` columns followed by `_created_at` and `_last_updated_at`, and every value in all four added columns is `NULL`. The recovery must preserve the canonical SQLite file in place; this procedure does not authorize or perform a live database change.

1. Stop other writers and acquire the existing exclusive `<database>.source-batch.lock`. Open the same canonical file in read/write mode and begin one `BEGIN IMMEDIATE` transaction. Record the expected discovery row IDs, all discovery row values and digests, the FTS shadow-table contents, curated row digests, and SQLite integrity results before changing the schema.
2. Fail closed unless `discovery_source` and `discovery_record` each match their exact expected columns plus precisely the two-column suffix `_created_at`, `_last_updated_at`. Check every cell in those four suffix columns and require `NULL`. Also require the expected discovery indexes, FTS definition, FTS shadow tables and synchronization triggers. Any extra, missing, reordered or non-NULL value ends the transaction with `ROLLBACK`; do not infer a repair from partial checks.
3. Read the bound KB's configured `as_of` date. Call `ontology.use_as_of(db, as_of)` on this same connection before schema DDL, so SQLite can validate views such as `current_meaning` while it updates the table schema. If the bound date is absent or invalid, stop and roll back.
4. Drop only the two confirmed suffix columns from each discovery table, in reverse column order. Keep the transaction and exclusive writer lock until all checks pass. Do not rebuild either table or edit FTS shadow tables when the guarded `ALTER TABLE ... DROP COLUMN` operation succeeds.
5. Before commit, verify the exact discovery column lists against `kb/discovery.sql` and `resource_store.public_only()`. Re-read every discovery row and compare IDs, source and edition IDs, source SHA-256 values, locators, evidence and all other stored values with the pre-change values. Verify FTS shadow contents and run the FTS integrity check, `PRAGMA integrity_check`, and `PRAGMA foreign_key_check`. Compare curated row digests and run same-connection search and exact-record retrieval probes. Commit only when every comparison passes; otherwise roll back.
6. After commit, release the writer lock and open a separate read-only catalog connection. Repeat same-alias search and exact-record retrieval probes there, then verify the exact schema and integrity checks again. Report any post-commit mismatch and stop further writes; do not make a second unreviewed schema change.

SQLite may validate ontology views such as `current_meaning` during `ALTER TABLE`. Registering the bound as-of date with `ontology.use_as_of()` lets the registered `as_of_date()` function resolve those views during schema validation. The generic writer fix prevents the four-column condition from recurring.

### Preview exact discovery edition removal

Use `remove-source --db DB --source-id SOURCE --edition-id EDITION` to preview one discovery edition. The preview lists the selected source and record counts, affected index, record kinds, passage identifiers and locators, written terms and their reviewed aliases, and counts of dependent rows declared by other tables. An unreadable alias record leaves its alias detail unavailable. A matching dependent row outside discovery blocks removal while independent editions remain readable. Pass `--confirm PREVIEW_SHA256` for the same database, source and edition to remove those records. The writer holds the source-batch lock and checks foreign keys and the full-text index before committing. A change to the selected source or its dependent records invalidates the preview. An exact repeated removal reports that the edition is already absent. Use the existing retained selection with `import-many --restore-missing` when an authorized recovery needs to restore that edition.
