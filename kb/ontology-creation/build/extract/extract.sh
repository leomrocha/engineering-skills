#!/bin/bash
# Text extracts of the PDF sources S024, S025, S026 and S030. See kb/ontology-creation/BUILD.md.
# Reads only SOURCE_DIR. Writes OUT_DIR/txt/*.txt and OUT_DIR/ocr/gf-NN.{pgm,txt}. OUT_DIR default: WORK_DIR.
# Tools: pdftotext and pdftoppm of Poppler, tesseract.
set -e
: "${SOURCE_DIR:?set SOURCE_DIR to the folder of the source files (kb/ontology-creation/BUILD.md)}"
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
WORK_DIR=${WORK_DIR:-$REPO/tmp/build-it3}
OUT_DIR=${OUT_DIR:-$WORK_DIR}
mkdir -p "$OUT_DIR/txt" "$OUT_DIR/ocr"
for pair in "S024 ontology101" "S025 methontology-1997" "S026 gruninger-fox-1995" "S030 bfo2-reference"; do
  set -- $pair
  pdftotext -enc UTF-8 "$SOURCE_DIR/OC-$1.pdf" "$OUT_DIR/txt/$2.txt"
  pdftotext -enc UTF-8 -layout "$SOURCE_DIR/OC-$1.pdf" "$OUT_DIR/txt/$2.layout.txt"
done
# S026 holds page images: OCR of each page at 300 dpi in gray, pages joined in page order.
pdftoppm -r 300 -gray "$SOURCE_DIR/OC-S026.pdf" "$OUT_DIR/ocr/gf"
for page in "$OUT_DIR"/ocr/gf-*.pgm; do
  tesseract "$page" "${page%.pgm}" 2>/dev/null
done
cat "$OUT_DIR"/ocr/gf-*.txt > "$OUT_DIR/txt/gruninger-fox-1995.ocr.txt"
