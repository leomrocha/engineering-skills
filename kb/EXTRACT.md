# Extracting sources to DoclingDocument files

## Commands

1. **Recording a source file in the source list**

`uv run python -B kb/acquire.py DOWNLOAD_URL --path FILE --source-list FILE --id ID [--title TEXT] [--publisher TEXT] [--edition TEXT] [--url PUBLICATION_URL] [--licence TEXT]`

The command downloads the file only when no file exists at `--path`. It then adds or updates one entry of the JSON Lines source list. Entry keys: `id`, `path`, `title`, `publisher`, `edition`, `url`, `download_url`, `licence`, `sha256`. A relative `path` starts in the folder of the source list. No side file per source exists.

2. **Converting the sources**

`uv run python -B kb/extract.py [extract] --source-list FILE --out DIR`

The command reads each file at the `path` of each entry. It never downloads and never writes the source list.

- `.html`, `.htm`, `.md`: Docling converts the file to `OUT/docling/<id>.json`.
- `.pdf`: no conversion. The metadata step writes the metadata of the PDF into the manifest entry (key `pdf`). Agents read the PDF file (section "Plan and windows"). The assembly writes `OUT/docling/<id>.json`.
- `.ttl`, `.owl`, `.rdf`: the manifest lists the file with class `structured` for `kb/rdfimport.py`. No conversion happens.
- Other suffixes (`.java`, `.jsp`): the manifest lists the file with class `unsupported`.

The command writes `OUT/manifest.json`.

3. **Planning the PDF sequences**

`uv run python -B kb/extract.py plan --out DIR [--short-pdf-pages N]`

The command writes `OUT/pdf/<id>/plan.json` for each PDF of the manifest: `source_id`, `pdf` (path of the PDF file), `pages`, `short_pdf_pages` and `sequences` (`sequence`, `first_page`, `last_page`). `N` defaults to 4. `plan.json` is code state. It is no task file for an agent.

4. **Building the span maps**

`uv run python -B kb/load_sources.py --source-list FILE --out DIR --db FILE spans`

The step reads the DoclingDocument files. The locator of a span is the document item reference of its section header plus the page, for example `#/texts/12 p.3`.

## Output format

`DoclingDocument` (`docling_core.types.doc.DoclingDocument`, docling-core 2.110.0) is the output format of every extraction, for each source type. Text, tables and pictures of a PDF go into this format:

- `TextItem`: `label`, `text`, `orig`, `prov`. The labels `title`, `section_header`, `list_item`, `code` and `formula` use the subclasses `TitleItem`, `SectionHeaderItem`, `ListItem`, `CodeItem` and `FormulaItem` of `TextItem`.
- `TableItem`: `data` with `table_cells`, `num_rows` and `num_cols`; `captions`.
- `PictureItem`: `prov`, `captions` and `meta` with the description (`meta.description.text`). A `PictureItem` has no image file: its `prov` (`page_no`, `bbox`) locates the picture in the PDF.
- `ProvenanceItem` (one item of `prov`): `page_no`, `bbox`, `charspan`.

## Metadata step

Before any conversion, `kb/extract.py extract` writes for each PDF the key `pdf` of its manifest entry:

- `path`: the absolute path of the PDF file.
- `bytes`: the size of the file in bytes.
- `pages`: the page count.
- `page_sizes`: `[width, height]` in points for each page, page 1 first (`PdfDocument.get_page_size()` of pypdfium2).
- `outline`: the bookmarks `[{"title", "level", "page"}]` from `PdfDocument.get_toc()` of pypdfium2. `level` 1 is the top level. `page` is `null` when a bookmark has no page.
- `info`: the document information from `PdfDocument.get_metadata_dict()` of pypdfium2, with the keys `Title`, `Author`, `Subject`, `Keywords`, `Creator`, `Producer`, `CreationDate` and `ModDate`. An absent value is an empty string. The dates keep the PDF form `D:YYYYMMDDHHmmSS`.

The step extracts no text.

## Plan and windows

1. **Short PDF.** A PDF with at most `N` pages (`--short-pdf-pages N`, default 4) goes to one agent for the whole PDF: one window from page 1 to the last page.
2. **Long PDF.** The top-level chapters are the outline entries of the lowest level number that carry a page. Each chapter is one sequence, from its first page to the page before the next chapter. The pages before the first chapter form one sequence. A PDF without an outline is one sequence. The sequences run in parallel. The windows of one sequence run one after another.
3. **Window.** A window is a page range for one agent. It holds at most `N` pages. The first window of a sequence starts at the first page of the sequence with no cursor. The agent reads the PDF file from the start point, decides where it stops inside the window and returns its items and its end cursor. The next window of the sequence starts at the page of the end cursor, with that cursor. The sequence ends when a window reaches the last page of the sequence and its end cursor lies on that page.
4. **Cursor.** A cursor is `{"page": P, "text": "..."}`: the page where the agent stopped and the last sentence that it extracted, word for word.
5. **Agent inputs.** The coordinator gives each agent the values of one window of `build-state.json` `next.inputs.windows`: `pdf` (path of the PDF file), `first_page`, `last_page`, `start` (the start cursor or `null`), `output` (path of the output file) and `prompt` (`skills/knowledge-curation/agents/pdf.md`). The code passes no extracted text to the agent. No task file and no group file exists.
6. **Output file name.** `OUT/pdf/<id>/<sequence>-<first_page>-<attempt>.json`. When the sequence already used that name, the name gets the suffix `-2`, `-3`, and so on.
7. **State files.** `OUT/pdf/<id>/progress.json` holds for each sequence the next window start, the accepted windows with their end cursor, the failed pages with their defects, the output files that the code read and the end of the sequence.

## Agent output format

```json
{"producer": "MODEL_ID", "source_id": "ID", "sequence": 1, "first_page": 1, "last_page": 4,
 "start": null, "end": {"page": 3, "text": "Last sentence of the agent."},
 "texts": [], "tables": [], "pictures": [], "empty_pages": [2], "not_found": [{"page": 3, "description": "..."}]}
```

- `producer`: the model ID of the agent.
- `source_id`, `sequence`, `first_page`, `last_page`: the values of the window.
- `start`: the start cursor of the window, unchanged, or `null` when the window has no start cursor.
- `end`: the end cursor.
- `texts`, `tables`, `pictures`: `TextItem`, `TableItem` and `PictureItem` JSON in reading order. Each item has at least one `prov`. The code sets `self_ref` of each item to its position in its list (`#/texts/0`, `#/tables/0`, `#/pictures/0`). A caption (`{"$ref": "#/texts/N"}`) names an item of `texts` of the same file.
- `empty_pages`: the pages of the window without content.
- `not_found`: each point where the agent could not find the content: `page` and `description`.

## Code check of an agent output

The code checks each output file with `check_output`. A defect makes the window fail.

1. **Schema.** The file holds each key of the format. `source_id`, `sequence`, `first_page` and `last_page` equal the values of the window. Each item validates with the docling_core pydantic model of its kind.
2. **Continuity.** `start` repeats the start cursor of the window unchanged. The page of the end cursor lies inside the window. The text of the end cursor equals the end of the text of the last item of `texts`, after whitespace normalization. The end cursor differs from the start cursor.
3. **Coverage.** Each page from the start page to the page of the end cursor has at least one item or is listed in `empty_pages`.

## Failure and retry

1. **Retry.** A failed window gets ONE retry with a changed window from the same point: one page fewer, when the window has 2 or more pages. Else one page earlier as a pre-page and with no cursor, when the sequence holds the page before the window.
2. **Failed page.** When the retry fails too, or when no changed window exists, the code marks only the first page of the window as failed, with the defects. The next window starts at the page after that page, with no cursor.
3. **No loop.** The code runs no other rerun.

## Recovery

After all sequences of one PDF end, the build step `pdf-stitch` runs `stitch`:

1. **Text of the failed pages.** The code extracts the full text of each failed page with `PdfTextPage.get_text_range()` of pypdfium2, for the recovery only. No extraction agent receives this text.
2. **Code stitch.** Where two outputs overlap (a pre-page retry), the code drops each item of the later output on the overlap pages whose page, kind and normalized text equal an item of the earlier output. The code records an overlap as unresolved in two cases. Case 1: both outputs hold items on the overlap pages, and no item of the later output matches. Case 2: a text item of the later output without a match comes before a matched text item. The order rule of case 2 applies only to items of `texts`. `OUT/pdf/<id>/stitch.json` holds the outputs, the dropped items, the overlaps and the failed pages with their text.
3. **Recovery agent.** Only a PDF with failed pages or unresolved overlaps gets ONE recovery agent. The agent receives the values of `build-state.json` `next.inputs.recoveries`: the outputs on both sides of each gap or overlap, the code text of the failed pages, the code stitch (`stitch.json`), the output path `OUT/pdf/<id>/recovery.json` and the prompt file `skills/knowledge-curation/agents/pdf-recovery.md`.
4. **Recovery output.** `{"producer", "source_id", "texts", "tables", "pictures", "not_found"}`. The items hold, for each page that the output names, all the items of that page. `not_found` lists each point where the agent could not find the content.
5. **Recovery check.** The code checks the recovery output once (`check_recovery`): the keys, `source_id`, `producer` and the items. No retry of the recovery agent exists. A recovery output with a defect keeps the code stitch, and the gaps go into the manifest.

## Assembly

The build step `pdf-assemble` runs `assemble` for each PDF:

1. The code joins the accepted outputs in page order, without the items that the stitch dropped. For each page that a valid recovery output holds, the recovery items replace the items of the outputs.
2. The DoclingDocument holds the body tree, `texts`, `tables`, `pictures`, `pages` with the page sizes of the metadata step and `origin` with the hash of the PDF file. The item meta key `pdf__producer` holds the producer of each item.
3. The code validates the document with `DoclingDocument.model_validate`, writes `OUT/docling/<id>.json` and writes its SHA-256 into `manifest.json` (key `docling_sha256`).
4. The manifest key `pdf_gaps` and the record of the build step `pdf-assemble` hold the failed pages without a recovery item, the `not_found` points and the unresolved overlaps without a recovery item.

## PDF extraction by agents

Agents read the PDF file and write DoclingDocument items. The coordinator chooses the count of agents that run at the same time, up to the value of `kb/build.py --max-ocr-agents N`.

Another program, library, model call, or the Docling models can replace the agent step, on one condition: the same output. The output is DoclingDocument items with the page and the position of each item and the identity of the producer.

Agents cost more time and money than other extraction programs.
