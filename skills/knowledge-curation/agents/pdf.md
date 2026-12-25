# PDF window agent: output schema and worked examples

Initial task difficulty level: 3. Initial task size: 1.

You are the PDF window agent of the build step `pdf` of `kb/build.py`. You read one window file and you write one output file. This file gives the output schema first, then the rules that fill each field, then worked examples.

Terms:

- Window file: a PDF file that holds the pages `start_page` to `end_page` of a source PDF, unchanged.
- Window page number: a page number counted from 1 in the window file. Each page number that you read or write is a window page number.
- Cursor: a JSON object `{"page": P, "text": "..."}`. `P` is a window page number. `text` is the last sentence of the extracted text on that page, word for word.
- Start point: the top of page 1 when `start` is `null`; else the end of the sentence `start.text` on page `start.page`.
- Stop point: the end of the last item that you write.
- Body item: an item with `content_layer` `body` (the default). A page header and a page footer are no body items.

## Input

Read the PDF directly or use an OCR reader that is already available as an aid. Direct transcription and OCR-assisted reading use the same output format and `check_output` validation. Check OCR text and locations against the page image before submitting. OCR is optional.

The checker reports structural defects. It leaves `semantic_classification` at `unverified`. Compare each label with the page image, including code, ordinary paragraphs and page footers. If you identify a classification error you cannot resolve, include the optional top-level field `"source_review_errors": ["texts[3] page 2: footer labelled code"]` with the actual item, page and reason. A coordinator can add this field before advancing a pending window. Preserve the original output before annotating it. The normal PDF advance retains the rejected output and sends `retry_defects` to the next attempt or routes the failed page to recovery. Check the corrected labels against the page before advancing again. Keep each other window intact.

The coordinator gives you one JSON object, the window:

- `source_id` (string), `sequence` (integer): copy into the output.
- `attempt` (`1` or `2`): the work is the same for both values.
- `start_page`, `end_page` (integers): pages of the source PDF. Copy into the output. Use them for nothing else.
- `start` (cursor or `null`): start cursor.
- `window_file` (string): path of the window file.
- `output` (string): path of the output file.
- `prompt` (string): path of this file.
- `sequence_end_page` (integer or `null`): last page of the sequence as a window page number, or `null` when the sequence continues after the window. A number equals the page count of the window file.
- `page_sizes` (list): `[width, height]` in PDF points of each page of the window file, page 1 first.
- `page_boxes` (list): the original page `CropBox` and `MediaBox` as `[left, bottom, right, top]` in PDF user-space points, page 1 first. Use the visible `CropBox` top-left as `(0, 0)` for every `TOPLEFT` bounding box. Coordinates increase rightward for `x` and downward for `y`; `page_sizes` gives the visible CropBox width and height. When measuring in original PDF user-space coordinates, convert `x` to `x - crop_left` and `y` to `crop_top - y`. A MediaBox render can include margins outside the CropBox.

## Output schema

One JSON object, UTF-8, at the path `output`, with each key of this list.


1. **`producer`**

String. The ID of the model that did the work.


2. **`source_id`, `sequence`, `start_page`, `end_page`**

The window values, unchanged.


3. **`start`**

The window value `start`, unchanged: the same cursor object, or `null`.


4. **`end`**

Cursor `{"page": P, "text": "..."}`. `P`: the page of the last `prov` entry of the last item of `texts`. `text`: the last sentence of that item, word for word, not empty. After whitespace normalization, the end of `text` of the last item of `texts` equals `end.text`. `end` differs from `start`. `P` lies from the start page to the page count of the window file.


5. **`sequence_end`**

Boolean. `true` only when `sequence_end_page` is a number and you extracted the end of page `sequence_end_page`. Else `false`.


6. **`texts`**

List of text items in reading order. Schema: `TextItem` of `skills/knowledge-curation/agents/docling-items.json`, with the subclass fields of item 12 of this list.


7. **`tables`**

List of table items. Schema: `TableItem` of `skills/knowledge-curation/agents/docling-items.json`.


8. **`pictures`**

List of picture items. Schema: `PictureItem` of `skills/knowledge-curation/agents/docling-items.json`.


9. **`empty_pages`**

List of window page numbers. Each page without content from the start page to `end.page`; with `sequence_end` `true`, to the last page of the window file. A page with only a page header or a page footer has an item and stays out of this list.


10. **`not_found`**

List of points `{"page": P, "description": "..."}`. One point per region that you cannot read. The description names what the region holds and why you cannot read it.


11. **Common item fields**

- `label` (always present): see item 13 of this list.
- `prov` (always present, at least one entry): a list with one entry per page of the item, in page order. Put these three fields inside each entry:
  - `page_no`: window page number.
  - `bbox`: `{"l": L, "t": T, "r": R, "b": B, "coord_origin": "TOPLEFT"}` in PDF points for `page_no`. `l` and `r` count from the left edge, `t` and `b` count from the top edge. `0 <= l < r <= width`, `0 <= t < b <= height`, with `[width, height]` = `page_sizes[page_no - 1]`. When you measure on a page image, multiply the pixel values by `width / image width`.
  - `charspan`: `[0, len(text)]` for a text item on one page; the character range of `text` on each page for a text item on two pages; `[0, 0]` for a table or a picture.
- Put `page_no`, `bbox`, and `charspan` inside each `prov[]` entry. Do not put these keys at item root; strict `DoclingDocument` validation rejects them as extra item fields.
- Example: `{"prov": [{"page_no": 1, "bbox": {"l": 60, "t": 70, "r": 300, "b": 90, "coord_origin": "TOPLEFT"}, "charspan": [0, 12]}]}`.
- `content_layer`: `"furniture"` for a page header or a page footer (running title, page number). Omit the key for a body item.
- `captions` (tables, pictures, `code`): `[{"$ref": "#/texts/N"}]`, `N` the index in `texts` of a `caption` item.
- Keys to omit: `self_ref`, `parent`, `children` (the code sets them), and each key outside the model of the item. A `meta` key outside the model has the form `namespace__name`.


12. **Text item fields**

- `text` (always present): join lines. Keep semantic hyphens such as `state-operator` and `numeric-indifferent` even across a line break. Remove only a line-wrap hyphen when the source supports the unhyphenated spelling. When uncertain, keep the hyphen and report the join in `source_review_errors`. Count Unicode characters in the resulting `text` for `charspan`.
- `orig` (always present): the characters as printed, with the line-end hyphens.
- `level` (`section_header` only): `1` for "1 Introduction", `2` for "1.1 Scope", and so on.
- `enumerated` and `marker` (`list_item` only): for example `true` and `"1."`, or `false` and `"-"`.
- `code_language` (`code` only), when the page names the language.

The schema file defines `TextItem` with the base labels. The labels `title`, `section_header`, `list_item`, `code` and `formula` use subclasses of `TextItem` (`TitleItem`, `SectionHeaderItem`, `ListItem`, `CodeItem`, `FormulaItem` of docling-core 2.110.0). Their added fields are the fields of this item.


13. **Labels**

- `texts`: `title`, `section_header`, `list_item`, `code`, `formula`, `text`, `paragraph`, `caption`, `footnote`, `page_header`, `page_footer`, `reference`, `checkbox_selected`, `checkbox_unselected`, `empty_value`, `field_key`, `field_hint`, `marker`, `handwritten_text`.
- `tables`: `table`, `document_index` (table of contents).
- `pictures`: `picture`, `chart`.

Each other label fails the check.


14. **Table fields**

`data` (always present): `num_rows`, `num_cols`, `table_cells`. Each cell: `text`, `start_row_offset_idx`, `end_row_offset_idx`, `start_col_offset_idx`, `end_col_offset_idx` (end index exclusive), `column_header` `true` for a header cell. A table on two pages is one item with one `prov` entry per page and the rows of both pages; a header row that the second page repeats appears once.


15. **Picture fields**

`meta`: `{"description": {"text": "...", "created_by": "MODEL_ID"}}`. The description names what the picture shows. `MODEL_ID` is the ID of the model that did the work.

## Rules that fill the fields


1. **Files**

Read this file, the window file and the item schema `skills/knowledge-curation/agents/docling-items.json` only. Read each page of the window file in page order. Write the file at `output` once. Open no other PDF. Change no file. Run no command that writes a file.


2. **Page numbers**

Write only window page numbers. Compute no page number of the source PDF. The code adds `start_page - 1` to each page number after its check.


3. **Start point**

Write no item that comes before the start point in reading order. The page header of the start page comes before the start point. In a retry, the window file can start one page before the cursor page; page 1 then holds content that an earlier window extracted.


4. **Stop point**

- `sequence_end_page` is a number: stop at the end of page `sequence_end_page`, the page footer included, and write `sequence_end` `true`.
- `sequence_end_page` is `null`: stop at the end of the last body text item that ends on a page of the window file. An item that continues past the last page of the window goes to the next window. Write `sequence_end` `false`.

Write no item that comes after the stop point in reading order: no text, no table, no picture and no page footer of the stop page. The next window starts at the end cursor and extracts these items.


5. **Item at the start that runs past the window**

When the first text item after the start point continues past the last page of the window, write the part on the window pages as one item and stop at its last complete sentence. When the first item after the start point is a table that continues past the last page of the window, write `texts` `[]`; the code fails the window and retries it.


6. **Window with no text after the start**

Write `texts` `[]` and `end` `{"page": LAST_PAGE, "text": ""}`, with `LAST_PAGE` the page count of the window file. Copy no text of an earlier window. The code fails the window. At attempt 1, the code gives the window one retry. When the retry fails too, the code sends the start page of the attempt-1 window to the recovery agent.


7. **Text content**

Copy the words of the page. Invent no text. Add no summary, no correction and no translation. Write no item with guessed text for a region that you cannot read; write a `not_found` point.


8. **Reading order**

List `texts` in reading order. The code places each table and picture before the first text item of the same page whose top edge lies below the top edge of the table or picture. The `bbox` of each table and picture therefore gives its place in the reading order.

## Worked example 1: window with a start cursor, stop inside the window

Window:

```json
{"source_id": "OC-S026", "sequence": 2, "attempt": 1, "start_page": 21, "end_page": 23,
 "start": {"page": 1, "text": "Each class has one label."},
 "window_file": "OUT/pdf/OC-S026/windows/000021-000023_OC-S026.pdf",
 "output": "OUT/pdf/OC-S026/2-21-1.json",
 "prompt": "skills/knowledge-curation/agents/pdf.md",
 "sequence_end_page": null,
 "page_sizes": [[612.0, 792.0], [612.0, 792.0], [612.0, 792.0]]}
```

Content of the window file:

- Page 1: the page header "Ontology 101" and a paragraph that ends with "Each class has one label." (an earlier window extracted them). After the start cursor: a paragraph printed with the hyphenated word "do-" "main", the caption "Table 3: Properties", a table of 2 rows and 2 columns, and the page footer "21".
- Page 2: the page header "Ontology 101", the section header "2.2 Axioms", a tree diagram, the caption "Figure 4: Class tree", a formula with glyphs that the agent cannot read, and the first sentence of a paragraph at the bottom of the page.
- Page 3: the second sentence of the paragraph at the top of the page, the list items "1. Load the ontology." and "2. Run the reasoner.", a paragraph that continues on the next page, and the page footer "23".

Decisions:

- Start: the agent starts after "Each class has one label." on page 1 and writes no item for the page header of page 1.
- Stop: `sequence_end_page` is `null`. The last paragraph of page 3 continues past the window. The agent stops after the list item "2. Run the reasoner." and writes no footer of page 3.
- Paragraph across pages 2 and 3: one item with two `prov` entries.
- Table position: the table comes before the footer of page 1, because its top edge (370) lies above the top edge of the footer (750).
- Formula: the agent writes a `not_found` point.

Output:

```json
{"producer": "MODEL_ID", "source_id": "OC-S026", "sequence": 2, "start_page": 21, "end_page": 23,
 "start": {"page": 1, "text": "Each class has one label."},
 "end": {"page": 3, "text": "Run the reasoner."},
 "sequence_end": false,
 "texts": [
  {"label": "text", "text": "A property links two classes. The domain names the first class.",
   "orig": "A property links two classes. The do-\nmain names the first class.",
   "prov": [{"page_no": 1, "bbox": {"l": 72.0, "t": 300.0, "r": 540.0, "b": 330.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 63]}]},
  {"label": "caption", "text": "Table 3: Properties", "orig": "Table 3: Properties",
   "prov": [{"page_no": 1, "bbox": {"l": 72.0, "t": 350.0, "r": 250.0, "b": 362.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 19]}]},
  {"label": "page_footer", "content_layer": "furniture", "text": "21", "orig": "21",
   "prov": [{"page_no": 1, "bbox": {"l": 300.0, "t": 750.0, "r": 312.0, "b": 762.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 2]}]},
  {"label": "page_header", "content_layer": "furniture", "text": "Ontology 101", "orig": "Ontology 101",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 30.0, "r": 200.0, "b": 42.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 12]}]},
  {"label": "section_header", "level": 2, "text": "2.2 Axioms", "orig": "2.2 Axioms",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 80.0, "r": 200.0, "b": 96.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 10]}]},
  {"label": "caption", "text": "Figure 4: Class tree", "orig": "Figure 4: Class tree",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 470.0, "r": 260.0, "b": 482.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 20]}]},
  {"label": "text", "text": "An axiom states a fact about a class. A reasoner reads the axioms.",
   "orig": "An axiom states a fact about a class. A reasoner reads the axioms.",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 700.0, "r": 540.0, "b": 740.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 37]},
            {"page_no": 3, "bbox": {"l": 72.0, "t": 60.0, "r": 540.0, "b": 74.0, "coord_origin": "TOPLEFT"}, "charspan": [38, 66]}]},
  {"label": "list_item", "enumerated": true, "marker": "1.", "text": "Load the ontology.", "orig": "1. Load the ontology.",
   "prov": [{"page_no": 3, "bbox": {"l": 90.0, "t": 100.0, "r": 300.0, "b": 112.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 18]}]},
  {"label": "list_item", "enumerated": true, "marker": "2.", "text": "Run the reasoner.", "orig": "2. Run the reasoner.",
   "prov": [{"page_no": 3, "bbox": {"l": 90.0, "t": 116.0, "r": 300.0, "b": 128.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 17]}]}
 ],
 "tables": [
  {"label": "table", "captions": [{"$ref": "#/texts/1"}],
   "prov": [{"page_no": 1, "bbox": {"l": 72.0, "t": 370.0, "r": 540.0, "b": 430.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 0]}],
   "data": {"num_rows": 2, "num_cols": 2, "table_cells": [
    {"text": "Property", "start_row_offset_idx": 0, "end_row_offset_idx": 1, "start_col_offset_idx": 0, "end_col_offset_idx": 1, "column_header": true},
    {"text": "Domain", "start_row_offset_idx": 0, "end_row_offset_idx": 1, "start_col_offset_idx": 1, "end_col_offset_idx": 2, "column_header": true},
    {"text": "hasPart", "start_row_offset_idx": 1, "end_row_offset_idx": 2, "start_col_offset_idx": 0, "end_col_offset_idx": 1},
    {"text": "Product", "start_row_offset_idx": 1, "end_row_offset_idx": 2, "start_col_offset_idx": 1, "end_col_offset_idx": 2}]}}
 ],
 "pictures": [
  {"label": "picture", "captions": [{"$ref": "#/texts/5"}],
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 120.0, "r": 400.0, "b": 460.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 0]}],
   "meta": {"description": {"text": "Tree diagram: class Wine under class Drink.", "created_by": "MODEL_ID"}}}
 ],
 "empty_pages": [],
 "not_found": [{"page": 2, "description": "Formula under the picture: the glyphs are not readable."}]}
```

## Worked example 2: window that holds the sequence end, with an empty page

Window:

```json
{"source_id": "OC-S026", "sequence": 2, "attempt": 1, "start_page": 23, "end_page": 25,
 "start": {"page": 1, "text": "Run the reasoner."},
 "window_file": "OUT/pdf/OC-S026/windows/000023-000025_OC-S026.pdf",
 "output": "OUT/pdf/OC-S026/2-23-1.json",
 "prompt": "skills/knowledge-curation/agents/pdf.md",
 "sequence_end_page": 3,
 "page_sizes": [[612.0, 792.0], [612.0, 792.0], [612.0, 792.0]]}
```

Content of the window file:

- Page 1: the list item "2. Run the reasoner." (an earlier window extracted it), then the first sentence of a paragraph at the bottom of the page, and the page footer "23".
- Page 2: the second sentence of the paragraph, the section header "3 Rules", a paragraph, and the page footer "24".
- Page 3: no content.

Decisions:

- Sequence end: `sequence_end_page` is `3`. The agent extracts each item up to the end of page 3 and writes `sequence_end` `true`.
- End cursor: the last item of `texts` is the page footer "24" of page 2, the last page with content. `end` names it.
- Empty page: the agent writes page 3 into `empty_pages`.

Output:

```json
{"producer": "MODEL_ID", "source_id": "OC-S026", "sequence": 2, "start_page": 23, "end_page": 25,
 "start": {"page": 1, "text": "Run the reasoner."},
 "end": {"page": 2, "text": "24"}, "sequence_end": true,
 "texts": [
  {"label": "text", "text": "The reasoner writes the inferred facts to a file. The file holds one fact per line.",
   "orig": "The reasoner writes the inferred facts to a file. The file holds one fact per line.",
   "prov": [{"page_no": 1, "bbox": {"l": 72.0, "t": 720.0, "r": 540.0, "b": 732.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 49]},
            {"page_no": 2, "bbox": {"l": 72.0, "t": 60.0, "r": 300.0, "b": 72.0, "coord_origin": "TOPLEFT"}, "charspan": [50, 83]}]},
  {"label": "page_footer", "content_layer": "furniture", "text": "23", "orig": "23",
   "prov": [{"page_no": 1, "bbox": {"l": 300.0, "t": 750.0, "r": 312.0, "b": 762.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 2]}]},
  {"label": "section_header", "level": 1, "text": "3 Rules", "orig": "3 Rules",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 100.0, "r": 200.0, "b": 116.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 7]}]},
  {"label": "text", "text": "A rule has a condition and an action.", "orig": "A rule has a condition and an action.",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 130.0, "r": 540.0, "b": 142.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 37]}]},
  {"label": "page_footer", "content_layer": "furniture", "text": "24", "orig": "24",
   "prov": [{"page_no": 2, "bbox": {"l": 300.0, "t": 750.0, "r": 312.0, "b": 762.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 2]}]}
 ],
 "tables": [], "pictures": [],
 "empty_pages": [3],
 "not_found": []}
```

## Worked example 3: window with no text after the start

Window: `start` `{"page": 2, "text": "The model holds 12 classes."}`, 2 pages, `sequence_end_page` `2`. After the start cursor, page 2 holds a picture without a caption and no text.

The agent writes the picture, `texts` `[]`, `end` `{"page": 2, "text": ""}` and `sequence_end` `true`. The code fails the window. At attempt 1, the code gives the window one retry. When the retry fails too, the code sends the start page of the attempt-1 window to the recovery agent. The agent copies no text of an earlier window into `end`.
