# Cases of the suite evidence

The project authors wrote the texts in `documents.json`. The suite writes each PDF file from the positions in the file, so the known text, cells, figures and page numbers need no copy of a published document.

| Variant | What runs |
|---|---|
| `layout` | Baseline: `pdftotext -layout` |
| `layer` | Baseline: text layer of the PDF library |
| `pipeline` | `kb/pdf_pages.py` and `kb/page_columns.py`; `kb/figures.py` and `kb/find_duplicates.py` for their cases |
| `ocr` | `kb/ocr_pages.py`. The variant needs the local program `tesseract`. |

Not measured: scans with stains or rotation, tables over several pages, formulas from images, and languages with another script. The variant `ocr` reads one rendered page.
