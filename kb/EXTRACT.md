# Extracting sources to DoclingDocument files and row files

Docling reads text documents, image documents and PDF files only. A structured source gets no DoclingDocument file: RDF, CSV, TSV, XML, JSON, XLS, XLSX, other spreadsheets, Parquet and SQLite files. `kb/rdfimport.py` reads an RDF source. `kb/extract.py` writes the rows of a database source or a table source into a row file for the code import of the build.

## Commands

1. **Recording a source file in the source list**

`uv run python -B kb/acquire.py DOWNLOAD_URL --path FILE --source-list FILE --id ID [--title TEXT] [--publisher TEXT] [--edition TEXT] [--url PUBLICATION_URL] [--licence TEXT]`

The command downloads the file only when no file exists at `--path`. It then adds or updates one entry of the JSON Lines source list. Entry keys: `id`, `path`, `title`, `publisher`, `edition`, `url`, `download_url`, `licence`, `sha256`, `extraction`. A relative `path` starts in the folder of the source list. The key `extraction` holds the location of the Docling extraction of the source, relative to the folder of the source list, or null. No side file per source exists.

Invalid source mark: when the download fails (for example HTTP status 404), when the response or the file at `--path` holds no byte, or when the command cannot read the file at `--path`, the command writes the entry with the keys `"status": "invalid-source"` and `"reason"`. The key `reason` holds the cause as text, for example `HTTP status 404` or `empty file`. When the publisher redirects to another publisher or to an address without HTTPS, the download of this source stops, and `reason` names the new address without its user name, password, query and fragment. The key `sha256` then holds null when no readable file exists. The command prints the result and exits with code 2. A later call that reads the file removes both keys. An entry without the mark holds neither key. No database row holds the mark.

Archive: each regular file of an archive becomes one entry. Two members with one ID, for example `a/b.json` and `a--b.json`, get two IDs: each later member gets `--` and the start of the SHA-256 of its name. A member that the command cannot read gets an entry with the invalid source mark and the reason `unpack failed: member NAME: ...`. The other members get their entries. The key `unpack_gaps` of the archive entry lists each member that gave no file and an early end of the archive. An archive with a read failure and without a readable member gets the mark. Without `--max-unpacked-bytes`, the command writes no member that leaves less than 1 GiB free on the disk. `--max-unpacked-bytes N` sets the limit of the written bytes of the call, and `0` sets no limit. The result lists each member over the limit under `refused` with the limit, the written bytes and the size that the archive states. A later call with another limit writes the absent files.

Existing file and another `DOWNLOAD_URL`: the bytes come from the stored address, so the entry keeps `download_url`, `url` and `edition`. The key `other_addresses` lists the given address and edition with `observed` false. The key `notice` of the result names both addresses.

2. **Converting the sources**

`uv run python -B kb/extract.py [extract] --source-list FILE --out DIR [--extractions DIR] [--pdf-route docling|windows]`

The command reads each file at the `path` of each entry. It never downloads. Without `--extractions`, the command takes the key `extractions` of `kb.json` in the folder of the source list (function `kb_extractions`): a path relative to that folder, for example `"../../sources/ontology-engineering"` in `kb/ontology-engineering/kb.json`. Without the option and without the key, the folder is `$PWD/_local/sources/NAME`: `$PWD` is the current working directory and `NAME` is the name of the folder of the source list. An explicit option wins over the key. `--extractions DIR` names the folder of the Docling extractions of the knowledge base. The command copies each DoclingDocument file that it writes to `DIR/<id>.json` and writes the location of the copy into the key `extraction` of the entry (function `record_extractions`). It reads the list again after the copies and holds a lock of the folder of the list from that read to the write (function `source_list_lock`), so parallel runs keep the entries of each other. The function `assemble` does the same for the DoclingDocument file of a PDF when it gets the source list and the folder.

- `.html`, `.htm`, `.md`, `.docx`, `.pptx`: Docling converts the file to `OUT/docling/<id>.json`.
- `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.bmp`, `.webp`: `kb/docling_convert.py` reads the image with Tesseract and the layout models (section "Local conversion"). An image without a result gets the invalid source mark. An image format without a media type in the document library gives `application/octet-stream` and a note with the name of the format.
- `.tex`, `.bbl`: the literal source reader writes a Docling document with file and line provenance. It identifies equations, citations, bibliography entries and figure references. It never runs TeX, expands macros or follows inputs. Review the reader's `source_gaps` for unsupported commands and encoding errors.
- `.txt`, `.rst`, `.rmd`, `.asc`, `.org`: a text document. The code writes `OUT/docling/<id>.json` (function `text_document`): one text item per paragraph, in file order. A paragraph is a run of lines with text; a line with only white space ends it. The item meta key `source__locator` holds the locator `line N`: `N` is the line number of the first line of the paragraph, from 1. Only LF, CR and CR LF end a line (function `text_lines`): a form feed stays in its line. The section "Open points of a source" describes the encoding. Each paragraph starts one span of `kb/passages.py` with the locator `line N`. The reader reads the markup of `.rst`, `.rmd`, `.asc` and `.org` as plain text, and the manifest key `text_format` holds the suffix without the dot. The program compares each suffix without upper and lower case, so `.Rmd` is `.rmd`. An `.asc` file with a line that starts with `-----BEGIN PGP` is a signature, a key or a signed message: it gets class `unsupported` and the key `class_reason` with the text `a line of the file starts with -----BEGIN PGP: a signature, a key or a signed message`. The encoding of the file changes nothing. Such a line between two equal delimiter lines of AsciiDoc (`----`, `....`) is an example and does not count.
- `.pdf`: the metadata step writes the metadata of the PDF into the manifest entry (key `pdf`). With `--pdf-route docling`, `kb/docling_convert.py` then converts the PDF (section "Local conversion"). This is the default of the command and of `kb/build.py prepare-batch`; the environment variable `ENG_SK_PDF_ROUTE` replaces it (function `default_pdf_route`). The function `main` without `pdf_route` uses `windows`. The entry key `conversion` holds `status` (`complete`, `partial` or `failed`), `run`, `failed_pages`, `ocr_pages` and `notes`. A PDF with the status `complete` gets `docling`, `pdf_gaps` and `pdf_content` in this command. The key `page_review` of `pdf_gaps` lists each page with an incomplete text, an OCR state other than `read` or a unit with a second reading. Its plan holds no sequence, and no agent reads it. A PDF with the status `partial` or `failed` keeps `docling` null and goes to the windows, as each PDF does with `--pdf-route windows`. Agents of the windows read window files with the pages of the PDF, never the PDF file (section "Plan and windows"). The assembly writes `OUT/docling/<id>.json` of such a PDF.
- `.ttl`, `.nt`, `.owl`, `.rdf`: the manifest lists the file with class `structured` for `kb/rdfimport.py`. No conversion happens. `kb/rdfimport.py` streams an N-Triples file (`.nt`) and an RDF/XML file into a temporary SQLite table, grouped by subject. A Turtle file loads whole into memory.
- `.sqlite3`, `.sqlite`, `.db`: database sources. A file whose first 16 bytes hold the SQLite header gets class `structured`. The reader (function `database_rows`) writes the row file `OUT/rows/<id>.jsonl` and the manifest keys `rows`, `rows_sha256`, `database` and `database_gaps` (section "Database sources"). Docling reads no database source. A file without the header gets class `unsupported` and the key `class_reason` with the text `no SQLite header`.
- `.csv`, `.tsv`, `.xlsx`, `.xls`, `.parquet`, `.tabs`, `.xml`, `.json`: table sources of class `structured`. The reader (function `table_rows`) writes the row file `OUT/rows/<id>.jsonl` and the manifest keys `rows`, `rows_sha256`, `tools`, `table` (`{table, rows, read, header}` per table) and `notes`. Docling reads no table source. A `.csv` file or a `.tsv` file can start with a metadata block (function `metadata_block`): lines that start with `#` and form one YAML mapping, as in SSSOM/TSV (Simple Standard for Sharing Ontological Mappings). The reader reads no CSV record from these lines, and the header line `metadata: JSON` of the table holds the mapping. An `.xml` file without the root element `ClaML` gets class `unsupported` and the key `class_reason` with the text `no ClaML root element`. A `.json` file has no fixed schema (function `_json_tables`): a top-level list gives one table named after the file; a top-level object gives one table per list that it holds, also in a nested object, named after the key path of the list. A list with an object gives one row per object. A list without an object gives one row per string, number, `true` or `false`, with the column `value`. Each row has the row locator `TABLE {"row":N}`, with N the position of the item in the list, from 1. Each other item of the list gives the note `not read: item N of TABLE (TYPE)`. The columns are the key paths of the scalar values; a nested list gives one column with its JSON text. A key path joins the keys with a dot. A dot inside a key gives `\.` and a backslash gives `\\`, so two key paths never give the same name. Each other value of a top-level object gives one line of `notes`. A repeated key of an object keeps its last value and gives the note `repeated key KEY at PATH`. A file without a table (a top-level scalar, `null`, `[]`, `{}`, a list of lists) gets class `unsupported` and the key `class_reason` with the text `no list of objects`, and one line of the error document; step `maps` waits for no map of it. A `.json` file that does not parse, or that holds `NaN`, `Infinity`, `-Infinity` or a number outside the range of a float, gets the invalid source mark with the reason `read failed: ...` and one line of the error document `OUT/errors.jsonl`. The reader parses the file once with `json.load` and writes the rows from a generator: the memory holds the parsed file and no copy of the rows. The code import reads a JSON source only through a map with `kb:status` `reviewed` (`kb/table_import.py` `JSON_SUFFIXES`).
- Other suffixes (for example `.java`, `.jsp`): the manifest lists the file with class `unsupported`. No conversion happens.

The command writes `OUT/manifest.json`.

Row file `OUT/rows/<id>.jsonl` (function `write_row_file`): JSON Lines, one line per row, in table order and in row order. Each line holds the keys `table` (the table name), `locator` (the row locator) and `columns` (the list `[COLUMN, VALUE]` of each column with a value, in column order). A column name can repeat in one row. The reader writes the lines to a temporary file and replaces the row file only after the read count of each table equals its row count. The code import of the build reads the row file. No agent step reads it.

The command appends one line to the log `OUT/extract-log.jsonl` (JSON Lines) for each entry with a file that code cannot read or convert, and leaves the entry out of `OUT/manifest.json`. The line holds the keys `time`, `id`, `path`, `"status": "invalid-source"`, `reason` and `run`. Causes: the entry holds the invalid source mark of `kb/acquire.py` (the line copies its `reason`), the local path holds no file (`file missing`), the file holds no byte (`empty file`), a read of the file fails (`read failed: ...`), or the conversion raises an exception (`conversion failed: CLASS: ...`, with the class name of the exception; function `convert_source`). The command writes the mark into no other file than the log and the error document, and into no database row. After a mark, the command continues with the next entry. A later step of `kb/build.py` gives no work to the source until the user reviews the error document and requests a new run.

Run log: the key `run` holds the start time of the run (UTC, ISO 8601). Each log line of the run and `OUT/manifest.json` hold it. After each new manifest entry, the command appends one log line with the keys `time`, `id`, `path`, `"status": "extracted"`, `reason` null, `run` and `entry` (the manifest entry), function `log_extracted`. The command writes `OUT/manifest.json` once, at the end of the run. A stop of the run leaves the log lines of the finished sources and the manifest of the earlier run.

Error document (`kb/error_document.py`): the command first removes the lines of step `extract` from `OUT/errors.jsonl`. Then it appends one line of step `extract` with the keys `step`, `source`, `record`, `reason` and `time` for each invalid source mark (`record` null: an error of the whole file). After `OUT/manifest.json`, it appends one line for each error of a manifest entry (function `entry_errors`): the class `unsupported` (`record` null), the key `metadata_error` (`record` null for an RDF source that no syntax parses, else `metadata`) each text of the key `source_gaps` (`record` `content`), each text of the key `unpack_gaps` of an archive (`record` `archive`) and each truncated table or table without a row key of a database source (`record` `table NAME`). A later step of `kb/build.py` gives no work to a source with an error of the whole file. A JSON file that does not parse gets the invalid source mark with the reason `read failed: ...` and one line of the error document.

3. **Running the extraction again**

The command `kb/extract.py extract` reads `OUT/manifest.json` of the earlier run when the file exists. It keeps the finished extraction of each source whose file did not change (function `kept_entry`). The command `kb/build.py --rerun extract` therefore converts only the new and the changed sources.

The command stages each document and row file on its destination filesystem, checks its digest and retains the prior file through a hard link under `OUT/.extract-pending`. The manifest run identifies the committed files. A write failure stops the build. Recovery restores prior files before a retry when the manifest still names the previous run. Independent input errors still allow other conversions to finish.

The function `check_log` checks timestamps, status, identity, paths and digests before reuse. It records malformed lines with their line numbers, reasons and exact bytes in Base64 in `OUT/extract-log.damage.jsonl`. It distinguishes a truncated tail from damage inside the log. If the evidence write fails, the original log stays intact. The keep rule checks entries from runs later than the manifest against current inputs and output bytes.

The single-source batch stays in `preparing` until exactly one manifest entry matches its ID and source digest. A retry can recover a legacy empty preparation after checking identity, phase, review, empty records and span index. Reviewed and imported batches keep their existing protections.

1. Kept entry: the earlier manifest holds an entry with the same `id`, the same `source_sha256` as the SHA-256 of the file now, the same `file` and the same `class`. The key `reader` of a table or text source holds the revision of its reader and the stated encoding: another value gives a new read of the source. A `.txt` source of an earlier reader stays when its encoding leaves nothing open. The key `metadata_reader` holds the revision of the metadata reader: another value gives a new read of the metadata and no conversion. The command starts from `source_metadata` or reads the source metadata for a legacy entry. Removing a source-list override restores the original value. Each non-empty value of `title`, `publisher`, `edition`, `url`, `licence` and `download_url` of the source list entry replaces the value of `metadata`.
2. Kept entry of an HTML or Markdown file: the keys `docling` and `docling_sha256` stay when the file `OUT/<docling>` exists and its SHA-256 equals `docling_sha256`. Kept entry of a database or table file: the keys `rows` and `rows_sha256` stay when the row file `OUT/<rows>` exists and its SHA-256 equals `rows_sha256`. The command runs no conversion. When the file does not exist or has another SHA-256, the command reads the source again, as for a new entry. An earlier entry of class `docling` of a database or table file has another class: the command reads the source again.
3. Kept PDF entry: the key `pdf` stays, with `path` set to the absolute path of the file now. The keys `docling`, `docling_sha256` and `pdf_gaps` stay when the DoclingDocument file exists with that SHA-256. Else the command sets `docling` to null and removes `docling_sha256` and `pdf_gaps`. The assembly of the build then writes the file again from the agent outputs.
4. An entry with another `source_sha256`, another `file` or another `class`, and an entry that the earlier manifest does not hold, goes through the extraction of item "Converting the sources". A changed file under an existing id is another edition: register it with a new id.
5. The manifest holds the keys `extracted` and `kept` beside `run_date`, `run` and `files`. `extracted` lists the ids that the run read and converted or listed anew. `kept` lists the ids of the kept entries with no conversion in this run, also the entries of the log lines of a stopped run. Both lists follow the order of the source list. Each id of `files` is in one of them.
6. The command copies each DoclingDocument file that the run writes to the folder of the Docling extractions: `--extractions`, else the key `extractions` of `kb.json`, else `$PWD/_local/sources/NAME`. It compares each registered location and copy digest against the requested directory and manifest. A retry replaces a missing, partial or stale copy and updates its registration only after checking the bytes.

An entry with the invalid source mark gets its log line and no manifest entry, also when the earlier manifest holds it. The command prints `N entries listed, K kept`.

New conversion of one source: move its DoclingDocument file `OUT/docling/<id>.json` aside, or for a database or table source its row file `OUT/rows/<id>.jsonl`, then run the command again. For an HTML, Markdown, database or table source, the command then reads that source again and lists its id under `extracted`. For a PDF, the command sets `docling` to null, and the assembly of the build writes the file again from the agent outputs.

4. **Planning the PDF sequences**

`uv run python -B kb/extract.py plan --out DIR [--short-pdf-pages N]`

The command writes `OUT/pdf/<id>/plan.json` for each PDF of the manifest: `source_id`, `pdf` (path of the PDF file), `pages`, `short_pdf_pages` and `sequences` (`sequence`, `start_page`, `end_page`). `N` defaults to 4. `plan.json` is code state. It is no task file for an agent. The key `source_sha256` names the PDF of the page texts. When the PDF at the path changes, the folder `OUT/pdf/<id>` moves to `OUT/pdf-earlier/<id>/<SHA-256>` and the new PDF gets new windows; when the earlier PDF returns, its folder returns too (function `keep_state`). The assembly gives no document from the page texts of another PDF: the build writes one line of the error document and continues with the other PDFs. A `plan.json` of an earlier program holds no digest. Its page texts stay, `source_sha256` is `null`, the key `seen_sha256` holds the digest of the present PDF, and `pdf_gaps.unknown_file` states that the equality of the two PDF files is unknown. A later change of the PDF moves this folder too.

5. **Building the span maps**

`uv run python -B kb/load_sources.py --source-list FILE --out DIR --db FILE spans`

The step reads the DoclingDocument files. It reads no row file. The locator of a span is the value of the meta key `source__locator` of its section header or title when the header holds it. A DoclingDocument file of a database source of an earlier version of `kb/extract.py` holds the key, for example `part {"part_id":7}`. `kb/extract.py` now writes a row file for a database source. Else the locator is the document item reference of the header plus the page, for example `#/texts/12 p.3`. The span key and the anchor stay the document item reference.

## Local conversion

`uv run python -B kb/docling_convert.py --source-list FILE --out DIR [--ids ID ...] [--languages FILE] [--scan-pages FILE] [--workers 1|2|3] [--device auto|cpu|mps|cuda] [--force]`

The script converts each PDF, image, DOCX, PPTX, HTML, Markdown and text source of the lists into one DoclingDocument file. It uses the models of the local cache and downloads nothing (`HF_HUB_OFFLINE=1`). Each worker process loads the models one time, and the log holds one `load` line for each process. `kb/extract.py` calls the same function with the folder `OUT/converted`. Run the script first with this folder and `--workers 2` or `3` for many PDF files; `kb/extract.py` then finds the finished files.

- `DIR/docling/ID.json`: the DoclingDocument. `prov` holds the page and the box of each PDF or image item. PPTX items have the slide number and a box in EMU (English Metric Units). HTML, Markdown, DOCX and text items have no page and no box.
- `DIR/ocr/ID.lines.jsonl`: each OCR line with `page`, `block`, `paragraph`, `line`, `words`, `bbox`, `text` and `confidence` (0 to 100). The unit of `bbox` is the point for a PDF and the pixel for an image, from the top left.
- `DIR/docling/ID.run.json`: `source_sha256`, `docling_sha256`, `lines_sha256`, `versions`, `model_snapshots`, `traineddata_sha256`, `options`, `device`, `status`, `failed_pages`, `notes` and `pages` (`page`, `route`, `parse_score`, `layout_score`, `ocr_score`, `ocr_confidence`, `ocr_state`, `error`). The script writes this file last. A result counts as finished only when the digests of the run file agree with the files.
- `DIR/logs/docling-convert.jsonl`: the loads, the conversions and the errors.

Rules:

1. **Page route.** `text` reads the text layer. `ocr` reads a page with a picture and fewer than 30 characters. `ocr_broken_text_layer` reads a page whose text layer does not agree with the drawn text; the run file keeps the text layer in `second_text`. Text inside a picture of a page with the route `text` gets no OCR.
2. **OCR items.** Each item with OCR lines holds the meta keys `ocr__engine`, `ocr__version`, `ocr__languages` and `ocr__confidence`.
3. **OCR language.** The language of the source list selects the language data. When the data is absent, English data reads the page and `notes` names the absent data.
4. **Failures.** The script converts a PDF in ranges of 50 pages. A range with an error runs again page by page. A failed page keeps its page entry, its error and its `pdftotext` text in the run file, and the status is `partial`. A source with an error gives one log line, and the next source runs. A process that stops gives its source one more attempt alone.
5. **Changed file.** A file that differs from the digest of the source list gives an error, and the earlier result stays with its own `source_sha256`. Without a digest in the list, a changed file gives a new conversion.
6. **Equal key.** The key is the digest of the source digest, versions, model snapshots, options, device and OCR languages. An equal key needs no new run; `--force` runs again. Another device can change the box coordinates.

`uv run python -B kb/document_items.py --source-list FILE --converted DIR --out WORK [--pages WORK/pages] [--ids ID ...]`

The script reads the finished conversions and writes `WORK/docling-pages/ID.jsonl` and `WORK/items/ID.docling.items.jsonl`.

- A document without page numbers (HTML, Markdown, DOCX, text) gives no page line, no item and no file. The count `without_pages` and one line of `WORK/logs/document-items.jsonl` name the source.
- A page line holds the text in reading order, `docling_sha256`, `word_share`, `missing_words`, `text_state` and `method`. The script compares each page with a second reading: `pdftotext -layout`, or the OCR lines. A line of the second reading that the document lacks goes behind the page text and into `added_lines`. A page with a `word_share` below 0.98 has the state `incomplete` and `second_text`. A page without a second reading has the state `unchecked`. An OCR page with a number before `I/min`, `I/h` or `I/s` has `unit_candidates`: the printed unit, the unit with the litre symbol and the start in the text. The text stays as read.
- An item row has the columns of `src_document_item`: each heading, table, figure, numbered formula and reference entry with its number, title, page, box and `self_ref`. The PDF outline gives the level of a heading; without an outline, the count of the number parts gives it. A header without both has no level. `method` names the rule.

`uv run python -B kb/ocr_pages.py --scan-pages FILE --pages WORK/pages --source-list FILE --report FILE [--converted DIR] [--languages FILE] [--workers 1|2|3]`

The script converts each source of the scan page list with `kb/docling_convert.py` and writes the text of the scan pages into the page files. Each page keeps its OCR text with `ocr_confidence` and `ocr_state`: `read`, `low_confidence` (below 70), `short` (fewer than 30 characters) or `failed`. Only a page with the state `read` gets the page kind `body`. `ocr_language` names the language data of the reading, and `ocr_language_absent` names the language of the source without data on the computer. The report lists the pages of each state (`short` holds a text of fewer than 30 characters, `no_text` holds none), and `texts` gives page, state, confidence and text of each page with the state `short` or `low_confidence`. The printed key `missing` names these pages and each absent language.

`uv run python -B kb/pdf_pages.py --sources FILE... --out WORK [--database FILE] [--converted DIR] [--languages FILE] [--workers 1|2|3] [--device auto|cpu|mps|cuda] [--force]`

The script writes the page files `WORK/pages/ID.jsonl` that `kb/ingest_loop.py` loads. It converts each PDF that needs a page and has no finished conversion, and takes the page text from the document. A page of a PDF without a usable conversion gets the `pdftotext -layout` text, and the log names the cause. A page file of an earlier run stays; `--force` writes it again.

## Inventory of a source list

`uv run python -B kb/extract.py inventory --source-list FILE [--sources DIR]`

The action reports the entries of the source list before `extract` converts a file. It needs no `--out`. It converts nothing, writes no file, changes no entry of the source list and excludes no source. It prints one JSON object with these keys:

- `entries`: the count of entries of the source list.
- `classes`: the entry count and the byte total of distinct readable paths in each class (`docling`, `structured`, `unsupported`) for each entry whose file code can read. The class comes from `entry_class`. A database file without the SQLite header gets class `unsupported`.
- `unsupported`: `id`, `file` and `reason` of each entry of class `unsupported`.
- `invalid`: `id`, `path` and `reason` of each entry with the invalid source mark, a missing file, an empty file (`read_reason`) or a file that code cannot read, a PDF file included. The action continues after such an entry.
- `duplicates`: `sha256` and `ids` of each group of entries whose files have equal bytes.
- `pdf_pages`: the page total of distinct readable PDF paths.
- `distinct_files` counts readable resolved paths once, even when two IDs name one path. Two paths with equal bytes count twice.
- `scan` lists the roots, the completion flag and each error with its path and reason. The command scans `--sources DIR` or the parent folders of valid inputs. A missing list gives null totals. An empty list needs an explicit root.
- `unnamed_files` lists files outside the named paths and the source list. One root gives relative paths. Multiple roots give absolute paths. An incomplete scan retains observed paths and gives a null count.

The class of a table source (`.csv`, `.tsv`, `.xml`, `.json` and the other `TABLE_SUFFIXES`) comes from the suffix only. The action does not run `table_class`, so an `.xml` file without the ClaML root element and a `.json` file without a table show as `structured` here and get class `unsupported` in `extract`.

## Output format

`DoclingDocument` (`docling_core.types.doc.DoclingDocument`, docling-core 2.110.0) is the output format of the extraction of a text document, an image document and a PDF file. A structured source gets no DoclingDocument file. Text, tables and pictures of a PDF go into this format:

- `TextItem`: `label`, `text`, `orig`, `prov`. The labels `title`, `section_header`, `list_item`, `code` and `formula` use the subclasses `TitleItem`, `SectionHeaderItem`, `ListItem`, `CodeItem` and `FormulaItem` of `TextItem`.
- `TableItem`: `data` with `table_cells`, `num_rows` and `num_cols`; `captions`.
- `PictureItem`: `prov`, `captions` and `meta` with the description (`meta.description.text`). A `PictureItem` has no image file: its `prov` (`page_no`, `bbox`) locates the picture in the PDF.
- `ProvenanceItem` (one item of `prov`): `page_no`, `bbox`, `charspan`.

Each PDF manifest entry records its page `CropBox` and `MediaBox` as `[left, bottom, right, top]` in PDF user-space points. Window and recovery assignments include the same boxes for their pages. `page_sizes` gives the visible page width and height in points. Agent `TOPLEFT` bounding boxes use the visible CropBox top-left as `(0, 0)`, with `x` increasing rightward and `y` downward. To convert original PDF user-space coordinates, use `x_crop = x - crop_left` and `y_crop = crop_top - y`. This keeps measured points aligned when the CropBox has a nonzero inset inside the MediaBox.

For explicitly selected PDF page batches, `write_spans` retains earlier page-local span rows across a refresh. A span with the same physical page and digest keeps its passage ID while its normalized-document offsets update. Changed text receives a new ID on that physical page; the earlier span remains in the span file for existing citations. Each span's `document_sha256` identifies the DoclingDocument revision for its `start`, `end` and normalized line offsets. A historical span whose content is no longer present keeps its prior revision digest and offsets. The span map resolves current extraction keys to current span IDs only. Repeated equal text on one page is matched by its prior key when possible and otherwise by stable order.

## Review original locations before import

1. **Prepare the source.** Run `kb/build.py prepare-batch` on the registered source. HTML, Markdown, TeX and bibliography batches add `out/spans/source-locations.json`. The file names the original source, its SHA-256, its format, candidate items and gaps. The batch manifest records its digest. For an older batch, preserve its files and prepare a separate batch with the same source ID and edition.

2. **Compare the representations.** Check each item against the original. HTML sections use the direct HTML cut and source anchors. The inventory separates equations, figures and standalone images. Markdown sections use inclusive one-based lines. Table rows and columns start at one, including the header row. The reader matches tables by cell position and content and headings by unique text. Each matched Docling span keeps its derivative locator and adds `original_locator` and `original_key`. Review missing, ambiguous or interface content in `review.json`. An asset status of `available` means a local file exists under the source directory. The reader never fetches assets.

3. **Select original passages.** Put the original digest and the reviewed item keys in `records.json`, for example `{"source_projection":{"source_sha256":"SOURCE_DIGEST","location_keys":["REVIEWED_ITEM_KEY"]}}`. Omit this field to keep only the ordinary Docling passages. Use the item's `passage_id` for an associated reference in `media.jsonl`, with the original asset locator, actual revision, observation timestamp and provenance. The reviewer supplies the canonical URI and any verified rights metadata. Multiple references can use the same local asset.

4. **Verify and import.** Use `inspect-batch`, then `mark-batch-ready`. The loader reconstructs the selected passages from source bytes and rejects repeated or unresolved keys and conflicting identities. Keep the recorded gaps in the review. The normal `import-batch` command adds the reviewed passages to the source edition and preserves the Docling IDs. Inspect the returned `extraction_status` and `extraction_errors` for unsupported inputs. A prepared metadata record alone provides no passage coverage.

## Metadata step

Before any conversion, `kb/extract.py extract` writes for each PDF the key `pdf` of its manifest entry:

- `path`: the absolute path of the PDF file.
- `bytes`: the size of the file in bytes.
- `pages`: the page count.
- `page_sizes`: `[width, height]` in points for each visible page, page 1 first (`PdfDocument.get_page_size()` of pypdfium2).
- `page_boxes`: each page's original `CropBox` and `MediaBox`, each `[left, bottom, right, top]` in PDF user-space points, page 1 first.
- `outline`: the bookmarks `[{"title", "level", "page"}]` from `PdfDocument.get_toc()` of pypdfium2. `level` 1 is the top level. `page` is `null` when a bookmark has no page.
- `info`: the document information from `PdfDocument.get_metadata_dict()` of pypdfium2, with the keys `Title`, `Author`, `Subject`, `Keywords`, `Creator`, `Producer`, `CreationDate` and `ModDate`. An absent value is an empty string. The dates keep the PDF form `D:YYYYMMDDHHmmSS`.

The step extracts no text.

## Open points of a source (`source_gaps`)

A reader keeps each record of a source and names each point that the source leaves open. The manifest key `source_gaps` holds one text for each point, with its lines or cells. The error document holds the same text (step `extract`, `record` `content`), the command prints it, and the record of the build step `extract` holds it under `report`. A manifest entry without `source_gaps` has no such point.

1. **Encoding of a text file** (`.txt`, `.csv`, `.tsv`, `.json`, `.tabs`; function `text_encoding`). The byte order mark wins, then the key `encoding` of the source list entry (option `--encoding` of `kb/acquire.py`), then UTF-8. Without a stated encoding, each byte outside UTF-8 takes its Windows-1252 sign, each valid UTF-8 sign stays, and the text names the lines. A byte that no encoding defines gives U+FFFD.
2. **Quotation marks of a CSV or TSV file** (function `_csv_records`). A quotation mark without its closing mark gives one row for its line, and the later lines stay rows. This also holds when two open marks close each other and a later line has the cell count of a row. The text names each next line with another cell count, because it can be a part of the open cell. Text after a closing quotation mark stays in its cell, and the text names each line range that gives one row. A quoted cell of more than one line stays one row; when a later line has the cell count of a row, the text names the lines, because the source does not show if they are rows. The size of a cell has no limit.
3. **Values of a JSON file** (function `read_json_source`). A number keeps the text of the source, for example `10.50`. `NaN`, `Infinity`, `-Infinity` and a number outside the range of a 64-bit number stay as text. An integer has no limit of digits. An escape of half a surrogate pair stays as the text of the escape.
4. **Formulas of an `.xlsx` file** (function `_xlsx_tables`). A formula without a stored result gives the pair `COLUMN (formula)` with its text, and the text names the cell or the cell range. A formula in or above the row of the column names has its cell in the text only. The reader calculates nothing.
5. **Database file** (functions `readable_database`, `_journal_gaps`). A change of the write-ahead log during the read and an unfinished write in a rollback journal each give one text.

Additional columns of a workbook: the pair `COLUMN (format)` holds the number format of a number when the format shows a unit, a percent sign, a currency sign or another word, for example `0.0" mm"`. The pair `COLUMN (comment)` holds the comment of the cell. The value stays the value of the file. A comment in or above the row of the column names stands in the table header. The reader reads each sheet to its last row; a value outside the range that the file states gives one note.

Column names: a repeated title gets its position, for example `unit` and `unit (column 5)`. The key `columns` of each table of the manifest lists the names, so a title with a comma stays one name.

Metadata: the publisher comes from a field of the source that states a publisher. An author, a creator, a site name and the authoring program of a PDF have their own keys `author`, `creator`, `site_name` and `created_with`. The command lists each source without a publisher.

Source ID: an ID with a path character, or an ID whose file name is longer than the file system takes, gives one line of the error document. The manifest key `not_read` holds the reason of each source that the run left out. The other sources continue.

## Database sources

`kb/extract.py extract` reads a source with the suffix `.sqlite3`, `.sqlite` or `.db` and the SQLite header with the function `database_rows`. The function writes one row file `OUT/rows/<id>.jsonl` and no DoclingDocument file. The steps after the extraction never open the source database: the code import of the build reads the row file. A database file with the tables `kb_entity`, `kb_meaning`, `kb_fact` and `src_source_passage` (`KB_TABLES`, function `is_knowledge_base`) is a knowledge base of engineering-skills: its manifest entry gets the key `knowledge_base` true and no row file, and the build reads it as it is, with no import and no merge.


1. **Read-only open**

   The reader opens the file through the URI `file:...?mode=ro&immutable=1`, sets `PRAGMA query_only=ON` and `PRAGMA trusted_schema=OFF`, and loads no extension. `immutable=1` makes SQLite read the bytes of the acquired file and create no journal file beside it, also for a file in journal mode WAL. SQLite ignores the write-ahead log of an immutable file. So the reader opens a file with a non-empty log `FILE-wal` in its place and with its log (function `readable_database`), and the row file holds the committed rows of the log. With the index file `FILE-shm`, it reads with `mode=ro`. Without the index file, it takes an exclusive lock for the read, keeps the index in memory and leaves the log unchanged. SQLite asks for the right to write the file for this lock. Without this right, the entry gets the invalid source mark, and the reason names the right. The reader writes no second file. The manifest key `log_sha256` holds the SHA-256 of the log, and another log gives a new read. The reader writes no file beside the source file and closes the connection after the read. The reader decodes text as UTF-8 and replaces each invalid byte.


2. **Schema from the file**

   The reader takes the objects of `PRAGMA table_list` of the schema `main` (SQLite 3.37 or later). It reads each object of the type `table` whose name does not start with `sqlite_`, in name order. Of each table, it reads the columns of `PRAGMA table_xinfo` with `hidden` 0, in table order. A generated column gives no column of the row. No rule of one database or one domain exists in the reader.


3. **Objects that the reader does not read**

   The reader reads no row of these objects: a virtual table (the rows come from a module), a shadow table (index data of a virtual table), a view (the rows repeat rows of tables) and an internal table (a name that starts with `sqlite_`). The manifest key `database.not_read` lists each of them with its name, its type and the reason.


4. **Row key and row locator**

   The row key is the declared primary key, in key order. A table without a declared primary key takes the SQLite row number under the first name of `rowid`, `_rowid_`, `oid` that is no column name of the table. A table with no free name gives no row and goes into `database_gaps.tables_without_row_key`. SQLite accepts a NULL value in a declared key column of a rowid table that has no `INTEGER PRIMARY KEY`. When a row of such a table holds a NULL key value, the reader adds the free row number name to the key of the table, for example `lot {"lot_code":null,"rowid":4}`. Each row locator then stays unique. The table goes into `database_gaps.tables_with_null_key`. The reader reads the rows in key order. The row locator is the table name, one space, then the JSON object from each key column name to its value, for example `part {"part_id":7}` or `note {"rowid":3}`. The key `locator` of the line of the row file holds it. The row number of a table without a primary key stays valid for one file: the SHA-256 of the source list entry names that file.


5. **Value text**

   An integer and a real number give their Python text (`str`). A text value gives its text. A binary value gives `<binary value: N bytes, SHA-256 HEX>`. A NULL value gives no column. A binary key value takes its value text in the row locator.


6. **Reading all rows**

   The reader fetches up to `DATABASE_BATCH_ROWS` (10000) rows at a time from one ordered cursor per table until the cursor returns no rows. The batch size sets no total row limit. The reader writes the lines of the row file to a temporary file, compares the processed count of each keyed table with SQLite `COUNT(*)`, then replaces the destination file. A failure leaves the previous row file intact. The extraction log identifies the source and, for row processing failures, the table and row count. The reader continues with the next source.

   The next extraction run reads the database again when the earlier manifest reports an incomplete keyed table, even when both hashes match. A table without a usable row key keeps its gap and does not by itself trigger another extraction. For a build that already finished extraction, use `--rerun extract`.


7. **Manifest keys `rows`, `database` and `database_gaps`**

   `rows` holds the row file `rows/<id>.jsonl` and `rows_sha256` its SHA-256. `docling` is null. `database.tables` holds `{table, rows, read, key, columns, sql}` per table: the row count, the count of rows read, the key column names, the column names and the `CREATE` text of the table from `sqlite_schema`. `database.not_read` holds `{name, type, reason}` per object that the reader does not read. `database_gaps.truncated_tables` holds `{table, rows, read}` per table with `read` below `rows`. `database_gaps.tables_without_row_key` holds the names of the tables with no row key. `database_gaps.tables_with_null_key` holds the names of the tables whose key takes the row number because of a NULL key value. `tools` holds the SQLite library version. Two runs on the same file give the same bytes.


8. **One line per row**

   Each row gives one line of the row file: `{"table": NAME, "locator": LOCATOR, "columns": [[COLUMN, VALUE], ...]}`. A row with only NULL values gives an empty list `columns`.


9. **Read failure**

   A `sqlite3` error of the read (a damaged file, an encrypted file) gives one line of `OUT/extract-log.jsonl` with the reason `read failed: ...` and no manifest entry. The run continues with the next entry.

## Plan and windows

1. **Short PDF.** A PDF with at most `N` pages (`--short-pdf-pages N`, default 4) goes to one agent for the whole PDF: one window from page 1 to the last page.
2. **Long PDF.** The top-level chapters are the outline entries of the lowest level number that carry a page. Each chapter is one sequence, from its first page to the page before the next chapter. The pages before the first chapter form one sequence. A PDF without an outline is one sequence. The sequences run in parallel. The windows of one sequence run one after another.
3. **Window.** A window is a page range for one agent. It holds at most `N` pages. The first window of a sequence starts at the first page of the sequence with no cursor. The agent reads the window file from the start point, decides where it stops inside the window and returns its items and its end cursor. The sequence ends only when the agent output states `sequence_end: true`. Otherwise, the next window of the sequence starts at the page of the end cursor, with that cursor.
4. **Cursor.** A cursor is `{"page": P, "text": "..."}`: the page where the agent stopped and the last sentence that it extracted, word for word.
5. **Agent inputs.** The coordinator gives each agent the values of one window of `build-state.json` `next.inputs.windows`: `window_file` (path of the window file), `source_id`, `sequence`, `attempt` (1 or 2), `start_page` and `end_page` (the pages of the original PDF), `start` (the start cursor or `null`), `output` (path of the output file), `prompt` (`skills/knowledge-curation/agents/pdf.md`), `sequence_end_page`, `page_sizes` and `page_boxes`. `sequence_end_page` is the last page of the sequence, counted in the window file from 1, or `null` when the sequence ends after the window. When the window holds `sequence_end_page`, the agent states `sequence_end: true` after it extracts the end of that page. `page_sizes` holds `[width, height]` in PDF points of each page of the window file, page 1 of the window file first, from `page_sizes` of the metadata step. `page_boxes` holds the original page `CropBox` and `MediaBox`, each `[left, bottom, right, top]` in PDF user-space points. Use the visible CropBox top-left as `(0,0)` for each `TOPLEFT` bbox; `x` increases rightward and `y` downward. `page_sizes` gives the visible CropBox dimensions. Convert original PDF user-space coordinates with `x_crop = x - crop_left`, `y_crop = crop_top - y`. The agent writes each `prov` `bbox` in points of its page of the window file: `l`, `t`, `r`, `b` and `coord_origin` (`TOPLEFT` or `BOTTOMLEFT`, `BoundingBox` of docling-core; `TOPLEFT` when the key is absent). The window file holds the pages of the PDF unchanged, so the code converts no `bbox`. The inputs hold no path of the original PDF. The code passes no extracted text to the agent. No task file and no group file exists.
6. **Output file name.** `OUT/pdf/<id>/<sequence>-<start_page>-<attempt>.json`. When the sequence already used that name, the name gets the suffix `-2`, `-3`, and so on. Every accepted continuation keeps its own output path and file; a later same-page window gets another suffix.
7. **Window file.** The code copies the pages `start_page` to `end_page` of the PDF, unchanged, into one PDF file with `PdfDocument.import_pages` of pypdfium2 (`open_windows`, `cut_window`). The folder of the window files is `OUT/pdf/<id>/windows/`. The code removes the folder when it is empty and keeps no copy of a window file. The file name is the page range with 6 digits per page number, `_`, then the file name of the PDF (key `file` of the manifest entry): `000001_OC-S026.pdf` for page 1, `000021-000025_OC-S026.pdf` for pages 21 to 25. The code cuts a window file once: a later build run keeps a window file that exists.
8. **Content check of the cut.** After each cut, the code compares each page of the window file with its page of the PDF (`window_differences`). docling-parse reads both files, as a reader independent of PDFium: the text lines and the image count of each page. A difference fails the cut. The code gives no window file to an agent, records each page with a difference as a failed page with the defect, and starts the next window of the sequence at the page after the window, with no cursor. For an attempt-2 window, the start page of the failed attempt-1 window also fails. The code runs no second cut of the window.
9. **Page numbers.** Each page number that the agent reads or writes counts in the window file, from 1: the page of the start cursor `start`, `page_no` of each `prov`, the page of `end`, `empty_pages` and the page of each `not_found` point. The code converts each of them to the page of the PDF by adding `start_page - 1`, before the check of the pages, the stitch and the assembly. The agent does no page arithmetic.
10. **Deletion.** The code deletes the window file after it accepts or fails the output of the window (`record_result`).
11. **State files.** `OUT/pdf/<id>/progress.json` holds for each sequence the next window start, the accepted windows with their end cursor, the failed pages with their defects, the output files that the code read and the end of the sequence.

## Agent output format

```json
{"producer": "MODEL_ID", "source_id": "ID", "sequence": 1, "start_page": 1, "end_page": 4,
 "start": null, "end": {"page": 3, "text": "Last sentence of the agent."}, "sequence_end": false,
 "texts": [], "tables": [], "pictures": [], "empty_pages": [2], "not_found": [{"page": 3, "description": "..."}]}
```

- `producer`: the model ID of the agent.
- `source_id`, `sequence`, `start_page`, `end_page`: the values of the window.
- `start`: the start cursor of the window, unchanged, or `null` when the window has no start cursor.
- Page numbers: each page number of the output counts in the window file (section "Plan and windows", rule "Page numbers").
- `end`: the end cursor.
- `sequence_end`: `true` when the agent reached the end of the last page of the sequence, else `false`.
- `texts`, `tables`, `pictures`: `TextItem`, `TableItem` and `PictureItem` JSON in reading order. Each item has at least one `prov`. The code sets `self_ref` of each item to its position in its list (`#/texts/0`, `#/tables/0`, `#/pictures/0`). A caption (`{"$ref": "#/texts/N"}`) names an item of `texts` of the same file.
- `empty_pages`: the pages of the window without content.
- `not_found`: each point where the agent could not find the content: `page` and `description`.

## Code check of an agent output

The code checks each output file with `check_output`. A defect makes the window fail.

1. **Schema.** The file holds each key of the format. `source_id`, `sequence`, `start_page` and `end_page` equal the values of the window. `sequence_end` is a boolean. Each item validates with the docling_core pydantic model of its kind.
2. **Continuity.** `start` repeats the start cursor of the window unchanged. The code then converts the page numbers to the pages of the PDF. The page of the end cursor lies inside the window, on or after the page of the start cursor. The text of the end cursor equals the end of the text of the last item of `texts`, after whitespace normalization. The end cursor differs from the start cursor. An output with `sequence_end: true` fails when the last page of the sequence lies outside the window.
3. **Coverage.** Each page from the start page to the page of the end cursor has at least one item or is listed in `empty_pages`. With `sequence_end: true`, the range runs to the last page of the window.
4. **Stop point.** With `sequence_end: false`, no `prov` lies on a page after the page of the end cursor. No table and no picture comes after the last item of `texts` in the reading order of the assembly (`ordered_items`, with the page heights of `page_sizes` of the window). The next window starts at the end cursor and extracts these items, so the code rejects them in the earlier output.

## Failure and retry

1. **Retry.** A failed window gets ONE retry with a changed window from the same point: one page fewer, when the window has 2 or more pages. Else one page earlier as a pre-page and with the same cursor, when the sequence holds the page before the window. In a pre-page retry with a cursor, the window file starts one page before the page of the cursor, and the output starts at the cursor.
2. **Failed page.** When the retry fails too, or when no changed window exists, the code marks only the first page of the window as failed, with the defects. The next window starts at the page after that page, with no cursor.
3. **No loop.** The code runs no other rerun.

## Recovery

After all sequences of one PDF end, the build step `pdf-stitch` runs `stitch`:

1. **Text of the failed pages.** The code extracts the full text of each failed page with `PdfTextPage.get_text_range()` of pypdfium2, for the recovery only. No extraction agent receives this text.
2. **Code stitch.** Where two outputs overlap (a pre-page retry with no cursor), the code drops each item of the later output on the overlap pages whose page, kind and normalized text equal an item of the earlier output. The code records an overlap as unresolved in two cases. Case 1: both outputs hold items on the overlap pages, and no item of the later output matches. Case 2: a text item of the later output without a match comes before a matched text item. The order rule of case 2 applies only to items of `texts`. `OUT/pdf/<id>/stitch.json` holds the outputs, the dropped items, the overlaps and the failed pages with their text. `stitch.json` is code state: it holds the path of the original PDF, and no agent receives it.
3. **Recovery agent.** Only a PDF with failed pages or unresolved overlaps gets ONE recovery agent. The agent receives the values of `build-state.json` `next.inputs.recoveries`: `outputs` (one entry per gap or unresolved overlap), `dropped`, `overlaps`, `failed_pages` (the code text of the failed pages), the output path `output` (`OUT/pdf/<id>/recovery.json`) and the prompt file `prompt` (`skills/knowledge-curation/agents/pdf-recovery.md`). The input holds no path of the original PDF and no path of `stitch.json`.
4. **Recovery window files and copies.** At the recovery step no window file of the extraction exists. The code cuts one recovery window file per gap or overlap (`open_recovery`), with the same cut, name rule and content check: the pages of the gap, the page before and the page after, inside the PDF. Each entry of `outputs` holds `window_file`, `start_page` and `end_page` of the window file (pages of the original PDF), `window_pages` (the pages of the gap, counted in the window file), `page_sizes` (`[width, height]` in PDF points of each page of the window file, as in the window record) and `before` and `after`. `before` and `after` hold the path of a copy of the output before and after the gap, or `null`. `open_recovery` writes each copy next to the window file, with the name of the window file without `.pdf`, then the number of the entry in `outputs` (from 1), then `.before.json` or `.after.json` (`window_copy`). Two entries with the same window file get two copies: `000004-000006_p.1.before.json` and `000004-000006_p.2.before.json`. A copy holds `source_id`, `producer`, `window_file` (the file name), `start`, `end`, `texts`, `tables`, `pictures` and `empty_pages`. It holds the items with at least one `prov` on the pages of the window file, and of each item only the `prov` entries on these pages. Each page number of a copy counts in the window file, from 1. A cursor outside the window file becomes `null`. Each reference of an item (`{"$ref": "#/texts/N"}` or `{"cref": "#/texts/N"}`) names the position of its target item in the copy and keeps its key; a reference to an item outside the copy goes away. The agent does no page arithmetic. `dropped` holds `{copy path: {kind: [index in the copy]}}`: the items of each copy that the code stitch dropped. `overlaps` holds each overlap of the code stitch on the pages of a window file whose `before` or `after` output has a copy for that window file: `window_file`, `before` and `after` (copy paths, or `null`), `pages` (counted in the window file), `dropped` (count) and `resolved`. After a failed cut, `window_file` is `null` and `cut_defects` holds the defects; the key `recovery_cuts` of `progress.json` records the failed cut, and the code cuts that window file no second time.
5. **Recovery output.** `{"producer", "source_id", "texts", "tables", "pictures", "not_found"}`. The items hold, for each page that the output names, all the items of that page. `not_found` lists each point where the agent could not find the content. Each item names its window file in the meta key `pdf__window_file`, and each `not_found` point in the key `window_file` (the path or the file name). Each page number counts in that window file. The code converts each page number with the `start_page` of that window file and removes the two keys (`recovery_to_original`).
6. **Recovery check.** The code checks the recovery output once (`check_recovery`): the keys, `source_id`, `producer`, the items, the window file of each item and each `not_found` point, and each page number inside its window file. Then the code deletes the recovery window files and the copies. No retry of the recovery agent exists. A recovery output with a defect keeps the code stitch, and the gaps go into the manifest.

## Assembly

The build step `pdf-assemble` runs `assemble` for each PDF. After a rerun from a step before `pdf` (section "Adding a source to a build"), the step runs `assemble` only for each PDF whose manifest entry holds no `docling` value:

1. The code joins the accepted outputs in physical-page order and acceptance order within a sequence, without the items that the stitch dropped. A continuation cursor keeps consecutive same-page outputs in their accepted order. For each gap page (a failed page or a page of an unresolved overlap) that a valid recovery output holds, the recovery items replace the items of the outputs. Another page keeps its accepted items: `pdf_gaps.outside_gap` names each recovery item that covers no gap page. An item that covers a gap page and another page enters the document, and `pdf_gaps.shared_pages` names it, because a text of these pages can occur two times.
2. The DoclingDocument holds the body tree, `texts`, `tables`, `pictures`, `pages` with the page sizes of the metadata step and `origin` with the hash of the PDF file. The item meta key `pdf__producer` holds the producer of each item.
3. The code validates the document with `DoclingDocument.model_validate`, writes `OUT/docling/<id>.json` and writes its SHA-256 into `manifest.json` (key `docling_sha256`).
4. The manifest key `pdf_gaps` and the record of the build step `pdf-assemble` hold the failed pages without a recovery item, the `not_found` points and the unresolved overlaps without a recovery item.

## Adding a source to a build

A person adds a source to a built knowledge base with the command option `--rerun extract` of `kb/build.py`. The run keeps the finished work of each earlier source. Rules:


1. **Command**

   First, `kb/acquire.py` writes a new line of the source into the same `--source-list` file. Second, the person runs the same command of `kb/build.py` with `--rerun extract`.


2. **Work that the run keeps**

   - The DoclingDocument file or the row file of each unchanged source (keep rule of `kb/extract.py extract`). The record of the build step `extract` holds the manifest keys `extracted` and `kept`.
   - The PDF windows and the agent outputs of each PDF. The step `pdf` opens no window of a finished PDF.
   - The assembly of each assembled PDF. When the named step of the newest rerun lies before the step `pdf` (`init`, `extract`, `plan` or `seed`), the steps `pdf-stitch` and `pdf-assemble` work only on each PDF whose manifest entry holds no `docling` value. The record of `pdf-assemble` holds the `pdf_gaps` of each PDF: the result of `assemble` for an assembled PDF, and the manifest key `pdf_gaps` for a kept PDF.
   - Each record of the database.
   - The import of each structured source with an unchanged digest. The key `imported` of `OUT/build-state.json` holds `{source id: digest}`: the `source_sha256`, and for a source with a map file `SOURCE_SHA256 map MAP_SHA256`. The record of the step `import` is `{"files": [imported ids], "kept": [ids without a new import]}`.
   - Each map file `kb/NAME/maps/ID.csvw.json` of the KB folder.


3. **Steps that run again on each source**

   The steps `plan`, `seed`, `spans`, `load` and `verify-extraction` run again. They are code steps that keep each existing row and each existing file content. The step `seed` accepts a `kb_domain` row whose chain of `parent_domain_id` ends at the row of `--domain` (a sub-domain).


4. **Agent steps**

   Each agent step waits one time again. The check lists of the agent steps come from the database, so an item that a record closed stays closed. Each entry of `next.inputs.documents` of the step `terms` holds `term_run` (false when the view `document_without_term_run` holds the document) and `recognition` (false when the view `document_without_recognition` holds the document). An entry with `term_run` true and `recognition` true needs no new term run, unless the items of the brief name its document. The prompt file `skills/knowledge-curation/agents/terms.md` holds this rule (open work of lane `instructions`).


5. **Repetition of finished work**

   - A move of `OUT/docling/ID.json` aside gives a new conversion of the source `ID`, or a new assembly of the PDF `ID`. A move of the row file `OUT/rows/ID.jsonl` aside gives a new read of the database or table source `ID`.
   - `kb/build.py --rerun pdf-assemble` assembles each PDF again.


6. **Another file under a stored source ID**

   - The step `load` of `kb/load_sources.py` compares the SHA-256 of the file with `src_edition_evidence.source_sha256` of the stored edition. A file with another SHA-256 and with other passages or another stated edition stays out in the modes `load` and `update`: the database keeps the rows of the stored edition and gets no row of the new file. Without a stored SHA-256, another stated edition with other passages has the same result. Another file with equal passages and an equal edition gives one entry of `notes`.
   - A passage ID with another text has the same result. The text states if the file is the same file, for example after a stated encoding: the database then keeps the earlier text. The other sources of the list load. The later build steps leave a refused source out.
   - The key `refused` of the result and one line of `OUT/errors.jsonl` (step `load`, record null) name both editions and both SHA-256 values. An entry with a new source ID gives the new file an edition of its own. Both editions then stay readable.
   - New passages of a stored edition without a stored SHA-256 load. The key `notes` of the result, one line of `OUT/errors.jsonl` and `src_edition_evidence.acquisition_json` state that the file of the earlier passages is unknown.
   - The key `not_stated` of the result names each source whose title, publisher or edition no input states. A new row holds `unknown`.
   - A value that the input does not state replaces no stored value, also in the mode `update`. The key `kept` of the result gives the stored title, publisher, edition or URL of each such source, for example `"kept": {"title": {"a": "First"}}`. The key `missing` says both in words. The mode `update` also keeps the stored publication type and, without `--domain-label` and without the key `domain_label` of `kb.json`, the stored label of the domain.

## PDF extraction by agents

Agents read the window files of the PDF and write DoclingDocument items. The coordinator chooses the count of agents that run at the same time, up to the value of `kb/build.py --max-ocr-agents N`.

Another program, library, model call, or the Docling models can replace the agent step, on one condition: the same output. The output is DoclingDocument items with the page and the position of each item and the identity of the producer.

Agents cost more time and money than other extraction programs.

## Models of the PDF agents

A prompt test on 2026-12-10 chose the prompt file of each PDF agent. The owner rule of 2026-12-11 sets the model size from the difficulty and the size of the task. Model sizes go from size 1 (smallest model) to size 4 (largest model). No agent uses a size 1 model. A size 2 model runs only simple mechanical tasks. A size 3 model runs every complex task. A size 4 model runs the tasks above the complex class: the tasks that a size 3 model cannot solve. The test ran 3 prompt variants of each agent with a size 1 model and a size 2 model. The test ran no variant with a size 3 model. The code check (`check_output`, `check_recovery`) and the text share scored each output. Text share of a window output: the share of the words of the pypdfium2 text of the pages from the start page to the page of the end cursor that occur in the text of the items of the same page. Text share of a recovery output: the same share on the failed pages.

1. **PDF window agent.** Prompt file `skills/knowledge-curation/agents/pdf.md` (variant 3), size 3 model (complex task). The test used two windows of 4 pages: pages 1 to 4 of one PDF, and pages 17 to 20 of another PDF with a paragraph and a table across a page break. The outputs of variants 1, 2 and 3 with the size 1 model and of variant 1 with the size 2 model passed the code check on both windows. On pages 17 to 20, the output of variant 3 with the size 2 model failed the stop point check: its last table lies after its end cursor, on page 20. The output of variant 2 with the size 2 model failed on pages 17 to 20 with page numbers outside the window. Mean text share of the passing pairs: 0.958 for each variant with the size 1 model, 0.955 for variant 1 with the size 2 model. On a tie, the test chose the size 1 model. The three variants with the size 1 model tie; `pdf.md` keeps variant 3.
2. **PDF recovery agent.** Prompt file `skills/knowledge-curation/agents/pdf-recovery.md`, size 3 model (complex task). The outputs of this prompt with the size 1 model and with the size 2 model passed the recovery check, with the same text share (0.960) and the same pages. On a tie, the test chose the size 1 model.
