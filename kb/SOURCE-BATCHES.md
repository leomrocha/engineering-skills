# Preparing and importing one-source batches

`kb/build.py` supports a staged source workflow. Each worker uses a separate batch directory. A batch copies the original source register unchanged, writes a one-entry `source.jsonl` with a relative source path, and records the source ID, edition, source SHA-256, and coordinator-supplied KB revision identifier in `batch.json`. The SHA-256 identifies source bytes. The `kb_revision` value records the external revision identifier supplied by the coordinator; the workflow does not derive a KB revision from a database file.

## Worker commands

1. Prepare one source:

   ```sh
   uv run --offline --no-sync python kb/build.py prepare-batch \
     --source-list path/to/sources.jsonl --source-id SOURCE_ID \
     --out path/to/batches/SOURCE_ID --kb-revision COORDINATOR_REVISION
   ```

   Preparation extracts only the selected source into `out/`. For a PDF, it also runs the normal page plan and cuts the initial page windows under that batch's `out/pdf/SOURCE_ID/windows/`. It returns each window's input path, output path, page range, and existing PDF agent prompt. The source PDF stays at its registered path. The code creates only the temporary page-window PDFs needed by the existing extraction workflow.

   Preparation creates `records.json`, `media.jsonl`, and `review.json` without replacing existing curation files when an exact batch resumes. `records.json` accepts the record object documented by `ontology.load`. `media.jsonl` accepts one JSON media-reference object per line. `review.json` accepts `language_tags`, `evidence_gaps`, and `conflicts`; unresolved evidence remains recorded for review.

2. **Complete PDF windows.** Give each returned `pdf_windows` item to the existing agent at the path in `prompt`. The agent reads `window_file` and writes the checked JSON output to `output`. Then run:

   ```sh
   uv run --offline --no-sync python kb/build.py advance-batch-pdf --batch path/to/batches/SOURCE_ID
   ```

   The command applies the existing output checks, retries a failed window, advances each sequence, creates the next temporary windows, runs stitch and recovery, assembles the DoclingDocument, and writes passage spans. Repeat the handoff for returned `pdf_windows` or `pdf_recovery` until the batch reports `status: prepared` and `phase: prepared`. Output files and progress remain inside the worker batch directory, so workers use separate window, recovery, and extraction paths. Re-running `advance-batch-pdf` resumes from recorded PDF progress. The command writes no database.

3. Inspect a batch without writing to it or opening a database:

   ```sh
   uv run --offline --no-sync python kb/build.py inspect-batch --batch path/to/batches/SOURCE_ID
   ```

4. After a reviewer has read the source evidence, extraction manifest, span index, records, media references, language tags, evidence gaps, and conflicts, mark that batch ready:

   ```sh
   uv run --offline --no-sync python kb/build.py mark-batch-ready --batch path/to/batches/SOURCE_ID
   ```

   The command validates batch identity and artifact shape. A PDF batch must contain an assembled DoclingDocument and at least one source passage span. A batch with no PDF content or an empty span map remains resumable and cannot become ready. PDF recovery gaps are copied into `review.json` for coordinator review.

## Coordinator import

The coordinator imports one ready batch at a time into an existing knowledge base:

```sh
uv run --offline --no-sync python kb/build.py import-batch \
  --batch path/to/batches/SOURCE_ID --db path/to/kb.sqlite3 \
  --kb-revision COORDINATOR_REVISION
```

The coordinator may add `--media-root DIR` when a media reference uses a local relative path. The importer takes an exclusive `<database>.source-batch.lock` lock, checks source and stable-record identity, and commits the source rows, ontology records, and media references in resumable phases. A retry skips exact existing source rows, preserves the existing source edition and passage locators, and rejects a conflicting stable ID. A crash after a database phase but before the manifest update can resume because each phase accepts its exact prior rows. The importer compares the supplied revision identifier with the batch manifest; it does not inspect or hash the KB database to establish a revision.

The coordinator should run `inspect-batch` for every worker directory before import, record unresolved evidence and conflicting claims in the batch review, and call `import-batch` serially. Facts and occurrences must cite a passage owned by the selected source. Media references may cite a stored passage or source statement through the existing media-reference writer. The importer never downloads or copies media bytes.
