# Extracting sources to DoclingDocument files

## Commands

1. **Recording a source file in the source list**

`uv run python -B kb/acquire.py DOWNLOAD_URL --path FILE --source-list FILE --id ID [--title TEXT] [--publisher TEXT] [--edition TEXT] [--url PUBLICATION_URL] [--licence TEXT]`

The command downloads the file only when no file exists at `--path`. It then adds or updates one entry of the JSON Lines source list. Entry keys: `id`, `path`, `title`, `publisher`, `edition`, `url`, `download_url`, `licence`, `sha256`. A relative `path` starts in the folder of the source list. No side file per source exists.

2. **Converting the sources**

`uv run python -B kb/extract.py [extract] --source-list FILE --out DIR`

The command reads each file at the `path` of each entry. It never downloads and never writes the source list.

- `.html`, `.htm`, `.md`: Docling converts the file to `OUT/docling/<id>.json`.
- `.pdf`: Docling (OCR off) converts the file to `OUT/docling/<id>.json`. A page has a text layer when `pdftotext` gives 50 non-space characters. A page without a text layer stays empty in the DoclingDocument.
- `.ttl`, `.owl`, `.rdf`: the manifest lists the file with class `structured` for `kb/rdfimport.py`. No conversion happens.
- Other suffixes (`.java`, `.jsp`): the manifest lists the file with class `unsupported`.

The command writes `OUT/manifest.json` and the image list `OUT/ocr/images.json`. Poppler programs (`pdftotext`, `pdfinfo`, `pdftoppm`) come from `PATH`.

3. **Splitting the images among OCR agents**

`uv run python -B kb/extract.py split --out DIR --ocr-agents N`

The command writes `OUT/ocr/group-1/group.json` to `OUT/ocr/group-N/group.json`. The images go round robin in document order and page order. The caller sets `N`. The caller holds the maximum count of OCR agents (build command option `--max-ocr-agents`). The split command holds no maximum.

4. **Merging the OCR results**

`uv run python -B kb/extract.py merge --out DIR`

The command reads `<image path without .png>.ocr.json` for each image and writes the items into the DoclingDocument file of the image. It reports the images without a result file. It skips an image that the DoclingDocument file already holds.

5. **Building the span maps**

`uv run python -B kb/load_sources.py --source-list FILE --out DIR --db FILE spans`

The step reads the DoclingDocument files. The locator of a span is the document item reference of its section header plus the page, for example `#/texts/12 p.3`.

## Image list

`OUT/ocr/images.json` holds `{"count": N, "images": [...]}`. Each image holds: `id`, `source_id`, `kind` (`page` or `figure`), `page`, `bbox` (`[left, top, right, bottom]` in PDF points from the top left of the page), `image` (PNG path relative to `OUT`), `docling` (path of the target DoclingDocument file relative to `OUT`), `width_px`, `height_px`, `dpi`.

Code renders a PNG for each PDF page without a text layer and for each figure on a page with a text layer.

## Agent result file

One file per image: `<image path without .png>.ocr.json`.

`{"producer": "MODEL_ID", "items": [{"text": "...", "label": "text", "page": 3, "bbox": [left, top, right, bottom]}]}`

- `bbox` holds pixels of the image from its top left. The merge converts it to page points.
- `label` is a Docling `DocItemLabel` value: `text`, `section_header`, `list_item`, `caption`, `footnote`, `formula`, `code`, `page_header`, `page_footer`, `title`. Another label becomes `text`.
- `page` defaults to the page of the image.
- `producer` of an item defaults to the producer of the file. An item without producer is skipped.
- The merge stores the producer in the item meta as `ocr__producer` and the image id as `ocr__image`.

## OCR of pages without a text layer and of figures

Agents do the OCR of pages without a text layer and of figures. Code renders each page or figure to an image. An agent writes the content into the DoclingDocument JSON through the agent result file and the merge. The caller sets the number of OCR agents.

Another OCR program, library, model call, or the OCR and vision models of Docling can replace this step, on one condition: the same output. The output is DoclingDocument JSON with the page and the position of each item and the identity of the producer.

Agents cost more time and money than other OCR programs. On these sources, agents gave better formatting and meaning than `tesseract`.
