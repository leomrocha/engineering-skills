# Preparing and importing one-source batches

`kb/build.py` supports a staged source workflow. Each worker uses a separate batch directory. A batch copies the original source register unchanged, writes a one-entry `source.jsonl` with a relative source path, and records the source ID, edition, source SHA-256, and coordinator-supplied KB revision identifier in `batch.json`. The SHA-256 identifies source bytes. The `kb_revision` value records the external revision identifier supplied by the coordinator; the workflow does not derive a KB revision from a database file.

## Worker commands

1. Prepare one source:

   ```sh
   uv run --offline --no-sync python kb/build.py prepare-batch \
     --source-list path/to/sources.jsonl --source-id SOURCE_ID \
     --out path/to/batches/SOURCE_ID --kb-revision COORDINATOR_REVISION
   ```

   For a large PDF, add `--pdf-pages 94-96` to select an inclusive range of physical PDF pages. The plan cuts only the selected pages, retains original physical page numbers in passage citations, and reports `selected`, `inspected`, `unreadable`, `deferred`, and `pending` page ranges. Selected-range PDFs use page-scoped passage IDs and `PDF physical page N` locators, so widening the range keeps prior page passages stable. A selection starting at physical page 1 keeps the established IDs for page-less spans. A later selection uses `pdf-selection-FIRST-LAST` in each page-less passage ID and an ordinal in a separate SQLite integer namespace scoped to the first selected page. A separate disjoint selection therefore keeps its own IDs and section ordinals while an exact retry reproduces the same values. Pages outside the selected range remain `deferred`.

   Preparation extracts only the selected source into `out/`. For a whole PDF, `kb/docling_convert.py` reads every page with the local models. The batch then has the status `prepared`, its passage spans and no window. `review.json` holds `pdf_coverage` and the `pdf_gaps`, with `page_review` for the pages that need a check against the PDF. When the conversion gives no text, the result has `extraction_status: unavailable` and the cause in `extraction_errors`; prepare another batch with `--pdf-pages 1-N` for an agent reading of the page images.

   A PDF goes to the page windows in three cases: `--pdf-pages` selects a range, the conversion is partial or failed, or `ENG_SK_PDF_ROUTE=windows` is set. Preparation then runs the page plan and cuts the initial page windows under that batch's `out/pdf/SOURCE_ID/windows/`. It returns each window's input path, output path, page range, and existing PDF agent prompt. The source PDF stays at its registered path. The code creates only the temporary page-window PDFs needed by the existing extraction workflow.

   Preparation creates `records.json`, `media.jsonl`, and `review.json` without replacing existing curation files when an exact batch resumes. `records.json` accepts the record object documented by `ontology.load`. A structured JSON source may also use `records.source_projection` for reviewed nested values. Set `source_sha256` to the batch's original source digest, and set `rows` to an ordered array of exact `{"pointer": "/...", "value": ...}` objects using RFC 6901 JSON Pointers. Encode `/` as `~1` and `~` as `~0` inside a path token. Set `projection_sha256` to the SHA-256 of UTF-8 bytes from compact JSON for `rows`, with Unicode preserved, object keys sorted, and array order preserved. The importer resolves every pointer against the original JSON bytes, checks both digests, rejects duplicate or missing pointers and mismatched values, and derives one stable source passage for each pointer. Equal values at different pointers receive different passage IDs and locators. Facts may cite those generated passage IDs. The source projection and generated passages remain in `records.json`; the ontology loader receives the ordinary record fields only. `media.jsonl` accepts one JSON media-reference object per line. `review.json` accepts `language_tags`, `evidence_gaps`, and `conflicts`; unresolved evidence remains recorded for review.

2. **Complete PDF windows.** Do this step only when the result has the status `awaiting-pdf`. Give each returned `pdf_windows` item to the existing agent at the path in `prompt`. The agent reads `window_file` and writes the checked JSON output to `output`. Then run:

   ```sh
   uv run --offline --no-sync python kb/build.py advance-batch-pdf --batch path/to/batches/SOURCE_ID
   ```

   The command applies the existing output checks, retries a failed window, advances each sequence, creates the next temporary windows, runs stitch and recovery, assembles the DoclingDocument, and writes passage spans. Repeat the handoff for returned `pdf_windows` or `pdf_recovery` until the batch reports `status: prepared` and `phase: prepared`. Output files and progress remain inside the worker batch directory, so workers use separate window, recovery, and extraction paths. Re-running `advance-batch-pdf` resumes from recorded PDF progress. The command writes no database.

   If `advance-batch-pdf` returns `pdf_recovery_errors`, the command leaves a readable `prepared` batch with its partial coverage and returns `pdf_recovery_retry: retry-batch-pdf-recovery`. Keep the recovery JSON and correct its window references using the current `pdf_recovery` handoff. Then run:

   ```sh
   uv run --offline --no-sync python kb/build.py retry-batch-pdf-recovery \
     --batch path/to/batches/SOURCE_ID
   ```

   The retry accepts a waiting batch or a `prepared` batch that has not been marked ready, when its recovery check recorded defects. It rebuilds recovery windows and before/after context copies from accepted extraction outputs, checks the corrected JSON against current window names, and reruns assembly and spans when validation passes. It reads the same `recovery.json` path and preserves `records.json` and `media.jsonl`. A failed recheck returns `pdf_recovery_errors` and preserves the existing batch phase, status, spans and review entries. A successful recheck removes the prior automatic PDF-gap review entry only when its value matches the previous extraction manifest, then records current gaps and coverage while preserving unrelated review entries.

   Review `pdf_coverage` before readiness. `status` is `PARTIAL` when the source has deferred, unreadable, or pending pages and `COMPLETE` when every source page has accepted inspection. `selected` gives the requested physical pages; `inspected` gives accepted window pages; `unreadable` gives pages with unresolved cut or extraction failures; `deferred` gives source pages outside the selection; `pending` gives selected pages without accepted output or a recorded failure. The batch stores the same coverage object in `review.json`.

   After the current selection reaches `prepared`, widen it while retaining accepted windows and their passage IDs:

   ```sh
   uv run --offline --no-sync python kb/build.py extend-batch-pdf \
     --batch path/to/batches/SOURCE_ID --pages 90-100
   ```

   The new range must strictly contain the previous selected range. The command adds worker sequences only for newly selected pages. Complete their windows with `advance-batch-pdf`; the next `review.json` records updated inspected and deferred page ranges. Rebuilding spans preserves each prior selected-page passage ID and digest. An unchanged span keeps its ID and receives refreshed document offsets; changed span content gets a new page-local ID, while the earlier passage row remains available to existing citations.

3. Inspect a batch without writing to it or opening a database:

   ```sh
   uv run --offline --no-sync python kb/build.py inspect-batch --batch path/to/batches/SOURCE_ID
   ```

   The command returns `annotation_warnings` for malformed declared common fact annotation fields. Each warning gives the fact index and invalid field names. The check does not change `records.json`, fact literals, passage citations, or annotations. Unknown producer fields remain stored and do not appear in the warning list. Keep incomplete evidence in the batch; correct a field only from source evidence.

   The result also gives these fields. No file stores them: the command derives them from the batch files on each call.

   - `next_action`: the command for the next stage. `advance-batch-pdf` for status `awaiting-pdf`, `mark-batch-ready` for `prepared` (after the review), `prepare-batch` for a converted PDF without text (use another batch directory and `--pdf-pages`), `retry-batch-pdf-recovery` for a rejected recovery, `import-batch` for `ready` and `importing`, `mark-batch-ready` for `complete_with_refusals`, `null` for `complete`. The value does not replace the review.
   - `refused_records` and `records_error`: the records of the pinned `records.json` that stay out of the database, as a list and as text. Each entry gives `list`, `index`, `record_id`, `field`, `error` and `waiting` (`true`: the record names a record that is not stored). `media` in `list` is a line of `media.jsonl`. The fields are present before `mark-batch-ready` for a record that is no JSON object or cites another source, after `mark-batch-ready` for each record that the check refuses, and after an import that left out a record.
   - `incomplete_records`: after `mark-batch-ready`, each reason of a record that goes into the database with an error, for example a fact without a passage. The entries have the fields of `refused_records`. The row keeps the reason in the column `check_errors`.
   - `record_counts`: `literal_facts`, `relation_facts`, `facts_without_passage` and `rules` of `records.json`.
   - `unresolved_subjects`: each occurrence with `candidate_meaning_ids` and no `meaning_id`, with its passage and candidates.
   - `page_stages` (PDF): each physical page has one stage. Each stage gives `pages` and `action`. `action` is `null` when no work is required or the batch is `ready`, `importing` or `complete`.

     | Stage | Page | Action |
     |---|---|---|
     | `deferred` | outside the selected range | `extend-batch-pdf` |
     | `pending` | selected, no accepted output | `advance-batch-pdf` |
     | `awaiting_assembly` | accepted output, no passage yet | `advance-batch-pdf` |
     | `blank` | listed in `empty_pages` or without an item in a converted document | none |
     | `unreadable` | failed or not found, no passage | `advance-batch-pdf`, `retry-batch-pdf-recovery`, or a reviewed passage in `records.json` |
     | `without_passage` | accepted output, no text passage | a reviewed passage in `records.json` |
     | `passage_not_cited` | passage, no record or media reference cites it | none: a page needs no fact |
     | `subject_unresolved` | passage with an unresolved occurrence | set `meaning_id` when the source identifies the subject |
     | `cited` | a record or media reference cites the passage | none |

   - `page_errors` (PDF): the reported defects of each `unreadable` page. A blank page that forms its own window reaches the recovery agent, which reports `No content on the page.` here.

4. After a reviewer has read the source evidence, extraction manifest, span index, records, media references, language tags, evidence gaps, and conflicts, mark that batch ready:

   ```sh
   uv run --offline --no-sync python kb/build.py mark-batch-ready --batch path/to/batches/SOURCE_ID
   ```

   A media reference with `local_path` needs its explicit root during readiness:

   ```sh
   uv run --offline --no-sync python kb/build.py mark-batch-ready \
     --batch path/to/batches/SOURCE_ID --media-root path/to/media
   ```

   The command names each of these records in `refused_records` and accepts the batch. The import loads the other records.

   - A record that is no JSON object.
   - A record that cites a passage of another source.
   - A record that lacks its key, for example a meaning without `meaning_id`, or that `ontology.load` refuses for another reason ([list of these reasons](ONTOLOGY.md#load-a-record-with-an-error)).

   A record with an absent or a wrong value goes into the database with its reason, and `incomplete_records` names it. A database without the column `check_errors` refuses this record at the import, and `refused_records` then names it.

   A `records.json` in which the check refuses each record gives no ready batch. The check runs on a new empty database. The import checks the references to stored rows.

   The command applies `media_reference.normalize()` to each media row before it pins a ready revision. The existing segment types include `figure`. Table image regions use `figure` because `table` is not a media segment type. Invalid metadata or segment types leave the batch in its prior state and leave the canonical database unchanged.

   Curated records may add page-local rows under `records.json` key `passages`. Each manual passage must use `psg:SOURCE_ID:` and section `sec:SOURCE_ID`. For a selected PDF, set `locator` to exactly `PDF physical page N`. `N` is the one-based physical page number in the original PDF and must belong to the selected page ranges. Put printed page labels and within-page positions, for example `Printed p. 22, Figure 7, lower-right mortise detail`, in the passage `summary`. `write_spans()` generates extracted passage locators from Docling page metadata. Keep extracted locators as generated.

   For a drawing media segment, set `page_number` to the one-based physical page in the original PDF. Set `source_locator` to the printed page, figure or table label and the within-page position. Set `region` to an object with `x`, `y`, `width`, `height`, `frame_width`, and `frame_height` that describes the drawing region in its page or image frame. Facts and media references may cite manual passage IDs in the same batch. The coordinator checks stored passage identity conflicts before the source transaction.

   Readiness pins `records.json`, `media.jsonl`, `review.json`, the extraction manifest, Docling output, span files and span maps. `import-batch` checks the pinned hashes and source identity after taking the source-batch writer lock and before opening the canonical writer. A changed artifact fails before the first source commit. The importer repeats these checks on retries.

### Check wording before import

`mark-batch-ready` and `import-batch` check canonical and variant forms, each `domain_passage` definition in both `definition` and `definitions`, and language literals with either `rdf:langString` or an implicit datatype against their cited extracted or reviewed projected passage. Check the actual text at the passage ID. A heading can support a label while the definition appears in another passage. Keep the complete source sentence for a claim, including conditions and exceptions.

If a predicate takes a shorter value, or a definition needs interpretation, review the complete source sentence. Copy the record key from the wording error into the optional `wording_reviews` object in `review.json`. Give that key an object with `quote` containing the full sentence or line and `reason` explaining how it supports the record. A literal value must occur in the quote. Changing the record changes its key. A label must match the source spelling and case even after review. Correct an unsupported label or citation before proceeding.

For an observation from a drawing, use the selected physical PDF page and the manual passage procedure above. Set `span_sha256` to the SHA-256 digest of the UTF-8 summary. Quote the summary in the review and explain which feature supports the observation. The summary records the reviewer’s reading of the drawing. It does not establish that the text was printed on the page.

The check verifies text and sentence boundaries. The reviewer determines whether the source defines the term and whether the predicate preserves the full claim. Other datatypes still require source review.

## Interrupted preparation

`inspect-batch` refuses a batch with phase `preparing`. Run `prepare-batch` again with the same source list, source ID, KB revision and batch directory. The batch manifest keeps the `--pdf-pages` value.

## Correction of refused records

`import-batch` gives each record its own savepoint (`ontology.RecordLoader`). A record with an error stays out, for example a record that conflicts with a stored row. A record that names a refused record waits, and a media reference whose passage is not stored waits too. The other records load. The batch gets the phase `complete` and the status `complete_with_refusals` until each record is in the database. `batch.json` keeps the refused records and the digest of each loaded record (`loaded_records`) for each destination database.

A record of `incomplete_records` is in the database. A later batch or `ontology.py load` completes it with the correct value.

A second `import-batch` without a correction tries the refused records again. This loads a record whose absent row came from another source.

1. Correct the refused records in `records.json` from the source evidence. Change no loaded record and no other file of the batch.
2. Run `mark-batch-ready` with the same options as before. The command runs each check of the first readiness on the corrected records. It keeps the pins of the source, the spans, `media.jsonl` and `review.json`, and refuses a change of one of them. `record_corrections` in `batch.json` lists the SHA-256 of the refused and of the corrected `records.json`.
3. Run `import-batch` with the same database. The import verifies the loaded rows, keeps them and loads the corrected records.

The command refuses a correction in two states:

- No import recorded a refusal of the records, for example after an interruption. The database can hold the records. Run `import-batch` with the reviewed `records.json` first.
- The corrected file changes or lacks a record that a destination database of the batch holds. The message names the lists of these records. Prepare a separate batch for another version of a loaded record.

## Coordinator import

The coordinator imports one ready batch at a time into an existing knowledge base:

```sh
uv run --offline --no-sync python kb/build.py import-batch \
  --batch path/to/batches/SOURCE_ID --db path/to/kb.sqlite3 \
  --kb-revision COORDINATOR_REVISION
```

The coordinator may add `--media-root DIR` when a media reference uses a local relative path. The importer takes an exclusive `<database>.source-batch.lock` lock, checks source and stable-record identity, and commits the source rows, ontology records, and media references in resumable phases. A retry skips exact existing source rows, preserves the existing source edition and passage locators, and rejects a conflicting stable ID. A transient failure in the media transaction leaves the manifest at `status: importing`, `phase: records-loaded`; rerun `import-batch` with the same reviewed files and revision. The retry skips the committed source and ontology phases and retries the media transaction. Do not edit a ready artifact in place, except `records.json` after a refusal (section "Correction of refused records"). A changed media file fails its pinned digest check before the next write phase. The importer compares the supplied revision identifier with the batch manifest; it does not inspect or hash the KB database to establish a revision.

The coordinator should run `inspect-batch` for every worker directory before import, record unresolved evidence and conflicting claims in the batch review, and call `import-batch` serially. Facts and occurrences must cite a passage owned by the selected source. A fact that another source already states keeps its first passage, and the passage of this batch enters `src_fact_passage`. Media references may cite a stored passage or source statement through the existing media-reference writer. The importer never downloads or copies media bytes.

### Restart and source identity

Use one work directory per target database. The loop checks the target identity, source record, language, file digest and page digest before it skips a completed input. Use a fresh work directory if the target changes or if old receipts lack a target identity. Correct the source registration or page file before retrying a digest mismatch. A hold also stops dependent retries for the named source. Release the hold to resume. The loader imports rules as cases for review. Only a separate reviewed rule registration enables inference.

The PDF reader verifies registered file digests and cached page text. Keep the prior file when a check fails. Check the source edition before explicitly rebuilding a cache. Figure commands retain earlier sources outside a partial selection. The OCR reader uses the declared language first and the optional detection file for an undeclared source.
