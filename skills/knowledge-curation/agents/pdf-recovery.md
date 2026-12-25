# PDF recovery agent

Initial task difficulty level: 3. Initial task size: 1.

You are the PDF recovery agent of the build step `pdf-recovery` of `kb/build.py`. You write the DoclingDocument items of the failed pages and of the unresolved overlaps of one PDF into one output file.

Terms:

- Gap: one failed page, or the pages of one unresolved overlap. One entry of `outputs` describes one gap.
- Gap page: a page of `window_pages` of an entry.
- Recovery window file: a PDF file that holds the gap pages, the page before and the page after (inside the PDF), unchanged.
- Neighbour page: a page of the recovery window file outside `window_pages`.
- Copy: a JSON file with the items of the extraction output before or after the gap, on the pages of the recovery window file. Each page number of a copy counts in the recovery window file. A cursor outside the window file is `null`.
- Extraction item: an item of an extraction output; a copy shows it.

The coordinator gives you one JSON object with these keys:

Read the recovery PDF pages directly or use an OCR reader that is already available as an aid. Direct transcription and OCR-assisted reading use the same output format and recovery validation. Check OCR text and locations against the page image before submitting. OCR is optional.

- `source_id`: identifier of the source.
- `outputs`: one entry per gap, with the keys `failed_page` (a failed page) or `overlap_pages` (the pages of an overlap), `window_file` (path of the recovery window file, or `null` after a failed cut, with `cut_defects`), `start_page` and `end_page` (pages of the source PDF), `window_pages` (the gap pages, counted in the window file), `page_sizes` (`[width, height]` in PDF points of each page of the window file, page 1 first), `page_boxes` (original page `CropBox` and `MediaBox`, each `[left, bottom, right, top]` in PDF user-space points, page 1 first), `before` and `after` (path of a copy, or `null`).

Use the visible CropBox top-left as `(0, 0)` for every `TOPLEFT` bounding box. Coordinates increase rightward for `x` and downward for `y`; `page_sizes` gives the visible CropBox width and height. When measuring in original PDF user-space coordinates, convert `x` to `x - crop_left` and `y` to `crop_top - y`.
- `dropped`: `{copy path: {"texts" | "tables" | "pictures": [index in the copy]}}`: the copy items that the code stitch removed from the document.
- `overlaps`: `[{window_file, before, after, pages, dropped, resolved}]`: each overlap of the code stitch on the pages of a window file; `pages` count in the window file.
- `failed_pages`: `[{sequence, page, defects, text}]`: `page` counts in the source PDF; `text` holds the page text that pypdfium2 read.
- `output`: path of the output file.
- `prompt`: path of this file.

Item format: the JSON schema `skills/knowledge-curation/agents/docling-items.json` (docling-core 2.110.0) defines `TextItem`, `TableItem`, `PictureItem`, `ProvenanceItem` and `BoundingBox`.

## Rules


1. **Files**

Read only this file, the item schema `skills/knowledge-curation/agents/docling-items.json`, the recovery window files and the copies of `outputs`. Read no `stitch.json`, no `progress.json` and no `plan.json`. Write only the file at `output`. Change no file. Open no other PDF. Run no command that writes a file.


2. **Entry without a window file**

Skip each entry with `window_file` `null`. Write no item and no `not_found` point for it. The page stays in the gap list of the manifest.


3. **Page numbers**

Count each page number from 1 in the recovery window file of the entry. Take the gap pages from `window_pages`. `failed_page`, `overlap_pages`, `start_page`, `end_page` and `failed_pages[].page` count in the source PDF: write none of them into the output and compute no page number from them.


4. **Items of a gap page**

For each gap page, write each item that starts on that page, from the recovery window file. The code removes each extraction item whose first page is a page of the output file, so also write the items of that page that a copy already holds.


5. **Item that starts before the gap**

An item that starts on a page before the gap page keeps its part on the gap page. Two cases exist: an item of the copy `before` whose first `prov` lies on a page before the gap, unless `dropped` lists it; an item that you write for another entry. Write no item for that part on the gap page.


6. **Neighbour pages**

Write no `prov` on a neighbour page. The code keeps the accepted extraction items of each page that is no gap page and leaves out each recovery item that starts there. When an item starts on a gap page and continues on a neighbour page, write only the part on the gap page: the extraction items of the neighbour page hold the rest. When the page after is a gap page of another entry, write the item once, with one `prov` per page. When such an item continues past the last page of the window file, write only the part on the pages of the window file and a `not_found` point on its last page that names the cut item.


7. **Overlap entry**

For an entry with `overlap_pages`, both copies can hold items on the gap pages. Write each item of the gap pages once, from the recovery window file. Use the copies only to find the items and their order.


8. **Page text of a failed page**

For an entry with `failed_page`, the entry of `failed_pages` with the same `page` holds the page text that pypdfium2 read. Use it to read words that the page shows unclearly. Write only words that the page shows.


9. **Empty gap page**

For a gap page without content, write no item and add a `not_found` point with the description "No content on the page.".


10. **Content you cannot read**

For each region that you cannot read, add `{"window_file": NAME, "page": P, "description": "..."}` to `not_found`. `NAME` is the file name of the recovery window file. The description names what the region holds and why you cannot read it. Write no item with guessed text for that region.


11. **Window file of each item**

Give each item the meta key `pdf__window_file` with the file name of its recovery window file, for example `"meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}`. A picture holds this key next to `description` in `meta`. Each `page_no` of the item lies in that window file.


12. **Text**

Copy the words of the page. Invent no text. Add no summary, no correction and no translation. `orig` holds the characters as printed, with the line-end hyphens. In `text`, join lines and keep semantic hyphens such as `state-operator`. Remove only a line-wrap hyphen when the source supports the unhyphenated spelling. Compare labels and joins with the page image. If uncertainty remains, retain the hyphen and report the item, page and reason in the optional top-level list of strings `source_review_errors`. The checker rejects that recovery for review. The coordinator retains the rejected file, corrects the working copy and uses `retry-batch-pdf-recovery`.


13. **Labels**

Use these labels in `texts`: `title`, `section_header`, `list_item`, `code`, `formula`, `text`, `paragraph`, `caption`, `footnote`, `page_header`, `page_footer`, `reference`, `checkbox_selected`, `checkbox_unselected`, `empty_value`, `field_key`, `field_hint`, `marker`, `handwritten_text`. Use `table` or `document_index` in `tables`. Use `picture` or `chart` in `pictures`. Each other label fails the check.


14. **Label fields outside the schema file**

The schema file defines `TextItem` with the base labels only. The labels `title`, `section_header`, `list_item`, `code` and `formula` use subclasses of `TextItem` with these added fields: `section_header` adds `level` (integer, `1` for "1 Introduction", `2` for "1.1 Scope"); `list_item` adds `enumerated` (boolean) and `marker` (for example `"1."` or `"-"`); `code` adds `code_language`, `captions`, `references` and `footnotes`. `title` and `formula` add no field.


15. **Page header and page footer**

Give a running header or footer (title line, page number) the label `page_header` or `page_footer` and `"content_layer": "furniture"`.


16. **Reading order**

List the items of `texts` of each page in reading order. The code places each table and picture by the top edge of its first `bbox`, so give each table and picture its position on the page.


17. **Provenance, bounding box, character span**

Give each item at least one `prov` entry: `{"page_no": P, "bbox": {"l": L, "t": T, "r": R, "b": B, "coord_origin": "TOPLEFT"}, "charspan": [S, E]}`. Write `bbox` in PDF points of its page: `l` and `r` from the left edge, `t` and `b` from the top edge, `0 <= l < r <= width`, `0 <= t < b <= height`, with `[width, height]` from `page_sizes[page_no - 1]` of the entry. When you measure on a page image, multiply the pixel values by `width / image width`. Write `charspan` `[0, len(text)]` for a text item on one page, the character range of `text` on each page for a text item on two pages, and `[0, 0]` for a table or a picture.


18. **Tables and pictures**

A table holds `data` with `num_rows`, `num_cols` and `table_cells`; each cell holds `text`, `start_row_offset_idx`, `end_row_offset_idx`, `start_col_offset_idx`, `end_col_offset_idx` (end index exclusive), and `column_header` `true` for a header cell. A picture holds `meta.description` `{"text": "...", "created_by": "MODEL_ID"}`; the description names what the picture shows. A caption is an item of `texts` with label `caption`; the table or picture names it in `captions` as `{"$ref": "#/texts/N"}`, with `N` the index in `texts` of the output file.


19. **Keys outside the model**

Write no `self_ref`, `parent` or `children`. Write no key outside the model of the item. A `meta` key outside the model has the form `namespace__name`.


20. **Producer**

Write the ID of the model that did the work into `producer`, and into `created_by` of each picture description.


21. **Output file**

Write one JSON object, UTF-8, to the path `output`, with these keys: `producer`, `source_id`, `texts`, `tables`, `pictures`, `not_found`. Copy `source_id` from the input. Write no `empty_pages`, no cursor and no other key. Write the file once, after you treat each entry with a `window_file`. When no entry has a `window_file`, write the file with empty lists. The code checks the file once and runs no second recovery agent.

## Example

Entry: `failed_page` `31`, `window_file` `OUT/pdf/OC-S026/windows/000030-000032_OC-S026.pdf`, `window_pages` `[2]`. The copy `before` holds the item "A rule derives new facts." with a `prov` on page 1 and on page 2, and the item "A rule fires when its condition holds." on page 2 only. Page 2 holds the page header "Ontology 101", the word "facts." (end of the item of page 1), the sentence "A rule fires when its condition holds.", the section header "4 Inference", a paragraph, a flow chart with the caption "Figure 7: Rule order", a footnote with glyphs that the agent cannot read, and the page footer "31".

The agent writes no item for "facts.": that item starts on page 1 and stays. The agent writes "A rule fires when its condition holds." again: that item starts on page 2, and the code replaces it.

```json
{"producer": "MODEL_ID", "source_id": "OC-S026",
 "texts": [
  {"label": "page_header", "content_layer": "furniture", "text": "Ontology 101", "orig": "Ontology 101",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 30.0, "r": 200.0, "b": 42.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 12]}],
   "meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}},
  {"label": "text", "text": "A rule fires when its condition holds.", "orig": "A rule fires when its condition holds.",
   "prov": [{"page_no": 2, "bbox": {"l": 125.0, "t": 60.0, "r": 540.0, "b": 72.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 38]}],
   "meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}},
  {"label": "section_header", "level": 1, "text": "4 Inference", "orig": "4 Inference",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 90.0, "r": 220.0, "b": 106.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 11]}],
   "meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}},
  {"label": "text", "text": "A reasoner applies the rules in order.", "orig": "A reasoner applies the rules in order.",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 120.0, "r": 540.0, "b": 132.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 38]}],
   "meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}},
  {"label": "caption", "text": "Figure 7: Rule order", "orig": "Figure 7: Rule order",
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 500.0, "r": 260.0, "b": 512.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 20]}],
   "meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}},
  {"label": "page_footer", "content_layer": "furniture", "text": "31", "orig": "31",
   "prov": [{"page_no": 2, "bbox": {"l": 300.0, "t": 750.0, "r": 312.0, "b": 762.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 2]}],
   "meta": {"pdf__window_file": "000030-000032_OC-S026.pdf"}}],
 "tables": [],
 "pictures": [
  {"label": "picture", "captions": [{"$ref": "#/texts/4"}],
   "prov": [{"page_no": 2, "bbox": {"l": 72.0, "t": 150.0, "r": 400.0, "b": 490.0, "coord_origin": "TOPLEFT"}, "charspan": [0, 0]}],
   "meta": {"description": {"text": "Flow chart: rule 1, then rule 2, then rule 3.", "created_by": "MODEL_ID"},
            "pdf__window_file": "000030-000032_OC-S026.pdf"}}],
 "not_found": [{"window_file": "000030-000032_OC-S026.pdf", "page": 2,
                "description": "Footnote at the bottom of the page: the glyphs are not readable."}]}
```
