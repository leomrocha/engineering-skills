"""Extraction of the sources of a source list to DoclingDocument files, row files, PDF metadata and the PDF
extraction state. Docling reads text documents, image documents and PDF files only; a structured source gets a row
file or goes to kb/rdfimport.py.

Commands (the first argument; the default is extract):
  extract  --source-list FILE --out DIR [--extractions DIR]
      Reads each file at the local path of each entry of the JSON Lines source list (written by kb/acquire.py).
      It never downloads a file.
      --extractions DIR: the folder of the Docling extractions of the knowledge base. The command copies each
        DoclingDocument file that it writes to DIR/<id>.json and writes the location of the copy into the key
        extraction of the entry (record_extractions). Without --extractions, the command takes the key extractions
        of the file kb.json in the folder of the source list (kb_extractions): a path relative to that folder, for
        example "../../sources/ontology-engineering" in kb/ontology-engineering/kb.json. Without the option and
        without the key, the folder is $PWD/_local/sources/NAME: $PWD is the current working directory and NAME is
        the name of the folder of the source list. An explicit option wins over the key.
      .html, .htm, .md, .docx, .pptx: Docling converts the file to one DoclingDocument JSON file OUT/docling/<id>.json.
      .txt, .rst, .rmd, .asc, .org: a text document. The code writes one DoclingDocument JSON file OUT/docling/<id>.json (text_document):
        one text item per paragraph, in file order. A paragraph is a run of lines with text; a line with only white
        space ends it. The item meta key source__locator holds the locator "line N": N is the line number of the
        first line of the paragraph, from 1. Only LF, CR and CR LF end a line (text_lines). Encoding of a text file
        (text_encoding): the byte order mark, else the key encoding of the entry, else UTF-8 with the Windows-1252 sign
        of each byte outside UTF-8 and one text of source_gaps. The reader reads the markup of .rst, .rmd, .asc and
        .org as plain text, and the manifest key text_format holds the suffix without the dot. An .asc file that starts
        with "-----BEGIN PGP" is a signature or a key and gets class unsupported with a class_reason.
      .png, .jpg, .jpeg, .tif, .tiff, .bmp, .webp: kb/docling_convert.py reads the image with the OCR engine and the
        layout models. An image without a result gives the invalid source mark.
      .pdf: with --pdf-route docling (the default of the command), kb/docling_convert.py converts the PDF with local
        models. The files of that script lie in OUT/converted/. The manifest entry holds the key "conversion": status
        (complete, partial or failed), run, failed_pages, ocr_pages and notes. A PDF with the status complete gets
        its DoclingDocument file, pdf_gaps and pdf_content in this command and needs no window file. The key
        page_review of pdf_gaps names each page with an incomplete text, an OCR state other than read or a unit with a
        second reading. A PDF with the
        status partial or failed keeps docling null and goes to the window files. With --pdf-route windows, and in a
        call of the function main without pdf_route, each PDF goes to the window files. The metadata step writes the PDF metadata into the manifest entry, key "pdf": path (the
        absolute path of the PDF file), bytes, pages, page_sizes ([width, height] in points per page, page 1
        first, from PdfDocument.get_page_size() of pypdfium2), outline ([{title, level, page}] from
        PdfDocument.get_toc() of pypdfium2; level 1 is the top level; page is None when the bookmark has no page)
        and info (PdfDocument.get_metadata_dict() of pypdfium2: the keys Title, Author, Subject, Keywords, Creator,
        Producer, CreationDate and ModDate; an empty string for an absent value; the dates in the PDF form
        D:YYYYMMDDHHmmSS). The step extracts no text. Agents read window files with the pages of the PDF, never the
        PDF file (kb/EXTRACT.md); the function assemble writes the DoclingDocument file of a PDF of the windows.
      Docling reads text documents, image documents and PDF files only. A structured source (RDF, a database, a
        table, a spreadsheet) gets no DoclingDocument file.
      .ttl, .nt, .owl, .rdf: structured files. The manifest lists them with class `structured` for kb/rdfimport.py.
        They are not converted. kb/rdfimport.py streams an N-Triples file and an RDF/XML file and loads a Turtle
        file whole.
      .sqlite3, .sqlite, .db: database sources (database_rows). A file with the 16 bytes of the SQLite header
        gets class `structured`: the reader writes one row file OUT/rows/<id>.jsonl (write_row_file) and the
        manifest keys "rows", "rows_sha256", "database" and "database_gaps". A file without the header gets class
        `unsupported` and the key class_reason "no SQLite header". Rules of the reader: it
        reads the file in its place and writes no second file (readable_database: URI mode=ro and immutable=1, or the
        file with its write-ahead log; query_only ON, trusted_schema OFF, no extension); each object of type table of PRAGMA
        table_list of the schema main whose name does not start with sqlite_, in name order; no row of a virtual
        table, a shadow table, a view or an internal table; the columns of PRAGMA table_xinfo with hidden 0; row
        key: the declared primary key, else the first free name of rowid, _rowid_, oid; a rowid table with a NULL
        value in its declared key adds the free name to its key; rows in key order until the cursor ends; row
        locator: the table name, one space and the JSON object of the row key. The key database.tables lists
        {table, rows, read, key, columns, sql} per table and database.not_read each object that the reader does not
        read, with its reason. A binary value becomes <binary value: N bytes, SHA-256 HEX>; a NULL value gives no
        column. A sqlite3 error of the read gives the invalid source mark with the reason "read failed: ...".
        A database file with each table of KB_TABLES is a knowledge base of engineering-skills
        (is_knowledge_base): the manifest entry gets class `structured`, the key "knowledge_base": true and no row
        file. kb/build.py step import reads such a source as it is: no import and no merge.
      .csv, .tsv, .xlsx, .xls, .parquet, .tabs, .xml, .json: table sources (table_rows). The reader writes one row
        file OUT/rows/<id>.jsonl (write_row_file), in the format of a database source. The manifest entry gets class
        `structured` and the keys rows, rows_sha256, tools (library and version), table (the list {table, rows,
        read, header, columns}; header: the lines of the table, for example the column names or the schema
        text) and notes
        (the lines of the file that no table holds). The key source_gaps holds one text for each point that the
        source leaves open (kb/EXTRACT.md, section "Open points of a source"). A repeated column title gets its
        position,
        for example "unit (column 5)". The reader publishes the file only when read equals rows for
        each table. Readers:
        .csv: separator from csv.Sniffer on the first 65536 characters among , ; tab |, else a comma; .tsv: tab. A
          quotation mark without its closing mark takes no later row into its cell (_csv_records). One table
          named after the file; the first CSV record gives the column names; row
          locator FILE {"row":N}, N from 1 for the first CSV record after the column names (a quoted field with a
          line break gives one record). A record with no value gives no row. Metadata block (metadata_block): the
          lines at the start of the file that start with # and form one YAML mapping, as in SSSOM/TSV. The reader
          reads no CSV record from these lines; the header line "metadata: JSON" of the table holds the mapping.
        .xlsx: openpyxl, read_only and data_only, each worksheet to its last row, with the additional columns
          "NAME (formula)", "NAME (format)" and "NAME (comment)" (_xlsx_tables; a chartsheet gives the note
          line "not read:
          chartsheet NAME"). .xls: xlrd, on_demand. One table per sheet; the first row with a value gives the column
          names; row locator SHEET {"row":N} with N the sheet row number. A date becomes ISO 8601 text.
        .parquet: pyarrow ParquetFile.iter_batches of DATABASE_BATCH_ROWS rows. One table named after the file with
          the schema text in its header; row locator FILE {"row":N}, N from 1.
        .tabs: separator ;. A line that starts with < starts a block: its fields without <, > and spaces at
          the ends give the column names. Tables file, codes, then block K. Row locator BLOCK {"row":N}; a block
          with a column Code gives BLOCK {"code":CODE}, or BLOCK {"code":CODE,"row":N} when a code repeats in the
          block.
        .xml with the root element ClaML: a pyexpat pass with no DTD load refuses an entity declaration, counts the
          rows and reads Meta, Identifier and Title into the notes; xml.etree.ElementTree.iterparse reads the
          tables Modifier (Modifier {"code":CODE}), ModifierClass (ModifierClass {"modifier":M,"code":CODE}) and
          Class (Class {"code":CODE}); a table with a repeated or a missing locator value adds the key row (N from 1
          in the table) to each row locator. Row lines: kind, usage, SuperClass, SubClass, ModifiedBy,
          ExcludeModifier, Meta and one line per Label of a Rubric with its kind, its xml:lang and its text (the
          text of the child elements joined, Reference text kept). Another .xml file gets class `unsupported` and
          the key class_reason "no ClaML root element". The root check of a .xml file stops at the root element and
          accepts an entity declaration before it.
        .json (generic reader, _json_tables, no fixed schema): a top-level list gives one table named after the
          file; a top-level object gives one table per list that it holds (also in a nested object), named after
          the key path of the list. A list with an object gives one row per object; a list without an object
          gives one row per string, number, true or false, with the column value. Row locator TABLE {"row":N}, N
          the position of the item in the list, from 1. Each other item gives the note line "not read: item N of
          TABLE (TYPE)". Columns: the key path of each scalar value; a nested list gives one column with its JSON
          text. A key path joins the keys with a dot; a dot inside a key gives \\. and a backslash gives \\\\.
          Each other value of a top-level object gives one note line "PATH: TEXT". A repeated key of an object
          keeps its last value and gives the note line "repeated key KEY at PATH". A file without a table (a
          top-level scalar, null, [], {}, a list of lists) gets class unsupported and the key class_reason "no
          list of objects". A .json file that does not parse gives the invalid source mark with the reason "read
          failed: ...". A number keeps the text of the source; NaN, Infinity, -Infinity and a number outside
          the range of
          a float stay as text with one text of source_gaps. The
          reader parses the file once and writes the rows from a generator. The code import of the
          build reads a JSON source only through a map with kb:status reviewed (kb/table_import.py JSON_SUFFIXES).
        An error of a reader gives the invalid source mark with the reason "read failed: ...". A write error of the
        row file stops publication with "table output failed: ...".
      Row file: JSON Lines, one line per row in table order and row order, with the keys table (the table name),
        locator (the row locator) and columns (the list [COLUMN, VALUE] of each column with a value, in column
        order). The code import of the build reads the row file.
      Other suffixes (for example .java, .jsp): the manifest lists them with class `unsupported`.
      Writes OUT/manifest.json: per entry the id, file, class, metadata (title, publisher, edition, url, licence,
      download_url, sha256), the DoclingDocument file, for a database or table source the row file, and, for a PDF,
      the key "pdf".
      Keep rule (kept_entry): the command reads OUT/manifest.json of the earlier run when it exists. An entry with
      the same id, the same source_sha256 as the file now, the same file and the same class keeps its earlier
      manifest entry: no conversion and a metadata read for legacy entries only. Each non-empty value of title, publisher, edition, url,
      licence and download_url of the source list entry replaces the value of metadata. An HTML, Markdown or text entry
      keeps its keys docling and docling_sha256 only when OUT/<docling> exists with that SHA-256. A database or table
      entry keeps its keys rows and rows_sha256 only when OUT/<rows> exists with that SHA-256; a database also needs
      full counts for each keyed table, and a table source needs read equal to rows for each table of its key
      table. A .csv or .tsv source with a metadata block also needs the header line "metadata: JSON" in a table.
      Otherwise the command converts it again. For a table source, the keep rule
      runs before the class check: a kept table entry keeps its class and gets no read of the file. A kept PDF
      entry keeps the key pdf with the path of the file now, and keeps docling, docling_sha256 and pdf_gaps only
      when its DoclingDocument file exists with that SHA-256; else docling is null and the assembly of the build
      writes the file again. A move of OUT/docling/<id>.json
      aside gives a new conversion of that source. A changed file under an existing id is another edition:
      register it with a new id. The manifest keys "extracted" (the ids that the run read and converted or listed
      anew) and "kept" (the ids of the kept entries) follow the order of the source list; each id of "files" is in
      one of them. The key "not_read" holds {id: reason} of each source that the run left out. With
      --extractions, the command also copies each kept DoclingDocument file whose source list
      entry holds no extraction value or names a missing or stale copy. The command prints each error
      and each open point of a source, the sources without a publisher (report_lines) and "N entries listed, K kept".
      Invalid source mark: the command appends one line to the log OUT/extract-log.jsonl (JSON Lines) for each
      entry that it cannot read or convert, and leaves the entry out of the manifest. The line holds time, id,
      path, "status": "invalid-source", reason and run. Causes: the entry holds the mark of kb/acquire.py (the
      line copies its reason), the local path holds no file (reason "file missing"), the file holds no byte
      (reason "empty file"), a read of the file fails (reason "read failed: ..."), or the conversion raises an
      exception (reason "conversion failed: CLASS: ..." with the class name of the exception). The command
      writes the mark into no other file than the log and the error document, and into no database row. After a
      mark, the command continues with the next entry.
      Run log: the key run holds the start time of the run (UTC, ISO 8601), in each log line of the run and in
      OUT/manifest.json. After each new manifest entry, the command appends one log line with time, id, path,
      "status": "extracted", reason null, run and entry (the manifest entry). The command writes
      OUT/manifest.json once, at the end of the run. First step of a run (check_log): the command reads the log,
      preserves damaged records separately and rewrites the log with the other lines. Then it
      takes the entry of each "extracted" line whose run is later than the run of OUT/manifest.json (a stopped
      run) as an earlier entry for the keep rule. A later line of one id replaces an earlier line, and a later
      "invalid-source" line removes the entry. A run after a stop therefore converts only the sources with no
      valid log line, and lists the entries of the log lines under "kept".
      Error document: the command first removes the lines of step extract from OUT/errors.jsonl
      (kb/error_document.py). Then it appends one line of step extract for each invalid source mark (record null),
      and after the manifest one line for each error of a manifest entry (entry_errors): a class unsupported, a
      key metadata_error (an RDF source that no syntax parses gives an error of the whole file) and each truncated
      table or table without a row key of a database source.
      The metadata of the entry wins. A field that the entry leaves empty comes from the file: HTML head, PDF
      metadata (pypdfium2), owl:Ontology annotations (rdflib), Markdown front matter or first heading.
  inventory  --source-list FILE [--sources DIR]
      Prints one JSON object that reports the source list before extraction: entries (count), classes (count and
      bytes for each class docling, structured and unsupported), unsupported (id, file, reason), invalid (id, path,
      reason: invalid source mark, missing file, empty file, unreadable file), duplicates (ids with one sha256),
      pdf_pages (page total of the PDF files) and unnamed_files (count and paths of the files under the source
      folder that no entry names). --sources DIR: the source folder; default: the parent folders of valid entry
      paths. The command converts nothing, writes no file, changes no entry and
      excludes no source (inventory). It needs no --out.
  plan  --out DIR [--short-pdf-pages N]
      Reads OUT/manifest.json and writes OUT/pdf/<id>/plan.json for each PDF: {source_id, pdf, pages,
      short_pdf_pages, sequences: [{sequence, start_page, end_page}]}. A PDF with at most N pages (default
      SHORT_PDF_PAGES) is one sequence. A longer PDF holds one sequence per top-level chapter of the outline
      (outline entries of the lowest level number that carry a page): from the first page of the chapter to the
      page before the next chapter. Pages before the first chapter form one sequence. A longer PDF without an
      outline is one sequence. plan.json is code state, no task file for an agent.
record_extractions copies DoclingDocument files to the folder of the Docling extractions and writes the key
extraction of each entry: the path of the copy, relative to the folder of the source list. The function assemble
calls it for the DoclingDocument file of a PDF when it gets the source list and the folder.
Functions for kb/build.py: next_windows, open_windows, check_output, record_result, failed_page_text, stitch,
recovery_input, open_recovery, check_recovery and assemble (kb/EXTRACT.md describes the windows, the window files,
the agent output format, the page conversion, the retry, the recovery and the assembly). State files:
OUT/pdf/<id>/progress.json, OUT/pdf/<id>/stitch.json (code state, no input of an agent). Window files:
OUT/pdf/<id>/windows/ (cut_window writes them; record_result and check_recovery delete them). Copies of the outputs
for the recovery: OUT/pdf/<id>/windows/ (open_recovery writes them; check_recovery deletes them).
Usage: uv run python -B kb/extract.py [extract] --source-list FILE --out DIR [--extractions DIR]
       uv run python -B kb/extract.py plan --out DIR [--short-pdf-pages N]
"""
import argparse
import base64
import codecs
import copy
import csv
import hashlib
import json
import math
import os
import platform
import re
import shutil
import sqlite3
import sys
import tempfile
import textwrap
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from datetime import time as dt_time
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import acquire  # noqa: E402
import error_document  # noqa: E402
from checks import record_stop  # noqa: E402
from one_database import log_file, readable_database  # noqa: E402
import paths  # noqa: E402
import settings  # noqa: E402
from database import open_database  # noqa: E402

DOCLING_DIR = "docling"
EXTRACT_LOG = "extract-log.jsonl"  # log OUT/extract-log.jsonl of a run, one JSON object per line
EXTRACTED = "extracted"  # status of the log line of a finished conversion
PDF_DIR = "pdf"
EARLIER_PDF_DIR = "pdf-earlier"  # OUT/pdf-earlier/<id>/<digest>/: the PDF state of an earlier file (keep_state)
WINDOW_DIR = "windows"  # folder OUT/pdf/<id>/windows/ of the window files; code removes it when it is empty
ROWS_DIR = "rows"  # folder OUT/rows/ of the row files of the database sources and the table sources
# Docling reads text documents, image documents and PDF files only. A structured source gets no DoclingDocument.
OFFICE_SUFFIXES = (".docx", ".pptx")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")
# Text with markup that no reader interprets: text_document reads it as plain text (manifest key text_format).
PLAIN_MARKUP_SUFFIXES = (".rst", ".rmd", ".asc", ".org")
DOCLING_SUFFIXES = (".html", ".htm", ".md", ".txt", *PLAIN_MARKUP_SUFFIXES, ".pdf", ".tex", ".bbl", *OFFICE_SUFFIXES,
                    *IMAGE_SUFFIXES)
PDF_ROUTES = ("docling", "windows")  # local conversion by kb/docling_convert.py, or window files for an agent
PDF_ROUTE_VARIABLE = "ENG_SK_PDF_ROUTE"  # environment variable with the default of --pdf-route
CONVERTED_DIR = "converted"  # folder OUT/converted/ of kb/docling_convert.py: documents, run files and OCR lines
TEXT_SUFFIX = ".txt"  # suffix of a text document without markup
TEXT_SUFFIXES = (TEXT_SUFFIX, *PLAIN_MARKUP_SUFFIXES)  # text_document writes the DoclingDocument file of these suffixes
PGP_START = "-----BEGIN PGP"  # first text of an .asc file that holds a signature or a key
TEXT_MIMETYPE = "text/plain"  # mimetype of the origin of the DoclingDocument of a text document
LOCATOR_META = "source__locator"  # item meta key of the locator of an item (kb/passages.py LOCATOR_META)
# Folder of the Docling extractions without --extractions and without the key extractions of kb.json:
# $PWD/_local/sources/NAME (kb_extractions).
DEFAULT_EXTRACTIONS = ("_local", "sources")
STRUCTURED = (".ttl", ".nt", ".owl", ".rdf")  # suffixes of an RDF source: kb/rdfimport.py reads the file
DATABASE_SUFFIXES = (".sqlite3", ".sqlite", ".db")  # suffixes of a database source (database_rows)
DATABASE_HEADER = b"SQLite format 3\x00"  # first 16 bytes of a SQLite database file
DATABASE_BATCH_ROWS = 10000  # rows per fetch, with no limit on the number of fetches
# Suffixes of a table source (table_rows): CSV, TSV, XLSX, XLS, Parquet, .tabs, ClaML XML and JSON.
TABLE_SUFFIXES = (".csv", ".tsv", ".xlsx", ".xls", ".parquet", ".tabs", ".xml", ".json")
ROW_SUFFIXES = DATABASE_SUFFIXES + TABLE_SUFFIXES  # suffixes of a source of class structured with a row file
# Tables of an engineering-skills knowledge base: a database source with these tables is a knowledge base.
KB_TABLES = ("kb_entity", "kb_meaning", "kb_fact", "src_source_passage")
CSV_SNIFF_CHARACTERS = 65536  # characters of a .csv file that csv.Sniffer reads to find the separator
CSV_SEPARATORS = ",;\t|"  # separators of a .csv file that csv.Sniffer accepts
TABS_TABLE_NAMES = ("file", "codes")  # table names of the first two blocks of a .tabs file
TABS_CODE_COLUMN = "Code"  # column of a .tabs block that gives the row locator BLOCK {"code":CODE}
CLAML_ROOT = "ClaML"  # root element of a ClaML file
# Tables of a ClaML file in file order: (element, [(locator key, attribute)]).
CLAML_TABLES = (("Modifier", (("code", "code"),)), ("ModifierClass", (("modifier", "modifier"), ("code", "code"))),
                ("Class", (("code", "code"),)))
CLAML_CODE_CHILDREN = ("SuperClass", "SubClass", "ModifiedBy", "ExcludeModifier")  # children with a code attribute
CLAML_BLOCK_TAGS = ("Para", "Fragment", "List", "ListItem", "Table", "Caption", "THead", "TBody", "TFoot", "Row",
                    "Cell")  # children of a Label that the label text separates with a space
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
METADATA_FIELDS = ("title", "publisher", "edition", "url", "licence", "download_url")
SHORT_PDF_PAGES = 4  # default of --short-pdf-pages: page count of a short PDF and maximum page count of a window
KB_FILE = "kb.json"  # file of the keys of a knowledge base in the KB folder (kb/load_sources.py KB_FILE)
PDF_PROMPT = settings.value("PDF_PROMPT", "skills/knowledge-curation/agents/pdf.md")  # prompt file of the extraction agent
RECOVERY_PROMPT = settings.value("RECOVERY_PROMPT", "skills/knowledge-curation/agents/pdf-recovery.md")  # prompt file of the recovery agent
# Keys of the output file of an extraction agent and of the recovery agent (kb/EXTRACT.md).
OUTPUT_KEYS = ("producer", "source_id", "sequence", "start_page", "end_page", "start", "end", "sequence_end",
               "texts", "tables", "pictures", "empty_pages", "not_found")
RECOVERY_KEYS = ("producer", "source_id", "texts", "tables", "pictures", "not_found")
ITEM_LISTS = ("texts", "tables", "pictures")
PRODUCER_META = "pdf__producer"  # item meta key of the assembled DoclingDocument: the producer of the item
WINDOW_META = "pdf__window_file"  # item meta key of a recovery output: the window file of the page numbers


def sha256_file(path):
    return acquire.sha256_file(path)


def pdf_page_sizes(pdf):
    """Page sizes of the PDF in points: list of (width, height), page 1 first (PdfDocument.get_page_size() of
    pypdfium2)."""
    import pypdfium2
    document = pypdfium2.PdfDocument(str(pdf))
    try:
        return [tuple(round(float(value), 3) for value in document.get_page_size(index))
                for index in range(len(document))]
    finally:
        document.close()


def pdf_page_boxes(pdf):
    """The CropBox and MediaBox of each physical page, in PDF canvas coordinates."""
    import pypdfium2
    document = pypdfium2.PdfDocument(str(pdf))
    try:
        boxes = []
        for index in range(len(document)):
            page = document.get_page(index)
            try:
                boxes.append({"crop_box": [round(float(value), 3) for value in page.get_cropbox()],
                              "media_box": [round(float(value), 3) for value in page.get_mediabox()]})
            finally:
                page.close()
        return boxes
    finally:
        document.close()


def pdf_info(pdf):
    """The document information of the PDF from PdfDocument.get_metadata_dict() of pypdfium2: {key: value} with the
    keys Title, Author, Subject, Keywords, Creator, Producer, CreationDate and ModDate. An absent value is an empty
    string. The dates keep the PDF form D:YYYYMMDDHHmmSS."""
    import pypdfium2
    document = pypdfium2.PdfDocument(str(pdf))
    try:
        return document.get_metadata_dict(skip_empty=False)
    finally:
        document.close()


def pdf_outline(pdf):
    """The outline (bookmarks) of the PDF from PdfDocument.get_toc() of pypdfium2: [{title, level, page}] in
    outline order. level 1 is the top level. page is the 1-based page of the bookmark destination, None when the
    bookmark has no page."""
    import pypdfium2
    document = pypdfium2.PdfDocument(str(pdf))
    try:
        outline = []
        for mark in document.get_toc():
            dest = mark.get_dest()
            index = dest.get_index() if dest else None
            outline.append({"title": mark.get_title(), "level": mark.level + 1,
                            "page": None if index is None else index + 1})
        return outline
    finally:
        document.close()


def pdf_record(pdf):
    """The metadata step of one PDF: the value of the manifest key "pdf". It extracts no text."""
    sizes = pdf_page_sizes(pdf)
    return {"path": str(Path(pdf).absolute()), "bytes": Path(pdf).stat().st_size, "pages": len(sizes),
            "page_sizes": [[width, height] for width, height in sizes], "page_boxes": pdf_page_boxes(pdf),
            "outline": pdf_outline(pdf),
            "info": pdf_info(pdf)}


_converter = []


def converter():
    """The Docling converter of HTML, Markdown, DOCX and PPTX files, one per process. It loads no model."""
    if not _converter:
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter
        _converter.append(DocumentConverter(allowed_formats=[
            InputFormat.HTML, InputFormat.MD, InputFormat.DOCX, InputFormat.PPTX]))
    return _converter[0]


def convert_other(path):
    """DoclingDocument of an HTML, Markdown, DOCX or PPTX file."""
    return converter().convert(str(path)).document


def text_document(src, source_id, digest, stated=None):
    """DoclingDocument of the text document src (TEXT_SUFFIXES), with the name source_id and the SHA-256 digest
    of src in its origin. The function reads src line by line (text_lines) with the encoding of text_encoding;
    stated is the key encoding of the source list entry. The document holds one text item per paragraph, in file
    order. A paragraph is a run of lines with text; a line with
    only white space ends it. The text of an item holds the lines of the paragraph without the white space at their
    end. The item meta key LOCATOR_META holds the locator "line N": N is the line number of the first line of the
    paragraph, from 1. A file with no line of text gives a document with no item."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument
    from docling_core.types.doc.document import BaseMeta, DocumentOrigin
    document = DoclingDocument(name=source_id, origin=DocumentOrigin(
        mimetype=TEXT_MIMETYPE, binary_hash=int(digest[:16], 16), filename=Path(src).name))
    paragraph, start = [], None
    for number, line in text_lines(src, stated):
        if line.strip():
            if not paragraph:
                start = number
            paragraph.append(line.rstrip())
            continue
        if paragraph:
            item = document.add_text(label=DocItemLabel.TEXT, text="\n".join(paragraph))
            item.meta = BaseMeta.model_validate({LOCATOR_META: f"line {start}"})
            paragraph = []
    return document


TEXT_BYTE_ORDER_MARKS = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
                         (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))


def windows_1252_bytes(error):
    """Error handler of codecs: the Windows-1252 sign of each byte that the encoding does not decode. A byte that
    Windows-1252 does not define gives U+FFFD."""
    if not isinstance(error, UnicodeDecodeError):
        raise error
    return error.object[error.start:error.end].decode("cp1252", errors="replace"), error.end


codecs.register_error("windows_1252_bytes", windows_1252_bytes)


def number_ranges(numbers):
    """Text of the ascending integers numbers, with a run as "A-B": "1, 3-5"."""
    parts = []
    for number in numbers:
        if parts and number == parts[-1][1] + 1:
            parts[-1][1] = number
        else:
            parts.append([number, number])
    return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in parts)


def _bytes_outside_utf8(line):
    """(count of the bytes of line that are no UTF-8, count of its characters above U+007F that are UTF-8)."""
    count, valid = 0, 0
    while line:
        try:
            return count, valid + sum(sign > "\x7f" for sign in line.decode("utf-8"))
        except UnicodeDecodeError as error:
            valid += sum(sign > "\x7f" for sign in line[:error.start].decode("utf-8"))
            count += error.end - error.start
            line = line[error.end:]
    return count, valid


def text_encoding(src, stated=None):
    """(encoding, error handler, gaps) of the text file src with the stated encoding (_text_encoding). The function
    reads an unchanged file once."""
    status = Path(src).stat()
    encoding, handler, gaps = _text_encoding(str(src), stated, (status.st_ino, status.st_size, status.st_mtime_ns))
    return encoding, handler, list(gaps)


@lru_cache(maxsize=16)
def _text_encoding(src, stated, _status):
    """(encoding, error handler, gaps) of the text file src. The encoding is UTF-32 or UTF-16 after the byte order
    mark of that encoding (TEXT_BYTE_ORDER_MARKS), else stated (the key encoding of the source list entry), else
    UTF-8. Without a stated encoding, each byte outside UTF-8 takes its Windows-1252 sign (windows_1252_bytes), and
    each UTF-8 sequence stays. gaps: one text for each fact that the file leaves open, with its lines."""
    gaps = []
    with open(src, "rb") as handle:
        head = handle.read(4)
    encoding = next((name for mark, name in TEXT_BYTE_ORDER_MARKS if head.startswith(mark)), None)
    if encoding is None and stated is not None:
        try:
            "".encode(stated)
            encoding = "utf-8-sig" if codecs.lookup(stated).name == "utf-8" else stated
        except (LookupError, TypeError, UnicodeError):  # the codec undefined raises UnicodeError for each text
            gaps.append(f"the source list states the encoding {stated!r}, and no decoder of this name reads text")
    try:
        with open(src, encoding=encoding or "utf-8-sig", newline="") as handle:
            while handle.read(1 << 20):
                pass
        return encoding or "utf-8-sig", "strict", gaps
    except UnicodeError:
        pass
    if encoding is not None:
        with open(src, encoding=encoding, errors="replace", newline=None) as handle:
            lines = [number for number, line in enumerate(handle, 1) if "\ufffd" in line]
        gaps.append(f"the encoding {encoding} does not decode each byte of the file; the text holds the sign U+FFFD, "
                    f"and the original characters are unknown (lines: {number_ranges(lines)})")
        return encoding, "replace", gaps
    count, lines, valid_lines, number = 0, [], [], 0
    with open(src, "rb") as handle:
        for block in handle:
            for line in block.splitlines():
                number += 1
                bad, valid = _bytes_outside_utf8(line)
                count += bad
                if bad:
                    lines.append(number)
                if valid:
                    valid_lines.append(number)
    text = (f"the file holds bytes that are no UTF-8, and the source list states no encoding (bytes: {count}, lines: "
            f"{number_ranges(lines)}); the text holds their Windows-1252 signs, so a unit sign, a tolerance sign or a "
            "letter on these lines can differ from the source")
    if valid_lines:
        text += f"; the reader read other signs as UTF-8 (lines: {number_ranges(valid_lines)})"
    return "utf-8-sig", "windows_1252_bytes", gaps + [text]


def text_lines(src, stated=None):
    """The lines of the text file src as (N, line): N is the line number from 1, and the line has no line end. Only
    the line ends LF, CR and CR LF end a line: a form feed, a vertical tab or U+2028 stays in its line, as in the
    line count of grep -n. The function reads the file line by line, with the encoding of text_encoding (stated: the
    key encoding of the source list entry). After the last line, the function gives one empty line, so that the last
    paragraph ends."""
    encoding, handler, _ = text_encoding(src, stated)
    number = 0
    with open(src, encoding=encoding, errors=handler, newline=None) as handle:
        for number, line in enumerate(handle, 1):
            yield number, line.rstrip("\n")
    yield number + 1, ""


def blank_metadata():
    return {k: None for k in METADATA_FIELDS}


class _HeadParser(HTMLParser):
    """Collects <title>, <meta> and <link rel=canonical> of an HTML head."""

    def __init__(self):
        super().__init__()
        self.title = None
        self.meta = {}
        self.canonical = None
        self._in_title = False
        self._done = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title" and self.title is None:
            self._in_title = True
            self.title = ""
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "link" and "canonical" in (a.get("rel") or "").lower().split() and a.get("href"):
            self.canonical = self.canonical or a["href"].strip()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _first(mapping, keys):
    for key in keys:
        if mapping.get(key):
            return mapping[key]
    return None


def _add_stated(out, **values):
    """Add each value of values that the source states to the metadata out. An author, a site name or a program is no
    publisher, so each one has its own key."""
    out.update({key: value for key, value in values.items() if value})


def html_metadata(raw):
    parser = _HeadParser()
    parser.feed(raw)
    m = parser.meta
    out = blank_metadata()
    out["title"] = (" ".join(parser.title.split()) if parser.title else None) or _first(m, ("dc.title", "dcterms.title", "og:title"))
    out["publisher"] = _first(m, ("dc.publisher", "dcterms.publisher", "citation_publisher", "publisher"))
    _add_stated(out, author=_first(m, ("author", "citation_author", "dc.creator", "dcterms.creator")),
                site_name=m.get("og:site_name"))
    out["edition"] = _first(m, ("dc.hasversion", "dcterms.hasversion", "edition", "version", "dc.identifier.version"))
    out["url"] = parser.canonical or _first(m, ("og:url", "dc.identifier", "dcterms.identifier"))
    out["licence"] = _first(m, ("dc.rights", "dcterms.license", "dcterms.rights", "license", "licence"))
    return out


def pdf_metadata(pdf, errors=None):
    """Title, author and authoring program (key created_with) of the PDF document information
    (PdfDocument.get_metadata_dict() of pypdfium2). The publisher and the edition stay None: the document information
    holds no key for them, and the key Subject holds a topic. errors: a
    list that takes the message of a pypdfium2 error."""
    import pypdfium2
    out = blank_metadata()
    try:
        document = pypdfium2.PdfDocument(str(pdf))
    except (OSError, pypdfium2.PdfiumError) as error:
        if errors is not None:
            errors.append(f"pypdfium2: {error}")
        return out
    try:
        fields = {key: value.strip() for key, value in document.get_metadata_dict(skip_empty=False).items()
                  if value.strip()}
    finally:
        document.close()
    out["title"] = fields.get("Title")
    _add_stated(out, author=fields.get("Author"), created_with=fields.get("Creator"))
    return out


def markdown_metadata(text):
    out = blank_metadata()
    lines = text.split("\n")
    body = lines
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), None)
        if end is not None:
            front = {}
            for line in lines[1:end]:
                key, sep, value = line.partition(":")
                if sep and value.strip():
                    front[key.strip().lower()] = value.strip().strip("\"'")
            out["title"] = front.get("title")
            out["publisher"] = front.get("publisher")
            _add_stated(out, author=front.get("author"))
            out["edition"] = _first(front, ("edition", "version"))
            out["url"] = _first(front, ("url", "source"))
            out["licence"] = _first(front, ("licence", "license"))
            body = lines[end + 1:]
    if not out["title"]:
        for line in body:
            match = re.match(r"#\s+(.+?)\s*#*\s*$", line)
            if match:
                out["title"] = match.group(1)
                break
    return out


def rdf_metadata(path, errors=None):
    """Annotations of the first owl:Ontology subject, read with rdflib. A .ttl file is Turtle. A .nt file is
    N-Triples. An .owl or .rdf file is RDF/XML, else Turtle. An N-Triples file and an RDF/XML file stream into a
    kb/rdfimport.py TripleStore; a Turtle file loads whole into an rdflib Graph (kb/rdfimport.py parse_format).
    errors: a list that takes the parse error of each syntax when no syntax parses."""
    import rdfimport
    out = blank_metadata()
    suffix = Path(path).suffix.lower()
    graph, failures = None, []
    for syntax in {".ttl": ("turtle",), ".nt": ("nt",)}.get(suffix, ("xml", "turtle")):
        try:
            # Base file:///FILE (as kb/rdfimport.py): rdf:about="" names no folder of the machine.
            graph = rdfimport.parse_format(path, syntax, lines=False)
            break
        except Exception as error:  # rdflib raises parser errors of several unrelated classes
            failures.append(f"{syntax}: {type(error).__name__}: {' '.join(str(error).split())[:300]}")
            graph = None
    if graph is None:
        if errors is not None:
            errors.extend(failures)
        return out
    try:
        return _ontology_metadata(graph, out)
    finally:
        if isinstance(graph, rdfimport.TripleStore):
            graph.close()


def _ontology_metadata(graph, out):
    """Fill out with the annotations of the first owl:Ontology subject of graph (rdf_metadata)."""
    from rdflib import Literal, URIRef
    from rdflib.namespace import DC, DCTERMS, OWL, RDF, RDFS
    subjects = sorted(graph.subjects(RDF.type, OWL.Ontology), key=str)
    if not subjects:
        return out
    ontology = subjects[0]

    def value(*predicates):
        for predicate in predicates:
            for obj in sorted(graph.objects(ontology, predicate), key=str):
                if isinstance(obj, Literal):
                    return str(obj).strip()
                if isinstance(obj, URIRef):
                    labels = [str(x) for x in graph.objects(obj, RDFS.label)]
                    return labels[0] if labels else str(obj)
        return None

    out["title"] = value(DCTERMS.title, DC.title, RDFS.label)
    out["publisher"] = value(DCTERMS.publisher, DC.publisher)
    _add_stated(out, creator=value(DCTERMS.creator, DC.creator))
    out["edition"] = value(OWL.versionInfo, OWL.versionIRI)
    out["licence"] = value(DCTERMS.license, DC.rights, DCTERMS.rights)
    if isinstance(ontology, URIRef):
        out["url"] = str(ontology)
    return out




# Suffixes of the files whose metadata reader has METADATA_REVISION (manifest key metadata_reader).
METADATA_SUFFIXES = (".pdf", ".md", ".html", ".htm", *STRUCTURED)
METADATA_REVISION = 2


def source_metadata(src, entry, errors=None, digest=None):
    """Metadata of the entry. A field that the entry leaves empty comes from the file. digest is the SHA-256 of src
    when the caller computed it; with None, the function computes it."""
    suffix = src.suffix.lower()
    if suffix == ".pdf":
        meta = pdf_metadata(src, errors)
    elif suffix == ".md":
        meta = markdown_metadata(src.read_text(encoding="utf-8", errors="replace"))
    elif suffix in STRUCTURED:
        meta = rdf_metadata(src, errors)
    elif suffix in (".html", ".htm"):
        meta = html_metadata(src.read_text(encoding="utf-8", errors="replace"))
    else:
        meta = blank_metadata()
    for key in METADATA_FIELDS:
        if entry.get(key):
            meta[key] = entry[key]
    meta["sha256"] = digest if digest is not None else sha256_file(src)
    return meta


def entry_class(src):
    """Class of the source file src from its suffix only. The function reads no file. Class docling: a text document
    or a PDF file (DOCLING_SUFFIXES). Class structured: an RDF file (STRUCTURED), a database source or a table source
    (ROW_SUFFIXES). Docling reads no structured source. main sets the class unsupported for a database file without
    the SQLite header, an .xml file without the ClaML root element and an .asc file with a signature or a key
    (is_pgp_file)."""
    suffix = src.suffix.lower()
    if suffix in DOCLING_SUFFIXES:
        return "docling"
    return "structured" if suffix in STRUCTURED or suffix in ROW_SUFFIXES else "unsupported"


def rdf_entry(entry):
    """True when the manifest entry entry is an RDF source: class structured and a suffix of STRUCTURED."""
    return entry.get("class") == "structured" and Path(entry["file"]).suffix.lower() in STRUCTURED


def row_entry(entry):
    """True when the manifest entry entry is a database source or a table source: class structured and a suffix of
    ROW_SUFFIXES. Its row file is OUT/<rows>."""
    return entry.get("class") == "structured" and Path(entry["file"]).suffix.lower() in ROW_SUFFIXES


PGP_REASON = "a line of the file starts with -----BEGIN PGP: a signature, a key or a signed message"


def is_pgp_file(src):
    """True when a line of the .asc file src starts with PGP_START. A block of AsciiDoc between two equal delimiter lines can
    show such a line as an example, and it does not count."""
    if Path(src).suffix.lower() != ".asc":
        return False
    data = Path(src).read_bytes()
    encoding = next((name for mark, name in TEXT_BYTE_ORDER_MARKS if data.startswith(mark)), None) or (
        "utf-16-le" if data[1:2] == b"\0" else "utf-16-be" if data[:1] == b"\0" else "utf-8")
    block = None
    for line in data.decode(encoding, errors="windows_1252_bytes" if encoding == "utf-8" else "replace").lstrip("\ufeff \t\r\n\f\xa0").splitlines():
        line = line.lstrip("\ufeff\xa0").rstrip()
        if block is None and line.startswith(PGP_START):
            return True
        mark = re.match(r"(?:-{4,}|\.{4,}|\+{4,}|/{4,})$|`{3,}", line)
        if mark:
            block = mark[0] if block is None else None if mark[0] == block else block
    return False


def has_database_header(src):
    """True when the first 16 bytes of the file src equal DATABASE_HEADER."""
    with open(src, "rb") as stream:
        return stream.read(len(DATABASE_HEADER)) == DATABASE_HEADER


def log_digest(src):
    """The SHA-256 of the write-ahead log of the SQLite file src (log_file), or None without a log."""
    log = log_file(src)
    return sha256_file(log) if log else None


JOURNAL_HEADER = bytes.fromhex("d9d505f920a163d7")  # first 8 bytes of a rollback journal of an unfinished write


def _journal_gaps(src):
    """One gap text when the rollback journal SRC-journal holds an unfinished write."""
    journal = Path(str(src) + "-journal")
    if not journal.is_file():
        return []
    with journal.open("rb") as stream:
        if stream.read(len(JOURNAL_HEADER)) != JOURNAL_HEADER:
            return []
    return [f"the file {journal.name} holds an unfinished write; the reader read the main file only, so a row can hold a "
            "value of the unfinished write"]


def is_knowledge_base(src):
    """True when the file src is a SQLite database with each table of KB_TABLES (a knowledge base of
    engineering-skills), in the main file or in its write-ahead log."""
    src = Path(src)
    if src.suffix.lower() not in DATABASE_SUFFIXES or not src.is_file() or not has_database_header(src):
        return False

    def holds_tables(opened):
        try:
            with opened() as connection:
                names = {name for name, in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        except sqlite3.Error:
            return False
        return set(KB_TABLES) <= names

    return holds_tables(lambda: closing(open_database(src, 'ro', flags='&immutable=1'))) or log_file(src) is not None and holds_tables(
        lambda: readable_database(src))


def _quote(name):
    """SQL identifier of name in double quotes."""
    return '"' + name.replace('"', '""') + '"'


def _value_text(value):
    """Text of a database value: str() of an integer or a real number, the text of a text value,
    <binary value: N bytes, SHA-256 HEX> of a binary value."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        data = bytes(value)
        return f"<binary value: {len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}>"
    return value if isinstance(value, str) else str(value)


def _row_locator(table, key, values):
    """Row locator: the table name, one space, then the JSON object from each key column name to its value. A binary
    key value takes its value text."""
    record = {name: _value_text(value) if isinstance(value, (bytes, bytearray, memoryview)) else value
              for name, value in zip(key, values)}
    return f"{table} {json.dumps(record, ensure_ascii=False, separators=(',', ':'))}"


NOT_READ_REASONS = {"virtual": "the rows come from a module", "shadow": "index data of a virtual table",
                    "view": "the rows repeat rows of tables"}  # reason of each object type that the reader skips
INTERNAL_REASON = "internal table"  # reason of an object whose name starts with sqlite_
ROW_NUMBER_NAMES = ("rowid", "_rowid_", "oid")  # names of the SQLite row number, in order of choice


def _publish(target, write):
    """Create the folder of target when it does not exist. Call write(output) on a temporary file beside target,
    then replace target with the file. An error of write leaves target as it was. database_rows and table_rows call
    this function, so a run without a database source or a table source creates no folder OUT/rows/."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        temp = Path(folder) / target.name
        with temp.open("w", encoding="utf-8") as output:
            write(output)
        temp.replace(target)


def database_rows(src, target):
    """Stream the rows of a read-only SQLite source into the row file target (write_row_file), with the committed rows
    of its write-ahead log (readable_database). Return database, database_gaps and the gap texts. Publish the file only
    after every keyed table matches its source count."""
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise ValueError(f"PRAGMA table_list needs SQLite 3.37 or later; the library is {sqlite3.sqlite_version}")
    src = Path(src)
    texts, before = _journal_gaps(src), log_digest(src)
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    with readable_database(src) as connection:
        connection.text_factory = lambda data: data.decode("utf-8", errors="replace")
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA trusted_schema=OFF")
        listing = [row for row in connection.execute("PRAGMA table_list") if row[0] == "main"]
        objects = [(row[1], row[2]) for row in listing]
        without_rowid = {row[1] for row in listing if row[4]}
        names = sorted(name for name, kind in objects if kind == "table" and not name.startswith("sqlite_"))
        not_read = [{"name": name, "type": kind,
                     "reason": INTERNAL_REASON if name.startswith("sqlite_") else NOT_READ_REASONS.get(kind, kind)}
                    for name, kind in sorted(objects) if name not in names]
        tables, without_key, null_key = [], [], []
        for name in names:
            info = list(connection.execute(f"PRAGMA main.table_xinfo({_quote(name)})"))
            columns = [row[1] for row in info if row[6] == 0]
            key = [row[1] for row in sorted((row for row in info if row[5] > 0), key=lambda row: row[5])]
            key_sql = [_quote(column) for column in key]
            free = [n for n in ROW_NUMBER_NAMES if n not in {row[1].casefold() for row in info}]
            if not key:
                key, key_sql = free[:1], free[:1]
            elif name not in without_rowid and connection.execute(
                    f"SELECT 1 FROM main.{_quote(name)} WHERE {' OR '.join(c + ' IS NULL' for c in key_sql)} LIMIT 1"
            ).fetchone():
                null_key.append(name)
                key, key_sql = key + free[:1], key_sql + free[:1]
            sql = connection.execute("SELECT sql FROM main.sqlite_schema WHERE type = 'table' AND name = ?",
                                     (name,)).fetchone()
            count = connection.execute(f"SELECT count(*) FROM main.{_quote(name)}").fetchone()[0]
            if not key:
                without_key.append(name)
            table = {"table": name, "rows": count, "read": 0, "key": key, "key_sql": key_sql,
                     "sql": sql[0] if sql else "", "columns": columns}
            table.update(expected=count if key else 0,
                         rows_of=(lambda table=table: _database_rows(connection, table)) if key else None)
            tables.append(table)
        _publish(target, lambda output: write_row_file(output, tables, (sqlite3.Error, OSError),
                                                       _database_failure))
    if log_digest(src) != before:
        texts.append(f"another program changed the file {src.name}-wal during the read; the row file can lack rows of "
                     "that change")
    database = {"tables": [{key: t[key] for key in ("table", "rows", "read", "key", "columns", "sql")}
                           for t in tables], "not_read": not_read}
    gaps = {"truncated_tables": [{key: t[key] for key in ("table", "rows", "read")} for t in tables
                                 if t["read"] < t["rows"]],
            "tables_without_row_key": without_key, "tables_with_null_key": null_key}
    return database, gaps, texts


def _database_failure(message, error):
    """The exception of a failed database table: the class of the sqlite3 or OS error, else sqlite3.DatabaseError."""
    return type(error)(message) if error is not None else sqlite3.DatabaseError(message)


def write_row_file(output, tables, catch, failure):
    """Write the row file of a database source or a table source to the text stream output: JSON Lines, one line
    per row, in table order and in row order. A line holds the keys table (the table name), locator (the row
    locator) and columns (the list [COLUMN, VALUE] of each column with a value, in column order; a column name can
    repeat). The file holds no DoclingDocument.
    tables: a list of dicts with the keys table (the name), rows (the row count of the source), expected (the rows
    that the writer must read), read (0) and rows_of (None, or a function that returns an iterator of
    (locator, [(column, value text)])). The writer counts each row in the key read.
    catch: the exception classes of a row read that failure(message, error) turns into the raised exception. A
    read count that differs from expected raises failure(message, None)."""
    for table in tables:
        name, expected = table["table"], table["expected"]
        if table["rows_of"] is None:
            continue
        try:
            for locator, pairs in table["rows_of"]():
                output.write(json.dumps({"table": name, "locator": locator,
                                         "columns": [[column, value] for column, value in pairs]},
                                        ensure_ascii=False, separators=(",", ":")) + "\n")
                table["read"] += 1
        except catch as error:
            raise failure(f"table {name}, {table['read']} of {expected} rows: {error}", error) from error
        if table["read"] != expected:
            raise failure(f"table {name}, {table['read']} of {expected} rows: count mismatch", None)


def read_row_file(path):
    """Iterator of the lines of the row file path (write_row_file) as dicts, in file order."""
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def _database_rows(connection, table):
    """Iterator of (row locator, [(column, value text)]) of the rows of the database table in key order. A NULL
    value gives no pair."""
    name, key, columns = table["table"], table["key"], table["columns"]
    select = ", ".join(table["key_sql"] + [_quote(column) for column in columns])
    order = ", ".join(table["key_sql"])
    cursor = connection.execute(f"SELECT {select} FROM main.{_quote(name)} ORDER BY {order}")
    while True:
        batch = cursor.fetchmany(DATABASE_BATCH_ROWS)
        if not batch:
            break
        for row in batch:
            yield _row_locator(name, key, row[:len(key)]), [(column, _value_text(value)) for column, value
                                                            in zip(columns, row[len(key):]) if value is not None]
        del batch


class TableReadError(ValueError):
    """A read failure of a table source (CSV, TSV, XLSX, XLS, Parquet, ClaML, JSON or .tabs file)."""


class TableOutputError(Exception):
    """A write failure of the row file of a table source."""


class _TableOutput:
    """Text stream of the row file of a table source: an OSError of a write raises TableOutputError."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text):
        try:
            return self.stream.write(text)
        except OSError as error:
            raise TableOutputError(error_text(error)) from error


def _table_failure(message, error):
    """The exception of a failed table: TableOutputError for a write failure, else TableReadError."""
    return TableOutputError(message) if isinstance(error, TableOutputError) else TableReadError(message)


def _column_names(values):
    """Column names of a header row: the text of each value without spaces at the ends; "column N" (N from 1) for
    an empty value; a repeated title gets its position (_distinct_names)."""
    names = []
    for index, value in enumerate(values, 1):
        text = _cell_text(value)
        names.append(text.strip() if text and text.strip() else f"column {index}")
    return _distinct_names(names)


def _distinct_names(names):
    """names with " (column N)" (N from 1) after the second and each later equal name, so that each column has its
    own name."""
    taken, used, distinct = set(names), set(), []
    for index, name in enumerate(names, 1):
        if name in used:
            while name in taken:
                name += f" (column {index})"
            taken.add(name)
        used.add(name)
        distinct.append(name)
    return distinct


def _cell_text(value):
    """Text of a cell value, or None for no value: None, an empty string, an empty list and an empty dict give None;
    a date, a time or a datetime gives ISO 8601 text; a binary value gives <binary value: N bytes, SHA-256 HEX>; a
    list or a dict gives JSON text; each other value gives str()."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (datetime, date, dt_time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return _value_text(value)
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, default=str) if value else None
    return str(value)


def _xls_cell_text(cell, datemode):
    """Text of an xlrd cell, or None for no value. A date cell gives ISO 8601 text (xlrd.xldate_as_datetime with the
    datemode of the workbook). A number with no fraction gives the text of the integer. A boolean cell gives TRUE or
    FALSE. An error cell gives the Excel error text."""
    import xlrd
    kind, value = cell.ctype, cell.value
    if kind in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return None
    if kind == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(value, datemode).isoformat()
    if kind == xlrd.XL_CELL_NUMBER:
        return str(int(value)) if float(value).is_integer() else repr(float(value))
    if kind == xlrd.XL_CELL_BOOLEAN:
        return "TRUE" if value else "FALSE"
    if kind == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(value, f"#ERROR {value}")
    return _cell_text(value)


def _pairs(columns, texts):
    """[(column, text)] of a row: one pair per text with a value. A text past the last column gets the column name
    "column N" (N from 1)."""
    return [(columns[index] if index < len(columns) else f"column {index + 1}", text)
            for index, text in enumerate(texts) if text is not None and text != ""]


def _table(name, rows, header, rows_of, columns=None):
    """A table for write_row_file. columns: the column names, or None for a table without a list of its columns."""
    table = {"table": name, "rows": rows, "expected": rows, "read": 0, "header": header, "rows_of": rows_of}
    return table if columns is None else dict(table, columns=list(columns))


def _python_tools():
    return {"python": platform.python_version()}


METADATA_HEADER = "metadata: "  # header line of a table with the JSON text of the metadata block (metadata_block)
YAML_MISSING_NOTE = ("not read: metadata block (the lines that start with #): PyYAML is missing; the lines stay CSV "
                     "records")


def _yaml_available():
    try:
        import yaml  # noqa: F401
    except ImportError:
        return False
    return True


def _open_text(src, stated=None):
    """The text stream of the file src with the encoding of text_encoding and each line end as it is."""
    encoding, handler, _ = text_encoding(src, stated)
    return open(src, encoding=encoding, errors=handler, newline="")


def _starts_with_hash(src, stated=None):
    with _open_text(src, stated) as stream:
        return stream.read(1) == "#"


def metadata_block(src, stated=None):
    """(count, metadata) of the metadata block of the delimited file src: the lines at the start of the file that
    start with # (the metadata block of SSSOM/TSV). metadata: the YAML mapping of these lines without the first # of
    each line (PyYAML safe_load). (0, None) when the file has no such lines, when the text is no YAML mapping or when
    PyYAML is missing: the lines then stay CSV records."""
    lines = []
    with _open_text(src, stated) as stream:
        for line in stream:
            if not line.startswith("#"):
                break
            lines.append(line.rstrip("\r\n"))
    if not lines:
        return 0, None
    try:
        import yaml
    except ImportError:
        return 0, None
    try:
        data = yaml.safe_load(textwrap.dedent("\n".join(line[1:] for line in lines)))
    except yaml.YAMLError:
        return 0, None
    if not isinstance(data, dict) or not data:
        return 0, None
    return len(lines), data


class _CsvLines:
    """Iterator of the lines of a text stream for csv.reader. taken holds the lines since the last record, and
    give_back returns lines to the front."""

    def __init__(self, stream):
        self.stream, self.waiting, self.taken = stream, [], []

    def __iter__(self):
        return self

    def __next__(self):
        line = self.waiting.pop() if self.waiting else next(self.stream)
        self.taken.append(line)
        return line

    def give_back(self, lines):
        self.waiting.extend(reversed(lines))


def _unquoted(line, separator):
    """The fields of one line without quotation rules."""
    return next(csv.reader([line], delimiter=separator, quoting=csv.QUOTE_NONE), [])


def _loose_record(lines, separator):
    """The fields of the lines lines by the rules of csv.reader without strict, or None when a cell stays open at the
    end of the lines."""
    reader = csv.reader([*lines, "end"], delimiter=separator)
    fields = next(reader)
    return fields if reader.line_num == len(lines) else None


def _csv_records(src, separator, skip=0, stated=None, marks=None):
    """Iterator of (number, fields) of the CSV records of the file src after the first skip lines (the metadata
    block): number 0 for the first record, then 1 for the next record. A quoted field with a line break gives one
    record. The encoding comes from text_encoding.
    A record whose quotation marks break the rules of CSV keeps its data. A record in one line, or a record of more
    than one line that has the cell count of the first record and whose later lines all have another count, stays one
    record. For each other record, the first line gives one record without quotation rules, and the next line starts
    the next record: a missing closing mark then takes no later row into its cell.
    marks (a dict) takes the line numbers for the gaps of _csv_gaps: loose, open (with the cell count), after (the
    lines after an open line, with their cell count, up to the next line with the count of a row) and joined.
    The limit of the size of a field is the size of the file."""
    limit = csv.field_size_limit()
    csv.field_size_limit(max(limit, Path(src).stat().st_size + 1))
    marks = marks if marks is not None else {}
    try:
        with _open_text(src, stated) as stream:
            for _ in range(skip):
                stream.readline()
            lines, start, number, width, after = _CsvLines(stream), skip + 1, 0, None, False
            reader = csv.reader(lines, delimiter=separator, strict=True)
            while True:
                lines.taken.clear()
                try:
                    fields, broken = next(reader), False
                except StopIteration:
                    return
                except csv.Error:
                    fields, broken = _loose_record(lines.taken, separator), True
                    reader = csv.reader(lines, delimiter=separator, strict=True)
                taken = list(lines.taken)
                many = len(taken) > 1
                counts = [len(_unquoted(line, separator)) for line in taken if line.strip()] if many else []
                if broken and (fields is None or (many and (len(fields) != width or width in counts[1:]))):
                    fields = _unquoted(taken[0], separator)
                    lines.give_back(taken[1:])
                    taken = taken[:1]
                    marks.setdefault("open", []).append((start, len(fields)))
                    after = True
                elif broken:
                    marks.setdefault("loose", []).append((start, start + len(taken) - 1))
                elif many and width is not None and width > 1 and width in counts[1:]:
                    marks.setdefault("joined", []).append((start, start + len(taken) - 1))
                if number == 0:
                    width = len(fields)
                if after and not broken and fields:
                    after = len(fields) != width
                    if after:
                        marks.setdefault("after", []).append((start, len(fields)))
                yield number, fields
                number += 1
                start += len(taken)
    finally:
        csv.field_size_limit(limit)


def _csv_gaps(marks, width):
    """The gap texts of the line numbers marks of _csv_records. width: the cell count of the column names."""
    gaps = []
    if marks.get("open"):
        lines = marks["open"]
        text = ("a quotation mark opens a cell, and no mark closes it by the rules of CSV (lines: "
                f"{number_ranges([line for line, _ in lines])}); each of these lines gives one row that holds the "
                "quotation marks as text")
        other = [f"line {line}: {count}" for line, count in lines if count != width]
        if other:
            text += (f"; the header has {width} cells, and these lines have another count, so their values can stand "
                     f"in a wrong column: {', '.join(other)}")
        if marks.get("after"):
            text += ("; the next lines also have another count, so they can be parts of the open cell, and the row file "
                     f"holds each one as a row: {', '.join(f'line {line}: {count}' for line, count in marks['after'])}")
        gaps.append(text)
    if marks.get("loose"):
        lines = [line for first, last in marks["loose"] for line in range(first, last + 1)]
        text = ("text follows a closing quotation mark inside a cell (lines: "
                f"{number_ranges(lines)}); the row file holds these cells without these quotation marks")
        many = [f"{first}-{last}" for first, last in marks["loose"] if last > first]
        if many:
            text += f"; each of these line ranges gives one row: {', '.join(many)}"
        gaps.append(text)
    if marks.get("joined"):
        gaps.append("a quoted cell holds more than one line, and a later line has the cell count of a row (lines: "
                    f"{', '.join(f'{first}-{last}' for first, last in marks['joined'])}); the row file holds each of "
                    "these line ranges as one row, and the source does not show if the later lines are rows")
    return gaps


def csv_separator(src, skip=0, stated=None):
    """The separator of the delimited file src: tab for the suffix .tsv; for .csv, the separator that csv.Sniffer
    finds in the first CSV_SNIFF_CHARACTERS characters after the first skip lines among CSV_SEPARATORS, else a
    comma."""
    if Path(src).suffix.lower() == ".tsv":
        return "\t"
    with _open_text(src, stated) as stream:
        for _ in range(skip):
            stream.readline()
        sample = stream.read(CSV_SNIFF_CHARACTERS)
    try:
        return csv.Sniffer().sniff(sample, delimiters=CSV_SEPARATORS).delimiter
    except csv.Error:
        return ","


def _delimited_tables(src, parsed=None, stated=None):
    """One table named after the file: the first CSV record after the metadata block (metadata_block) gives the
    column names, each later record with a value is one row. Row locator FILE {"row":N}, N from 1 for the first CSV
    record after the column names; a quoted field with a line break gives one record. A metadata block gives the
    header line "metadata: JSON" (kb/sssom.py table_metadata). A file that starts with # gives the note
    YAML_MISSING_NOTE when PyYAML is missing. The key gaps holds the texts of text_encoding and _csv_gaps."""
    skip, metadata = metadata_block(src, stated)
    separator = csv_separator(src, skip, stated)
    columns, rows, marks = [], 0, {}
    for number, fields in _csv_records(src, separator, skip, stated, marks):
        if number == 0:
            columns = _column_names(fields)
        elif any(field.strip() for field in fields):
            rows += 1

    def rows_of():
        for number, fields in _csv_records(src, separator, skip, stated):
            if number and any(field.strip() for field in fields):
                yield _row_locator(src.name, ["row"], [number]), _pairs(columns, [_cell_text(f) for f in fields])

    header = ["columns: " + ", ".join(columns), "separator: " + json.dumps(separator)]
    if metadata is not None:
        header.append(METADATA_HEADER + json.dumps(metadata, ensure_ascii=False, default=str))
    notes = [YAML_MISSING_NOTE] if skip == 0 and _starts_with_hash(src, stated) and not _yaml_available() else []
    return {"tools": {"csv": platform.python_version()}, "notes": notes,
            "gaps": text_encoding(src, stated)[2] + _csv_gaps(marks, len(columns)),
            "tables": [_table(src.name, rows, header, rows_of, columns)]}


def _cell_name(row, index):
    """Name of a sheet cell, for example C2. row counts from 1 and index from 0."""
    letters, index = "", index + 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row}"


FORMAT_PARTS = re.compile(r'"([^"]*)"|\\(.)|_.|\*.|\[\$([^\]-]*)[^\]]*\]|\[[^\]]*\]|([%‰$€£¥])')


def _format_text(number_format):
    """The number format of a cell when it shows a unit, a percent sign, a currency sign or another word beside the
    number, else None. Signs that only place or separate the number give None."""
    shown = "".join("".join(filter(None, parts)) for parts in FORMAT_PARTS.findall(number_format or ""))
    return number_format if shown.strip(" -+.,:;/()'") else None


def _sheet_tables(names, sheet_rows):
    """(tables, gaps) of a workbook: one table per sheet in workbook order. sheet_rows(name) returns an iterator of
    (sheet row number, [cell text], [(column index, kind, text, place)]). The first row with a text gives the column
    names; each later row with a text or an addition is one row. Row locator SHEET {"row":N} with N the sheet row
    number. The additions of a cell (kind formula, format or comment) give the pair "COLUMN (KIND)" after the pair of
    the cell. A comment in or above the row of the column names gives a line of the table header. gaps: one text per
    sheet with a formula without a stored result (place: the cell or the cell range)."""
    tables, gaps = [], []
    for name in names:
        columns, header_row, rows, formulas, comments, added = None, None, 0, [], [], {}
        for number, texts, additions in sheet_rows(name):
            formulas += [place for _, kind, _, place in additions if kind == "formula"]
            texted = any(text is not None and text.strip() for text in texts)
            if columns is None:
                comments += [f"comment of the cell {_cell_name(number, index)}: {text}"
                             for index, kind, text, _ in additions if kind == "comment"]
                if texted:
                    columns, header_row = _column_names(texts), number
            elif texted or additions:
                rows += 1
                for index, kind, _, _ in additions:
                    if (index, kind) not in added:
                        title = f"{columns[index] if index < len(columns) else f'column {index + 1}'} ({kind})"
                        while title in columns or title in added.values():
                            title += f" (column {index + 1})"
                        added[index, kind] = title

        def rows_of(name=name, columns=columns, header_row=header_row, added=added):
            for number, texts, additions in sheet_rows(name):
                if header_row is None or number <= header_row or not (
                        additions or any(text is not None and text.strip() for text in texts)):
                    continue
                pairs = [(index, 0, pair) for index, text in enumerate(texts)
                         for pair in _pairs(columns, [None] * index + [text])]
                pairs += [(index, 1, (added[index, kind], text)) for index, kind, text, _ in additions]
                yield (_row_locator(name, ["row"], [number]),
                       [pair for _, _, pair in sorted(pairs, key=lambda item: item[:2])])

        columns = [*(columns or []), *added.values()]
        tables.append(_table(name, rows, ["columns: " + ", ".join(columns), f"header row: {header_row}", *comments],
                             rows_of, columns))
        if formulas:
            gaps.append(f"sheet {name}: the file stores no result for the formulas in {', '.join(formulas)}; the row "
                        "file holds the text of each formula below the row of the column names, a formula in or above "
                        "that row has no text there, and the values of these cells are unknown")
    return tables, gaps


def _formula(cell):
    """(text, place) of the openpyxl cell cell that holds a formula. place: the cell range of an array formula or a data
    table, else the name of the cell."""
    value = cell.value
    if isinstance(value, str):
        return value, cell.coordinate
    place = value.ref or cell.coordinate
    if hasattr(value, "text"):
        return f"{value.text} (array formula of {place})", place
    inputs = [name for name in (value.r1, value.r2) if name]
    return f"data table of {place}" + (f", input cells {', '.join(inputs)}" if inputs else ""), place


XLSX_FORMULA = re.compile(rb"<(?:\w+:)?f[\s/>]")


def _xlsx_parts(src):
    """(formulas, comments) of the XLSX file src: True when a worksheet holds a formula element, and True when the file
    holds cell comments."""
    import zipfile
    with zipfile.ZipFile(src) as archive:
        names = archive.namelist()
        formulas = False
        for name in names:
            if formulas or not re.match(r"xl/worksheets/[^/]+\.xml$", name):
                continue
            with archive.open(name) as stream:
                rest = b""
                while block := stream.read(1 << 20):
                    if XLSX_FORMULA.search(rest + block):
                        formulas = True
                        break
                    rest = block[-64:]
        return formulas, any(re.match(r"xl/(threadedC|c)omments", name) for name in names)


def _xlsx_comments(src):
    """{sheet name: {row: [(column index, text)]}} of the cell comments. openpyxl reads no comment in read-only
    mode, so this function loads the workbook whole."""
    import openpyxl
    comments = {}
    book = openpyxl.load_workbook(src)
    try:
        for sheet in book.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.comment is not None and (cell.comment.text or "").strip():
                        comments.setdefault(sheet.title, {}).setdefault(cell.row, []).append(
                            (cell.column - 1, cell.comment.text.strip()))
    finally:
        book.close()
    return comments


def _xlsx_tables(src, parsed=None, stated=None):
    """XLSX reader: openpyxl.load_workbook with read_only and data_only (the stored result of a formula). The reader
    reads each worksheet to its last row: the range that the file states does not limit it, and a value outside that
    range gives a note. Each chartsheet adds the note line "not read: chartsheet NAME". Additions of a cell
    (_sheet_tables): the text of a formula without a stored result, the number format of a number when the format shows
    a unit or another sign (_format_text), and the comment. The value stays the value of the file."""
    import openpyxl
    has_formulas, has_comments = _xlsx_parts(src)
    comments, gaps, outside = {}, [], {}
    if has_comments:
        try:
            comments = _xlsx_comments(src)
        except Exception as error:  # openpyxl raises errors of several unrelated classes
            gaps.append(f"the comments of the cells are unread: {error_text(error)}")

    def open_book(data_only=True):
        return openpyxl.load_workbook(src, read_only=True, data_only=data_only)

    def sheet_rows(name):
        books = [open_book()] + ([open_book(data_only=False)] if has_formulas else [])
        try:
            sheets = [book[name] for book in books]
            last_row, last_column = sheets[0].max_row, sheets[0].max_column
            for sheet in sheets:
                sheet.reset_dimensions()
            noted = dict(comments.get(name, {}))
            formula_rows = sheets[1].iter_rows() if has_formulas else iter(())
            number = 0
            for number, cells in enumerate(sheets[0].iter_rows(), 1):
                texts = [_cell_text(cell.value) for cell in cells]
                additions = []
                for index, cell in enumerate(next(formula_rows, ())):
                    # The data type str without a value is the stored result "" of a formula.
                    if cell.data_type == "f" and cells[index].value is None and cells[index].data_type != "str":
                        text, place = _formula(cell)
                        additions.append((index, "formula", text, place))
                for index, cell in enumerate(cells):
                    if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                        if shown := _format_text(cell.number_format):
                            additions.append((index, "format", shown, None))
                    if cell.value is not None and last_row and last_column \
                            and (number > last_row or index >= last_column):
                        outside[name] = (_cell_name(last_row, last_column - 1), _cell_name(number, index))
                additions += [(index, "comment", text, None) for index, text in noted.pop(number, [])]
                yield number, texts, additions
            for number in sorted(row for row in noted if row > number):
                yield number, [], [(index, "comment", text, None) for index, text in noted[number]]
        finally:
            for book in books:
                book.close()

    book = open_book()
    try:
        names = [sheet.title for sheet in book.worksheets]
        notes = [f"not read: chartsheet {sheet.title}" for sheet in book.chartsheets]
    finally:
        book.close()
    tables, formula_gaps = _sheet_tables(names, sheet_rows)
    notes += [f"sheet {name}: the file states {stated_cell} as the last cell; the reader read the values up to {last}"
              for name, (stated_cell, last) in outside.items()]
    return {"tools": {"openpyxl": openpyxl.__version__}, "notes": notes, "gaps": gaps + formula_gaps, "tables": tables}


def _xls_tables(src, parsed=None, stated=None):
    """XLS reader: xlrd.open_workbook with on_demand; the reader loads one sheet at a time. Additions of a cell
    (_sheet_tables): the number format of a number (_format_text) and the comment. A workbook whose formats xlrd cannot
    read gives its values and one gap."""
    import xlrd
    gaps = []

    def open_book(formats=True):
        return xlrd.open_workbook(str(src), on_demand=True, formatting_info=formats)

    def number_format(book, sheet, row, column):
        try:
            return book.format_map[book.xf_list[sheet.cell_xf_index(row, column)].format_key].format_str
        except (IndexError, KeyError):
            return None

    def sheet_rows(name):
        book = open_book(not gaps)
        try:
            sheet = book.sheet_by_name(name)
            noted = {}
            for (row, column), note in sorted(getattr(sheet, "cell_note_map", {}).items()):
                if (note.text or "").strip():
                    noted.setdefault(row, []).append((column, "comment", note.text.strip(), None))
            for index in range(max(sheet.nrows, *(row + 1 for row in noted)) if noted else sheet.nrows):
                cells = sheet.row(index) if index < sheet.nrows else []
                additions = [(column, "format", shown, None) for column, cell in enumerate(cells)
                             if cell.ctype == xlrd.XL_CELL_NUMBER and not gaps
                             and (shown := _format_text(number_format(book, sheet, index, column)))]
                yield index + 1, [_xls_cell_text(cell, book.datemode) for cell in cells], \
                    additions + noted.get(index, [])
        finally:
            book.release_resources()

    try:
        book = open_book()
        names = list(book.sheet_names())
        for name in names:
            book.sheet_by_name(name)
    except Exception as error:  # xlrd raises errors of several unrelated classes
        book = open_book(False)
        names = list(book.sheet_names())
        gaps.append(f"the number formats of the cells are unread: {error_text(error)}; a unit or a percent sign of a "
                    "format is absent from the row file")
    finally:
        if "book" in locals():
            book.release_resources()
    tables, _ = _sheet_tables(names, sheet_rows)
    return {"tools": {"xlrd": xlrd.__version__}, "notes": [], "gaps": gaps, "tables": tables}


def _parquet_tables(src, parsed=None, stated=None):
    """Parquet reader: one table named after the file, the columns of the schema, the schema text in the table
    header, batches of DATABASE_BATCH_ROWS rows (ParquetFile.iter_batches of pyarrow). Row locator FILE {"row":N},
    N from 1. A null value gives no pair."""
    import pyarrow
    import pyarrow.parquet as parquet
    source = parquet.ParquetFile(str(src))
    try:
        rows, schema = source.metadata.num_rows, str(source.schema_arrow)
        columns = _distinct_names(source.schema_arrow.names)
    finally:
        source.close()

    def rows_of():
        reader = parquet.ParquetFile(str(src))
        try:
            number = 0
            for batch in reader.iter_batches(batch_size=DATABASE_BATCH_ROWS):
                values = [column.to_pylist() for column in batch.columns]
                for index in range(batch.num_rows):
                    number += 1
                    yield (_row_locator(src.name, ["row"], [number]),
                           _pairs(columns, [_cell_text(column[index]) for column in values]))
                del values
        finally:
            reader.close()

    return {"tools": {"pyarrow": pyarrow.__version__}, "notes": [],
            "tables": [_table(src.name, rows, schema.split("\n"), rows_of, columns)]}


def _tabs_lines(src, stated=None):
    """Iterator of (block index, fields) of the .tabs file src: fields None for the header line of a block. A line
    that starts with < starts a block. Encoding: text_encoding; separator ;. TableReadError for a row before the first
    header line."""
    block = -1
    with _open_text(src, stated) as stream:
        for number, line in enumerate(stream, 1):
            line = line.rstrip("\r\n")
            if not line.strip():
                continue
            if line.startswith("<"):
                block += 1
                yield block, None, _distinct_names([field.strip().strip("<>").strip() for field in line.split(";")])
            elif block < 0:
                raise TableReadError(f"line {number}: a row before the first header line")
            else:
                yield block, line.split(";"), None


def tabs_table_name(index):
    """The table name of block index (from 0) of a .tabs file: file, codes, then block K (K from 3)."""
    return TABS_TABLE_NAMES[index] if index < len(TABS_TABLE_NAMES) else f"block {index + 1}"


def _tabs_tables(src, parsed=None, stated=None):
    """.tabs reader. The fields of a header line without <, > and spaces at the ends give the column names. Each
    later line until the next header line is one row. Row locator BLOCK {"row":N}, N from 1 in the block. A block
    with a column TABS_CODE_COLUMN gets the row locator BLOCK {"code":CODE} when each code of the block is unique,
    else BLOCK {"code":CODE,"row":N}."""
    blocks = []
    for index, fields, columns in _tabs_lines(src, stated):
        if columns is not None:
            blocks.append({"columns": columns, "rows": 0, "codes": set(), "unique": True})
            continue
        block = blocks[index]
        block["rows"] += 1
        if TABS_CODE_COLUMN in block["columns"]:
            position = block["columns"].index(TABS_CODE_COLUMN)
            code = fields[position] if position < len(fields) else None
            if code in block["codes"]:
                block["unique"] = False
            block["codes"].add(code)

    def rows_of(wanted):
        columns = blocks[wanted]["columns"]
        position = columns.index(TABS_CODE_COLUMN) if TABS_CODE_COLUMN in columns else None
        name, number = tabs_table_name(wanted), 0
        for index, fields, header in _tabs_lines(src, stated):
            if index != wanted or header is not None:
                continue
            number += 1
            if position is None:
                locator = _row_locator(name, ["row"], [number])
            else:
                code = fields[position] if position < len(fields) else None
                keys = ["code"] if blocks[wanted]["unique"] else ["code", "row"]
                locator = _row_locator(name, keys, [code, number])
            yield locator, _pairs(columns, [_cell_text(field.strip()) for field in fields])

    tables = [_table(tabs_table_name(index), block["rows"], ["columns: " + ", ".join(block["columns"])],
                     lambda index=index: rows_of(index), block["columns"]) for index, block in enumerate(blocks)]
    return {"tools": _python_tools(), "notes": [], "gaps": text_encoding(src, stated)[2], "tables": tables}


class _StopScan(Exception):
    pass


def _tag_name(tag):
    """The local name of an XML tag: the tag without its namespace."""
    return tag.rsplit("}", 1)[-1]


def _claml_scan(src, root_only=False):
    """One pass of pyexpat over the XML file src with no DTD load and no entity expansion: an entity declaration
    raises TableReadError. Returns {root, root_attributes, counts ({tag: count of the children of the root}), notes
    (the lines of the Meta, Identifier and Title children of the root), marks ({UsageKind name: mark}), repeated
    (the tables of CLAML_TABLES with a repeated or a missing locator value)}. With root_only, the scan stops at the
    root element, and an entity declaration before the root element raises no error: Expat expands no entity of
    the internal subset before the root element starts."""
    from xml.parsers import expat
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    state = {"depth": 0, "root": None, "root_attributes": {}, "counts": {}, "notes": [], "title": None,
             "marks": {}, "repeated": set()}
    keys, seen = dict(CLAML_TABLES), {tag: set() for tag, _ in CLAML_TABLES}

    def start(name, attributes):
        if state["depth"] == 0:
            state["root"], state["root_attributes"] = name, dict(attributes)
            if root_only:
                raise _StopScan()
        elif name == "UsageKind" and attributes.get("name"):
            state["marks"][attributes["name"]] = attributes.get("mark") or ""
        if state["depth"] == 1:
            state["counts"][name] = state["counts"].get(name, 0) + 1
            if name in keys:
                values = tuple(attributes.get(attribute) for _, attribute in keys[name])
                if None in values or values in seen[name]:
                    state["repeated"].add(name)
                seen[name].add(values)
            if name == "Meta" and attributes.get("value"):
                state["notes"].append(f"Meta {attributes.get('name')}: {attributes.get('value')}")
            elif name == "Identifier":
                state["notes"].append("Identifier: " + ", ".join(f"{k} {v}" for k, v in attributes.items()))
            elif name == "Title":
                state["title"] = {"attributes": dict(attributes), "text": []}
        state["depth"] += 1

    def end(name):
        state["depth"] -= 1
        if state["depth"] == 1 and name == "Title" and state["title"] is not None:
            title = state["title"]
            details = ", ".join(f"{k} {v}" for k, v in title["attributes"].items())
            text = " ".join("".join(title["text"]).split())
            state["notes"].append(f"Title: {text}" + (f" ({details})" if details else ""))
            state["title"] = None

    def characters(data):
        if state["title"] is not None:
            state["title"]["text"].append(data)

    def entity(*arguments):
        if not root_only:
            raise TableReadError(f"the file declares the entity {arguments[0]}")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler, parser.EntityDeclHandler = characters, entity
    try:
        with open(src, "rb") as stream:
            parser.ParseFile(stream)
    except _StopScan:
        pass
    return state


def claml_root(src):
    """True when the root element of the XML file src is CLAML_ROOT."""
    return _claml_scan(src, root_only=True)["root"] == CLAML_ROOT


def _label_text(element, marks):
    """Text of a ClaML Label: the text of the element and of each child element, spaces collapsed. One space
    separates each child element of CLAML_BLOCK_TAGS. A Reference keeps its text, with the mark of its usage
    (marks: {UsageKind name: mark}), in parentheses for the class "in brackets", with one space on each side. A Term
    of class tab gives one space."""
    parts = []

    def walk(node):
        if node.text:
            parts.append(node.text)
        for child in node:
            tag = _tag_name(child.tag)
            if tag == "Reference":
                text = "".join(child.itertext()) + marks.get(child.get("usage"), "")
                parts.append(f" ({text}) " if "in brackets" in (child.get("class") or "") else f" {text} ")
            elif tag == "Term" and child.get("class") == "tab":
                parts.append(" ")
            else:
                block = tag in CLAML_BLOCK_TAGS
                parts.append(" " if block else "")
                walk(child)
                parts.append(" " if block else "")
            if child.tail:
                parts.append(child.tail)

    walk(element)
    return " ".join("".join(parts).split())


def _claml_pairs(element, marks):
    """[(column, text)] of a ClaML Class, ModifierClass or Modifier element, in document order: kind and usage
    (attributes), one pair per SuperClass, SubClass, ModifiedBy and ExcludeModifier (its code), per Meta (Meta NAME)
    and per Label of a Rubric (column "Rubric KIND (LANG)"). marks: {UsageKind name: mark} (_label_text)."""
    pairs = [(name, element.get(name)) for name in ("kind", "usage") if element.get(name)]
    for child in element:
        tag = _tag_name(child.tag)
        if tag in CLAML_CODE_CHILDREN:
            pairs.append((tag, child.get("code")))
        elif tag == "Meta":
            pairs.append((f"Meta {child.get('name')}", child.get("value")))
        elif tag == "Rubric":
            for label in child:
                if _tag_name(label.tag) != "Label":
                    continue
                language = label.get(XML_LANG)
                column = f"Rubric {child.get('kind')}" + (f" ({language})" if language else "")
                pairs.append((column, _label_text(label, marks)))
    return [(column, text) for column, text in pairs if text]


def _claml_tables(src, parsed=None, stated=None):
    """ClaML reader. A pyexpat pass checks the file (no entity declaration), counts the rows and reads Meta,
    Identifier and Title into the notes. Then xml.etree.ElementTree.iterparse reads each table in one more pass.
    Tables: Modifier (row locator Modifier {"code":CODE}), ModifierClass (row locator ModifierClass
    {"modifier":M,"code":CODE}) and Class (row locator Class {"code":CODE}). A table with a repeated or a missing
    locator value gives each row the key row (N from 1 in the table) after its keys."""
    from xml.etree import ElementTree
    scan = _claml_scan(src)
    if scan["root"] != CLAML_ROOT:
        raise TableReadError("no ClaML root element")

    def rows_of(wanted, keys):
        depth, root, number = 0, None, 0
        names = [key for key, _ in keys] + (["row"] if wanted in scan["repeated"] else [])
        for event, element in ElementTree.iterparse(str(src), events=("start", "end")):
            if event == "start":
                if root is None:
                    root = element
                depth += 1
                continue
            depth -= 1
            if depth != 1:
                continue
            if _tag_name(element.tag) == wanted:
                number += 1
                values = [element.get(attribute) for _, attribute in keys] + [number]
                yield _row_locator(wanted, names, values), _claml_pairs(element, scan["marks"])
            root.clear()

    tables = [_table(tag, scan["counts"].get(tag, 0), [f"element: {tag}"],
                     lambda tag=tag, keys=keys: rows_of(tag, keys)) for tag, keys in CLAML_TABLES]
    notes = [f"ClaML version: {scan['root_attributes'].get('version')}"] + scan["notes"]
    return {"tools": {"xml.etree.ElementTree": platform.python_version()},
            "notes": notes, "tables": tables}


NOT_PARSED = object()  # parsed value of table_class when the reader of table_rows reads the file itself
JSON_NO_TABLE = "no list of objects"  # class_reason of a .json file that gives no table (_json_layout)
JSON_TYPES = ((bool, "boolean"), (dict, "object"), (list, "list"), (str, "string"), ((int, float), "number"))


class _RepeatedKeys(dict):
    """A JSON object with a repeated key: each key holds its last value; repeated lists each repeated key once."""
    __slots__ = ("repeated",)


def _json_object(pairs):
    """object_pairs_hook of read_json_source: the dict of the pairs with the last value of a repeated key. An object
    with a repeated key gives a _RepeatedKeys."""
    record = dict(pairs)
    if len(record) == len(pairs):
        return record
    seen, repeated = set(), []
    for key, _ in pairs:
        if key in seen and key not in repeated:
            repeated.append(key)
        seen.add(key)
    record = _RepeatedKeys(record)
    record.repeated = repeated
    return record


class _JsonNumber(float):
    """A JSON number with a fraction or an exponent, NaN, Infinity, -Infinity or a text of _json_integer. text: the text
    of the source."""
    __slots__ = ("text",)

    def __new__(cls, text):
        number = super().__new__(cls, text)
        number.text = text
        return number


LONE_SURROGATE = re.compile(r"\\\\|\\u[dD][89abAB][0-9a-fA-F]{2}\\u[dD][c-fC-F][0-9a-fA-F]{2}|"
                            r"\\(u[dD][89a-fA-F][0-9a-fA-F]{2})")


def _json_integer(text):
    """The integer of the JSON text text. An integer whose value does not give the text back, for example -0 or a text
    above the digit limit of int(), gives a _JsonNumber with the text."""
    try:
        number = int(text)
        return number if str(number) == text else _JsonNumber(text)
    except ValueError:
        return _JsonNumber(text)


def read_json_source(src, stated=None):
    """(data, gaps) of the file src: the JSON value and the gap texts of the reader. The encoding comes from
    text_encoding. JSON text that does not parse raises. A number keeps the text of the source (_JsonNumber). An
    escape of half a surrogate pair stands for no character: the value holds the six characters of the escape. A
    repeated key of an object keeps its last value (_json_object)."""
    encoding, handler, gaps = text_encoding(src, stated)
    with open(src, encoding=encoding, errors=handler) as stream:
        text = stream.read()
    lines = []

    def escaped(match):
        if match.group(1) is None:
            return match.group()
        lines.append(text.count("\n", 0, match.start()) + 1)
        return "\\\\" + match.group(1)

    data = json.loads(LONE_SURROGATE.sub(escaped, text), object_pairs_hook=_json_object, parse_constant=_JsonNumber,
                      parse_float=_JsonNumber, parse_int=_json_integer)
    if lines:
        gaps.append("an escape of half a surrogate pair names no character (lines: "
                    f"{number_ranges(sorted(set(lines)))}); the value holds the text of the escape, and the character is "
                    "unknown")
    names = {}
    for path, number in _json_numbers(data, ""):
        if not math.isfinite(number):
            names.setdefault(number.text, []).append(path or "the file")
    gaps += [f"the value {name} is no number of JSON or is outside the range of a 64-bit number, at {', '.join(places)}; "
             "the row file holds its text, and no calculation can use it as a number" for name, places in names.items()]
    return data, gaps


def _json_numbers(value, path):
    """Iterator of (path, number) of each _JsonNumber of the JSON value value. A position in a list counts from 1."""
    if isinstance(value, _JsonNumber):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _json_numbers(item, f"{path}.{_json_key(key)}" if path else _json_key(key))
    elif isinstance(value, list):
        for position, item in enumerate(value, 1):
            yield from _json_numbers(item, f"{path}[{position}]")


def _json_dump(value):
    """JSON text of value with the source text of each _JsonNumber."""
    if isinstance(value, _JsonNumber):
        return value.text
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(key, ensure_ascii=False)}: {_json_dump(item)}"
                               for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(_json_dump, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def _json_text(value):
    """Text of a JSON scalar value, or None for null and an empty string: true and false in lower case, a number
    as its text in the source, a string as it is."""
    if value is None or value == "":
        return None
    return value if isinstance(value, str) else _json_dump(value)


def _json_key(key):
    """Part of a key path for the JSON key key: a backslash gives \\\\ and a dot gives \\., so that a dot without a
    backslash separates two keys of the path."""
    return key.replace("\\", "\\\\").replace(".", "\\.")


def _json_type(value):
    """JSON type name of value: null, boolean, object, list, string or number."""
    if value is None:
        return "null"
    return next(name for kind, name in JSON_TYPES if isinstance(value, kind))


def _json_scalar(value):
    """True for a string, a number, true and false."""
    return isinstance(value, (str, int, float))


def _list_kind(items):
    """Table kind of the JSON list items: object when an item is an object, else value when an item is a string, a
    number, true or false, else None (no table)."""
    if any(isinstance(item, dict) for item in items):
        return "object"
    if any(_json_scalar(item) for item in items):
        return "value"
    return None


def _row_item(kind, item):
    """True when the item gives a row of a table of the kind (_list_kind)."""
    return isinstance(item, dict) if kind == "object" else _json_scalar(item)


def _repeated_notes(record, path, notes, seen):
    """Append the note line "repeated key KEY at PATH" for each repeated key of the JSON object record
    (_RepeatedKeys), once per path and key (seen)."""
    for key in getattr(record, "repeated", ()):
        if (path, key) not in seen:
            seen.add((path, key))
            notes.append(f"repeated key {key} at {path}")


def _json_pairs(record, prefix="", visit=None):
    """[(column, text)] of a JSON object record: the key path of each scalar value (_json_key, parts joined by a
    dot); a nested object adds its keys to the path; a nested list gives one column with its JSON text. A null value
    and an empty string give no pair. visit(object, prefix): a call for record and each nested object."""
    if visit is not None:
        visit(record, prefix)
    pairs = []
    for key, value in record.items():
        path = prefix + _json_key(key)
        if isinstance(value, dict):
            pairs.extend(_json_pairs(value, path + ".", visit))
            continue
        text = _json_dump(value) if isinstance(value, list) and value else (
            None if isinstance(value, list) else _json_text(value))
        if text is not None:
            pairs.append((path, text))
    return pairs


def _json_lists(data, prefix, lists, notes, seen):
    """Walk the JSON object data: each list with a table kind (_list_kind) goes to lists as (key path, list, kind).
    A nested object adds its keys to the path. An empty list gives the note line "PATH: []", another list without a
    table the note line "not read: PATH (list without an object or a scalar value)", a scalar value the note line
    "PATH: TEXT"."""
    for key, value in data.items():
        path = prefix + _json_key(key)
        kind = _list_kind(value) if isinstance(value, list) else None
        if kind is not None:
            lists.append((path, value, kind))
        elif isinstance(value, dict):
            _repeated_notes(value, path, notes, seen)
            _json_lists(value, path + ".", lists, notes, seen)
        elif isinstance(value, list):
            notes.append(f"{path}: []" if not value else
                         f"not read: {path} (list without an object or a scalar value)")
        else:
            text = _json_text(value)
            if text is not None:
                notes.append(f"{path}: {text}")


def _json_layout(data, name):
    """(lists, notes, seen) of the JSON value data of the file name: a top-level list with a table kind gives the
    table name; a top-level object gives each list of _json_lists. seen: the (path, key) of each note line of a
    repeated key."""
    lists, notes, seen = [], [], set()
    if isinstance(data, list):
        kind = _list_kind(data)
        if kind is not None:
            lists.append((name, data, kind))
    elif isinstance(data, dict):
        _repeated_notes(data, name, notes, seen)
        _json_lists(data, "", lists, notes, seen)
    return lists, notes, seen


def _json_rows(name, items, kind):
    """Iterator of (row locator, [(column, text)]) of the list items of the table name: one row per item of the
    table kind (_row_item), with N the position of the item in the list. An object gives _json_pairs, a scalar value
    the column value."""
    for number, item in enumerate(items, 1):
        if not _row_item(kind, item):
            continue
        if kind == "object":
            pairs = _json_pairs(item)
        else:
            text = _json_text(item)
            pairs = [] if text is None else [("value", text)]
        yield _row_locator(name, ["row"], [number]), pairs


def _json_tables(src, parsed=NOT_PARSED, stated=None):
    """Generic JSON reader (no fixed schema). A list gives a table when an item is an object (one row per object) or
    else when an item is a string, a number, true or false (one row per such value, column value). A top-level list
    gives one table named after the file. A top-level object gives one table per such list that it holds, also in a
    nested object; the table name is the key path of the list (_json_key: a dot inside a key gives \\., a backslash
    \\\\). Each row has the row locator TABLE {"row":N}, N the position of the item in the list, from 1. Each other
    item of the list gives the note line "not read: item N of TABLE (TYPE)". Columns: _json_pairs. The header of a
    table holds the line "columns: ..." with the column names in the order of their first row. A repeated key gives
    the note line "repeated key KEY at PATH" (PATH: the file name for the top-level object, the table name for a row).
    Each value of a top-level object outside a table gives one note line (_json_lists). A file without a table gives
    the note line "not read: no list of objects"; table_class gives it the class_reason JSON_NO_TABLE.
    The rows come from a generator at write time (_json_rows); a first pass keeps only the column names."""
    data, gaps = read_json_source(src, stated) if parsed is NOT_PARSED else parsed
    lists, notes, seen = _json_layout(data, src.name)
    if not lists:
        notes.append("not read: " + JSON_NO_TABLE)
    tables = []
    for name, items, kind in lists:
        columns, count = {}, 0

        def visit(record, prefix, name=name):
            _repeated_notes(record, name + ("." + prefix[:-1] if prefix else ""), notes, seen)

        for number, item in enumerate(items, 1):
            if not _row_item(kind, item):
                notes.append(f"not read: item {number} of {name} ({_json_type(item)})")
                continue
            count += 1
            if kind == "object":
                columns.update(dict.fromkeys(column for column, _ in _json_pairs(item, "", visit)))
            elif _json_text(item) is not None:
                columns["value"] = None
        tables.append(_table(name, count, ["columns: " + ", ".join(columns)],
                             lambda name=name, items=items, kind=kind: _json_rows(name, items, kind), columns))
    return {"tools": {"json": platform.python_version()}, "notes": notes, "gaps": gaps, "tables": tables}


# Revision of the reader of a suffix. kept_entry reads a source again when its manifest entry names another revision.
READER_REVISIONS = {suffix: 3 if suffix in (".csv", ".tsv", ".json") else 2
                    for suffix in (*TABLE_SUFFIXES, *TEXT_SUFFIXES) if suffix != ".xml"}


def reader_state(src, item):
    """The value of the manifest key reader of the source file src: the revision of its reader and the key encoding of
    the source list entry item. None for a suffix without a revision."""
    revision = READER_REVISIONS.get(Path(src).suffix.lower())
    return revision and {"revision": revision, "encoding": item.get("encoding")}


TABLE_READERS = {".csv": _delimited_tables, ".tsv": _delimited_tables, ".xlsx": _xlsx_tables, ".xls": _xls_tables,
                 ".parquet": _parquet_tables, ".tabs": _tabs_tables, ".xml": _claml_tables,
                 ".json": _json_tables}


def table_class(src, stated=None):
    """(parsed, class_reason) of a table source src. An .xml file without the ClaML root element gets the reason
    "no ClaML root element". A .json file without a table (_json_layout: a top-level scalar, null, [], {}, a list of
    lists) gets the reason JSON_NO_TABLE. parsed holds the JSON value and the gap texts of a .json file with a table
    (read_json_source), else NOT_PARSED. A read error of the file raises: a .json file that does not parse gives
    the invalid source mark "read failed: ..."."""
    suffix = Path(src).suffix.lower()
    if suffix == ".xml":
        return NOT_PARSED, None if claml_root(src) else "no ClaML root element"
    if suffix == ".json":
        parsed = read_json_source(src, stated)
        if not _json_layout(parsed[0], Path(src).name)[0]:
            return NOT_PARSED, JSON_NO_TABLE
        return parsed, None
    return NOT_PARSED, None


def table_rows(src, target, parsed=NOT_PARSED, stated=None):
    """Write the row file target (write_row_file) of the table source src (TABLE_READERS by suffix). Returns (tables,
    tools, notes, gaps): tables is the list {table, rows, read, header, columns}, tools the library and its version,
    notes the lines of the file that no table holds, gaps the texts of the data that the reader could not read or
    that the source leaves open. stated: the key encoding of the source list entry. Publish the file only after
    each table matches its row count; else raise
    TableReadError and keep target as it was. An OSError of the output file raises TableOutputError."""
    src = Path(src)
    try:
        spec = TABLE_READERS[src.suffix.lower()](src, parsed, stated)
    except OSError as error:
        raise TableReadError(error_text(error)) from error
    try:
        _publish(target, lambda output: write_row_file(_TableOutput(output), spec["tables"], (Exception,),
                                                       _table_failure))
    except OSError as error:
        raise TableOutputError(error_text(error)) from error
    tables = [{key: table[key] for key in ("table", "rows", "read", "header", "columns") if key in table}
              for table in spec["tables"]]
    return tables, spec["tools"], spec["notes"], spec.get("gaps", [])


def error_text(error):
    """Text of an exception for the reason of the invalid source mark: its message, else its class name."""
    text = " ".join(str(error).split())
    return text if text else type(error).__name__


def kb_extractions(folder):
    """The folder of the Docling extractions of the knowledge base of the KB folder folder: the key extractions of
    the file KB_FILE in folder. The key holds a path relative to folder, for example ../../sources/<kb> for
    kb/<kb>/kb.json. Returns the absolute path without the parts "..". The path keeps each symbolic link, so that
    record_extractions writes a location relative to the folder of the source list. When the file or the key does
    not exist, the function returns the default folder $PWD/_local/sources/NAME (DEFAULT_EXTRACTIONS): $PWD is the
    current working directory and NAME is the name of folder. ValueError when the key holds no non-empty string."""
    path = Path(folder) / KB_FILE
    values = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    value = values.get("extractions")
    if value is None:
        return Path.cwd().joinpath(*DEFAULT_EXTRACTIONS, Path(folder).absolute().name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path}: the key extractions holds no folder path")
    return Path(os.path.normpath(Path(folder).absolute() / value))


def has_extractions_key(folder):
    """True when the file KB_FILE in the KB folder folder holds the key extractions, else False."""
    path = Path(folder) / KB_FILE
    return path.is_file() and json.loads(path.read_text(encoding="utf-8")).get("extractions") is not None


def _listed_entries(source_list, ids):
    """The entries of the source list. ValueError for an id of ids that the list does not hold."""
    entries = acquire.read_source_list(source_list)
    missing = sorted(set(ids) - {entry["id"] for entry in entries})
    if missing:
        raise ValueError(f"{source_list}: no entry with the id {', '.join(missing)}")
    return entries


def record_extractions(source_list, documents, extractions):
    """Copy each DoclingDocument file of documents ({source id: file}) to EXTRACTIONS/<id>.json and write the location
    of the copy into the key extraction of the entry of the source list: the path relative to the folder of the
    source list. The other entries and keys stay: the function reads the list again after the copies, and holds
    acquire.source_list_lock from that read to the write. Returns {source id: location}. ValueError for an id that the
    source list does not hold."""
    _listed_entries(source_list, documents)
    folder = Path(extractions).absolute()
    folder.mkdir(parents=True, exist_ok=True)
    list_dir = Path(source_list).absolute().parent
    locations = {}
    for source_id, document in documents.items():
        target = folder / f"{source_id}.json"
        try:
            with tempfile.TemporaryDirectory(dir=folder) as staging:
                pending = Path(staging) / target.name
                shutil.copyfile(document, pending)
                if sha256_file(pending) != sha256_file(document):
                    raise OSError("copy digest mismatch")
                pending.replace(target)
        except OSError as error:
            raise OSError(f"copy output failed for {source_id} at {target}: {error}") from error
        locations[source_id] = os.path.relpath(target, list_dir)
    try:
        with acquire.source_list_lock(source_list):
            entries = _listed_entries(source_list, documents)
            for entry in entries:
                if entry["id"] in locations:
                    entry["extraction"] = locations[entry["id"]]
            acquire.write_source_list(source_list, entries)
    except OSError as error:
        raise OSError(f"registration failed for {list(documents)} at {source_list}: {error}") from error
    return locations


def append_log_line(out_dir, record):
    """Append the dict record as one line to OUT/EXTRACT_LOG and flush it to the file."""
    with (Path(out_dir) / EXTRACT_LOG).open("a", encoding="utf-8") as stream:
        stream.write(paths.dumps(record, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def log_invalid_source(out_dir, entry_id, path, reason, run=None):
    """Append the invalid source mark of the entry entry_id to OUT/EXTRACT_LOG, and one line of an error of the whole
    file to the error document OUT/errors.jsonl (kb/error_document.py, step extract). run: the start time of the run
    (key run of the line). Returns the line of OUT/EXTRACT_LOG as a dict."""
    record = {"time": datetime.now(timezone.utc).isoformat(), "id": entry_id, "path": str(path),
              "status": acquire.INVALID_SOURCE, "reason": reason, "run": run}
    append_log_line(out_dir, record)
    error_document.append(out_dir, "extract", entry_id, [(None, reason or acquire.INVALID_SOURCE)])
    return record


def log_extracted(out_dir, entry, path, run):
    """Append the log line of the finished conversion of the manifest entry entry to OUT/EXTRACT_LOG: keys time, id,
    path, "status": EXTRACTED, reason null, run and entry. Returns the line as a dict."""
    record = {"time": datetime.now(timezone.utc).isoformat(), "id": entry["id"], "path": str(path),
              "status": EXTRACTED, "reason": None, "run": run, "entry": entry}
    append_log_line(out_dir, record)
    return record


def save_damaged_log(out_dir, damage):
    """Save byte-exact evidence before replacing a log that contains a damaged record."""
    with (Path(out_dir) / "extract-log.damage.jsonl").open("a", encoding="utf-8") as stream:
        for record in damage:
            stream.write(json.dumps(record) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _log_entry(record):
    if not isinstance(record, dict):
        raise ValueError("expected an object")
    ident = record.get("id")
    if not isinstance(ident, str) or not ident or Path(ident).name != ident:
        raise ValueError("invalid id")
    if not _run_time(record.get("time")) or not _run_time(record.get("run")):
        raise ValueError("invalid timestamp")
    if record.get("status") == acquire.INVALID_SOURCE:
        return
    entry = record.get("entry")
    if (record.get("status") != EXTRACTED or not isinstance(entry, dict) or entry.get("id") != ident
            or not isinstance(entry.get("file"), str) or not isinstance(entry.get("metadata"), dict)
            or entry.get("class") not in ("structured", "docling", "unsupported")
            or not re.fullmatch("[a-f0-9]{64}", str(entry.get("source_sha256")))):
        raise ValueError("invalid status or conversion identity")
    for field in ("pdf", "pdf_content", "source_metadata", "database", "database_gaps"):
        if field in entry and not isinstance(entry[field], dict):
            raise ValueError(f"invalid {field} object")
    if "pdf" in entry and type(entry["pdf"].get("pages")) is not int:
        raise ValueError("invalid PDF page count")
    if "pdf_content" in entry and not all(isinstance(entry["pdf_content"].get(key), str)
                                          for key in ("path", "sha256")):
        raise ValueError("invalid PDF content reference")
    for tables, keys in ((entry.get("table", []), ("read", "rows")),
                         (entry.get("database", {}).get("tables", []), ("read", "rows", "key")),
                         (entry.get("database_gaps", {}).get("truncated_tables", []), ("read", "rows", "table"))):
        if not isinstance(tables, list) or any(not isinstance(row, dict) or not set(keys) <= row.keys()
                                                for row in tables):
            raise ValueError("invalid extraction table summary")
        for row in tables:
            if "header" in row and row["header"] is not None and (
                    not isinstance(row["header"], list) or not all(isinstance(v, str) for v in row["header"])):
                raise ValueError("invalid table header")
    if "database_gaps" in entry:
        names = entry["database_gaps"].get("tables_without_row_key", [])
        if not isinstance(names, list) or not all(isinstance(v, str) for v in names):
            raise ValueError("invalid table names")
    if "metadata_error" in entry and not isinstance(entry["metadata_error"], str):
        raise ValueError("invalid metadata error")
    for field, folder, ext in (("docling", DOCLING_DIR, ".json"), ("rows", ROWS_DIR, ".jsonl")):
        if entry.get(field) is not None and (
                entry[field] != str(Path(folder) / (ident + ext))
                or not re.fullmatch("[a-f0-9]{64}", str(entry.get(field + "_sha256")))):
            raise ValueError("invalid output path or digest")


def check_log(out_dir):
    """Keep good records on both sides of damaged bytes, including an unterminated valid record."""
    path = Path(out_dir) / EXTRACT_LOG
    if not path.is_file():
        return []
    valid, damage, raw = [], [], []
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            try:
                record = json.loads(line.decode("utf-8"))
                _log_entry(record)
            except (TypeError, ValueError, RecursionError) as error:
                damage.append(dict(line=number, reason=error_text(error),
                                   kind="damaged-record" if line.endswith(b"\n") else "truncated-tail",
                                   bytes=base64.b64encode(line).decode("ascii")))
            else:
                valid.append(record)
                raw.append(line)
    if damage:
        save_damaged_log(out_dir, damage)
    if damage or (raw and not raw[-1].endswith(b"\n")):
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temp = Path(folder) / path.name
            temp.write_bytes(b"".join(raw).rstrip(b"\n") + (b"\n" if raw else b""))
            temp.replace(path)
    return valid


def _run_time(value):
    """The datetime of the run value value, or None when value is no ISO 8601 time."""
    try:
        time = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return time if time is not None and time.tzinfo is not None else None


def stopped_run_entries(lines, manifest_run):
    """{id: entry} of the log lines lines (check_log) of a stopped run: each line whose run is later than
    manifest_run, the run of OUT/manifest.json (each line with a run when manifest_run is None). An EXTRACTED line
    with an entry sets the entry of its id. A later line of the same id replaces it; a later invalid-source line
    removes it."""
    after = _run_time(manifest_run)
    entries = {}
    for line in lines:
        try:
            _log_entry(line)
        except (ValueError, TypeError):
            continue
        run = _run_time(line.get("run"))
        if run is None or (after is not None and run <= after):
            continue
        if line.get("status") == EXTRACTED and isinstance(line.get("entry"), dict):
            entries[line.get("id")] = line["entry"]
        elif line.get("status") == acquire.INVALID_SOURCE:
            entries.pop(line.get("id"), None)
    return entries


def entry_errors(entry):
    """The errors of the manifest entry entry for the error document (log_entry_errors): a list of (record, reason).
    record None is an error of the whole file. A class unsupported gives one error of the whole file with the
    class_reason, else with the suffix. The key metadata_error of an RDF source gives one error of the whole file: no
    syntax parses the file, and no later step reads it (kb/error_document.py failed_files). The key metadata_error of
    another source gives the record "metadata". Each text of the key source_gaps gives the record "content". Each
    text of the key unpack_gaps of an archive gives the record "archive". A
    truncated table and a table without a row key of a database source
    (key database_gaps) give the record "table NAME". A table without a row key gives one line only, also when the
    list truncated_tables holds it. A failure of kb/docling_convert.py gives the record "conversion", and each failed
    page gives the record "page N"."""
    errors = []
    if entry.get("class") == "unsupported":
        suffix = Path(entry["file"]).suffix or "(none)"
        reason = entry.get("class_reason") or f"no reader of the suffix {suffix}"
        errors.append((None, "class unsupported: " + reason))
    if entry.get("metadata_error"):
        if rdf_entry(entry):
            errors.append((None, "RDF parse failed: " + entry["metadata_error"]))
        else:
            errors.append(("metadata", "metadata read failed: " + entry["metadata_error"]))
    errors += [("content", gap) for gap in entry.get("source_gaps") or []]
    errors += [("archive", gap) for gap in entry.get("unpack_gaps") or []]
    conversion = entry.get("conversion") or {}
    if conversion.get("error"):
        errors.append(("conversion", "local PDF conversion failed: " + conversion["error"]))
    errors += [(f"page {page['page']}", "local PDF conversion failed: " + page["error"])
               for page in conversion.get("failed_pages") or []]
    gaps = entry.get("database_gaps") or {}
    without_key = set(gaps.get("tables_without_row_key") or [])
    for table in gaps.get("truncated_tables") or []:
        if table["table"] in without_key:
            continue
        errors.append((f"table {table['table']}", f"table truncated: {table['read']} of {table['rows']} rows read"))
    for name in gaps.get("tables_without_row_key") or []:
        errors.append((f"table {name}", "table without a row key: no row read"))
    return errors


def report_lines(manifest):
    """The lines that the command extract prints for the reader: one line per source that the run left out (key
    not_read), per error of a manifest entry (entry_errors) and per state of an earlier file (keep_state), and one line
    with each source without a publisher."""
    lines = [f"source {source_id}: not read: {reason}" for source_id, reason in manifest.get("not_read", {}).items()]
    for entry in manifest["files"]:
        lines += [f"source {entry['id']}" + (f", {record}" if record else "") + f": {reason}"
                  for record, reason in entry_errors(entry)]
        if entry.get("earlier_state"):
            lines.append(f"source {entry['id']}: the PDF file changed; the page texts of the earlier file lie in "
                         f"{entry['earlier_state']}")
    unnamed = []
    for entry in manifest["files"]:
        if entry["class"] != "unsupported" and not entry["metadata"].get("publisher"):
            stated = [f"{key.replace('_', ' ')} {entry['metadata'][key]}" for key in
                      ("author", "creator", "site_name", "created_with") if entry["metadata"].get(key)]
            unnamed.append(entry["id"] + (f" (the file states: {', '.join(stated)})" if stated else ""))
    if unnamed:
        lines.append(f"no publisher in the file or in the source list, {len(unnamed)} sources: {'; '.join(unnamed)}")
    return lines


def log_entry_errors(out_dir, files):
    """Append the errors of each manifest entry of files (entry_errors) to the error document. Result: the count of
    lines."""
    return sum(error_document.append(out_dir, "extract", entry["id"], entry_errors(entry)) for entry in files)


def read_reason(src):
    """Returns (reason, digest) for the file src. reason is the reason of the invalid source mark, or None when the
    file holds bytes and code can read it. digest is the SHA-256 of the file, or None when reason holds a value."""
    try:
        if src.stat().st_size == 0:
            return "empty file", None
        return None, sha256_file(src)
    except OSError as error:
        return f"read failed: {error.strerror or error}", None


def docling_file_holds(out_dir, entry):
    """True when the manifest entry entry names a DoclingDocument file OUT/<docling> that exists and whose SHA-256
    equals the key docling_sha256 of the entry."""
    name = entry.get("docling")
    if not name:
        return False
    path = Path(out_dir) / name
    return path.is_file() and sha256_file(path) == entry.get("docling_sha256")


def rows_file_holds(out_dir, entry):
    """True when the manifest entry entry names a row file OUT/<rows> that exists and whose SHA-256 equals the key
    rows_sha256 of the entry."""
    name = entry.get("rows")
    if not name:
        return False
    path = Path(out_dir) / name
    return path.is_file() and sha256_file(path) == entry.get("rows_sha256")


def earlier_entries(out_dir):
    """{id: entry} of OUT/manifest.json of the earlier run, or {} when the file does not exist."""
    path = Path(out_dir) / "manifest.json"
    if not path.is_file():
        return {}
    return {entry["id"]: entry for entry in read_json(path).get("files", [])}


def kept_entry(earlier, item, src, digest, kind, out_dir, pdf_route="windows"):
    """The manifest entry of the earlier run for the source list entry item, or None when main must extract the
    source again (module text, command extract, keep rule). earlier is the entry of the earlier manifest with the id
    of item, or None. The function keeps the entry when it has the same source_sha256 as digest, the same file name
    and the same class kind. A kept entry gets each non-empty value of METADATA_FIELDS of item in its metadata. An
    entry of an HTML, Markdown or text file needs its DoclingDocument file with the recorded SHA-256, and an entry of a
    database or table file needs its row file with the recorded SHA-256 (rows_file_holds); else the function returns
    None. An entry with the key knowledge_base (is_knowledge_base) has no row file and needs none. A database entry
    also needs full counts for each keyed table, and a table entry needs the value of read equal to rows for each
    table of its key table. An entry of a .csv or .tsv file with a metadata block (metadata_block) needs the header
    line "metadata: JSON" in a table: a reader without metadata blocks took the first # line as the column names. A
    kept PDF entry gets the path of src in the key pdf; without its DoclingDocument file it gets docling null and
    loses the keys docling_sha256 and pdf_gaps. The function reads no metadata of the file other than the metadata
    block of a .csv or .tsv file, and converts nothing."""
    if not earlier or earlier.get("source_sha256") != digest or earlier.get("file") != src.name \
            or earlier.get("class") != kind:
        return None
    pdf = src.suffix.lower() == ".pdf"
    if pdf and (not earlier.get("pdf") or item.get("source_checks", []) != earlier.get("source_checks", [])):
        return None
    base = kind == "structured" and earlier.get("knowledge_base") is True
    reader = reader_state(src, item)
    if reader and kind != "unsupported" and earlier.get("reader") != reader:
        # A text document of an earlier reader stays when the encoding leaves nothing open: the text is the same.
        if src.suffix.lower() != TEXT_SUFFIX or "reader" in earlier \
                or text_encoding(src, item.get("encoding"))[:2] not in {(name, "strict") for name in
                                                                       ("utf-8-sig", "utf-16", "utf-32")}:
            return None
    if kind == "structured" and src.suffix.lower() in DATABASE_SUFFIXES and not base \
            and log_digest(src) != earlier.get("log_sha256"):
        return None
    rows = kind == "structured" and src.suffix.lower() in ROW_SUFFIXES and not base
    if rows and not rows_file_holds(out_dir, earlier):
        return None
    if kind == "structured" and src.suffix.lower() in DATABASE_SUFFIXES and not base:
        tables = (earlier.get("database") or {}).get("tables")
        if tables is None or any(t["key"] and t["read"] != t["rows"] for t in tables):
            return None
        gaps = earlier.get("database_gaps") or {}
        if any(t["table"] not in gaps.get("tables_without_row_key", [])
               for t in gaps.get("truncated_tables", [])):
            return None
    if kind == "structured" and src.suffix.lower() in TABLE_SUFFIXES:
        tables = earlier.get("table")
        if tables is None or any(t["read"] != t["rows"] for t in tables):
            return None
        if src.suffix.lower() in (".csv", ".tsv") and metadata_block(src, item.get("encoding"))[1] is not None and not any(
                line.startswith(METADATA_HEADER) for t in tables for line in t.get("header") or []):
            return None
    holds = docling_file_holds(out_dir, earlier)
    if kind == "docling" and not holds and (not pdf or pdf_route == "docling"):
        return None
    entry = copy.deepcopy(earlier)
    if reader and kind != "unsupported":
        entry["reader"] = reader
    dated = src.suffix.lower() in METADATA_SUFFIXES
    if not isinstance(entry.get("source_metadata"), dict) or (dated and entry.get("metadata_reader") != METADATA_REVISION):
        errors = []
        if dated:
            entry["metadata_reader"] = METADATA_REVISION
        entry["source_metadata"] = source_metadata(src, {}, errors, digest)
        if errors:
            entry["metadata_error"] = "; ".join(errors)
    metadata = dict(entry["source_metadata"])
    for key in METADATA_FIELDS:
        if item.get(key):
            metadata[key] = item[key]
    entry["metadata"] = metadata
    if pdf:
        entry["pdf"]["path"] = str(src.absolute())
        if not holds:
            entry["docling"] = None
            entry.pop("docling_sha256", None)
            entry.pop("pdf_gaps", None)
            entry.pop("pdf_content", None)
        elif entry.get("pdf_content"):
            content = entry["pdf_content"]
            detail = (Path(out_dir) / content["path"]).resolve()
            if (not detail.is_relative_to(Path(out_dir).resolve()) or not detail.is_file()
                    or sha256_file(detail) != content["sha256"]):
                entry.pop("pdf_content")
                entry["content_review_gap"] = "item coordinates unavailable or changed, run review-pdf"
    return entry


def earlier_run(out_dir):
    """The key run of OUT/manifest.json of the earlier run, or None when the file or the key does not exist."""
    path = Path(out_dir) / "manifest.json"
    return read_json(path).get("run") if path.is_file() else None


class OutputFailure(OSError):
    """Output failure that must stop manifest publication."""


def _recover_replacements(out):
    """Use the manifest run as the commit indicator for fixed-name file replacements."""
    pending = out / ".extract-pending"
    if not pending.exists():
        return
    if pending.is_symlink() or not pending.is_dir():
        raise OutputFailure(f"unsafe pending directory at {pending}")
    marker = pending / "run"
    if not marker.is_file():
        pending.rmdir()
        return
    committed = marker.read_text(encoding="utf-8") == earlier_run(out)
    for folder, suffix in ((DOCLING_DIR, ".json"), (ROWS_DIR, ".jsonl")):
        saved = pending / folder
        if not saved.exists():
            continue
        if saved.is_symlink() or (out / folder).is_symlink():
            raise OutputFailure(f"unsafe replacement folder at {saved}")
        for backup in saved.iterdir():
            if backup.is_symlink() or not backup.is_file() or backup.suffix != suffix:
                raise OutputFailure(f"unexpected replacement file at {backup}")
            target = out / folder / backup.name
            if committed or (target.exists() and backup.samefile(target)):
                backup.unlink()
            else:
                backup.replace(target)
        saved.rmdir()
    marker.unlink()
    pending.rmdir()


def _publish_conversion(out, run, temporary, target):
    """Check the new bytes and retain the prior inode until the manifest commit."""
    digest = sha256_file(temporary)
    if target.is_symlink() or target.parent.is_symlink():
        raise OutputFailure(f"unsafe output at {target}")
    if target.exists():
        pending = out / ".extract-pending"
        if not pending.exists():
            pending.mkdir()
            (pending / "run").write_text(run, encoding="utf-8")
        saved = pending / target.parent.name
        saved.mkdir(exist_ok=True)
        os.link(target, saved / target.name)
    temporary.replace(target)
    if sha256_file(target) != digest:
        raise OutputFailure(f"output digest mismatch at {target}")
    return digest


def default_pdf_route():
    """The PDF route of the commands: the environment variable ENG_SK_PDF_ROUTE, else docling."""
    return os.environ.get(PDF_ROUTE_VARIABLE) or PDF_ROUTES[0]


def converted_pdf(entry):
    """True when kb/docling_convert.py wrote the DoclingDocument of this PDF entry. The PDF then needs no window."""
    return bool(entry and entry.get("docling") and (entry.get("conversion") or {}).get("status") == "complete")


def _page_review(folder, source_id, src, digest):
    """The pages of a conversion that need a review: a list of {page, text_state, word_share, missing_words, ocr_state,
    ocr_confidence, unit_candidates}, each key only with a value. A page needs a review when its text is incomplete, when
    its OCR state is not `read` or when a unit of its OCR text has a second reading (kb/document_items.py page_lines)."""
    import document_items
    return [dict(page=page, **{name: line[name] for name in ("text_state", "word_share", "missing_words", "ocr_state",
                                                            "ocr_confidence", "unit_candidates")
                               if line.get(name) not in (None, [])})
            for page, line in document_items.page_lines(folder, source_id, src, digest).items()
            if line["text_state"] == "incomplete" or line.get("ocr_state", "read") != "read" or line.get("unit_candidates")]


def _convert_with_models(src, source_id, out_dir, entry, language, run):
    """Convert a PDF or an image with kb/docling_convert.py and publish the DoclingDocument. Return its path, or None
    for a PDF with a failure: the entry then holds the cause, and the PDF goes through the window files."""
    import docling_convert
    folder, pdf = Path(out_dir) / CONVERTED_DIR, src.suffix.lower() == ".pdf"
    try:
        record = docling_convert.convert_file(src, source_id, folder, language=language, registered=entry["source_sha256"])
    except Exception as error:  # docling, torch and pypdfium2 raise errors of unrelated classes
        if not pdf:
            raise
        entry["conversion"] = {"status": "failed", "error": f"{type(error).__name__}: {error_text(error)}"}
        return None
    entry["conversion"] = {"status": record["status"], "run": f"{CONVERTED_DIR}/docling/{source_id}.run.json",
                           "failed_pages": [{"page": page["page"], "error": page["error"]}
                                            for page in record["pages"] if page["error"]],
                           "ocr_pages": [page["page"] for page in record["pages"] if page["route"].startswith("ocr")],
                           "notes": list(record["notes"])}
    if record["status"] != "complete":
        if not pdf:
            raise ValueError(entry["conversion"]["failed_pages"][0]["error"])
        return None
    entry["tools"] = record["tools"]
    target = Path(out_dir) / DOCLING_DIR / f"{source_id}.json"
    try:
        with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
            copied = Path(temporary) / target.name
            shutil.copyfile(folder / DOCLING_DIR / target.name, copied)
            entry["docling_sha256"] = _publish_conversion(Path(out_dir), run, copied, target)
        if pdf:
            entry["pdf_gaps"] = dict({"failed_pages": [], "not_found": [], "unresolved_overlaps": []},
                                     **_review_document(out_dir, source_id, entry, read_json(target)))
    except Exception as error:
        raise OutputFailure(f"document output failed for {source_id} at {target}: {error}") from error
    if pdf:
        try:
            pages = _page_review(folder, source_id, src, entry["source_sha256"])
        except Exception as error:  # a review that fails keeps the document
            entry["conversion"]["notes"].append(f"page review failed: {type(error).__name__}: {error_text(error)}")
        else:
            if pages:
                entry["pdf_gaps"]["page_review"] = pages
    entry["docling"] = str(target.relative_to(out_dir))
    return target


def convert_source(src, source_id, digest, out_dir, entry, version, run, pdf_route="windows", language=None,
                   encoding=None):
    """Read one document before publishing its serialized bytes."""
    suffix = src.suffix.lower()
    if suffix == ".pdf":
        entry["tools"] = {"pypdfium2": version("pypdfium2")}
        entry["pdf"] = pdf_record(src)
        if moved := keep_state(out_dir, source_id, digest):
            entry["earlier_state"] = moved
        return _convert_with_models(src, source_id, out_dir, entry, language, run) if pdf_route == "docling" else None
    if suffix in IMAGE_SUFFIXES:
        return _convert_with_models(src, source_id, out_dir, entry, language, run)
    target = Path(out_dir) / DOCLING_DIR / f"{source_id}.json"
    if suffix in {".tex", ".bbl"}:
        import tex_source
        document, inventory = tex_source.extract(src, source_id, digest)
        entry["tools"] = {"docling-core": version("docling-core"), "reader": "tex_source"}
        entry["source_gaps"] = inventory["gaps"]
    elif suffix in TEXT_SUFFIXES:
        document = text_document(src, source_id, digest, encoding)
        entry["tools"] = {"docling-core": version("docling-core")}
        if suffix in PLAIN_MARKUP_SUFFIXES:
            entry["text_format"] = suffix[1:]
        if gaps := text_encoding(src, encoding)[2]:
            entry["source_gaps"] = gaps
    else:
        document = convert_other(src)
        entry["tools"] = {"docling": "Docling, no OCR"}
    try:
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            temp = Path(folder) / target.name
            document.save_as_json(temp)
            entry["docling_sha256"] = _publish_conversion(out_dir, run, temp, target)
    except Exception as error:
        raise OutputFailure(f"document output failed for {source_id} at {target}: {error}") from error
    entry["docling"] = str(target.relative_to(out_dir))
    return target


def _convert_rows(src, target, database, parsed, run, stated=None):
    stage = "database" if database else "table"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            pending = Path(folder) / target.name
            record = database_rows(src, pending) if database else table_rows(src, pending, parsed, stated)
            return record, _publish_conversion(target.parent.parent, run, pending, target)
    except (OSError, TableOutputError) as error:
        raise OutputFailure(f"{stage} output failed: {src} at {target}: {error}") from error


def copy_missing(source_list, item, folder, entry):
    """True when the source list entry item holds no extraction value or names a missing or stale copy."""
    location = item.get("extraction")
    expected = Path(folder) / f"{item['id']}.json"
    return (not location or not expected.is_file()
            or (Path(source_list).absolute().parent / location).resolve() != expected.resolve()
            or sha256_file(expected) != entry["docling_sha256"])


def pdf_page_count(pdf):
    """Page count of the PDF file pdf (pypdfium2). The function reads no text."""
    import pypdfium2
    document = pypdfium2.PdfDocument(str(pdf))
    try:
        return len(document)
    finally:
        document.close()


def unnamed_files(source_list, named, valid, sources=None):
    """Scan valid source folders or the explicit root. Keep partial results and path errors."""
    own = Path(source_list).resolve()
    errors, found = [], set()
    roots = {path.parent for path in valid}
    if sources is not None:
        roots = {Path(sources).absolute()}
    if not roots:
        errors.append(dict(path=str(own), reason="no valid scan root"))

    def failed(error):
        errors.append(dict(path=str(error.filename or folder), reason=error_text(error)))

    for folder in sorted(roots):
        for base, names, files in os.walk(str(folder), onerror=failed):
            names.sort()
            for name in sorted(files):
                path = Path(base) / name
                try:
                    resolved = path.resolve()
                except OSError as error:
                    failed(error)
                    continue
                if resolved != own and resolved not in named:
                    found.add(str(path.relative_to(folder)) if len(roots) == 1 else str(path))
    return sorted(found), dict(roots=sorted(map(str, roots)), complete=not errors, errors=errors)


def inventory(source_list, sources=None):
    """Report source entries and distinct readable files without converting or writing them."""
    try:
        if not Path(source_list).is_file():
            raise FileNotFoundError("missing source list")
        entries = acquire.read_source_list(source_list)
    except (OSError, ValueError) as error:
        return dict(entries=None, classes={}, distinct_files=None, unsupported=[], invalid=[], duplicates=[],
                    pdf_pages=None, unnamed_files=dict(count=None, paths=[]),
                    scan=dict(roots=[], complete=False, errors=[dict(path=str(source_list), reason=error_text(error))]))
    valid = set()
    classes, unsupported, invalid, by_digest, named = {}, [], [], {}, set()
    pdf_pages = 0
    for item in entries:
        try:
            src = acquire.entry_path(source_list, item).resolve(strict=False)
        except (OSError, ValueError, TypeError) as error:
            invalid.append(dict(id=item["id"], path=item["path"], reason=error_text(error)))
            continue
        named.add(src)
        if item.get("status") == acquire.INVALID_SOURCE:
            invalid.append({"id": item["id"], "path": str(src), "reason": item.get("reason") or "invalid source mark"})
            continue
        try:
            size = src.stat().st_size
        except FileNotFoundError:
            size = None
        except OSError as error:
            invalid.append(dict(id=item["id"], path=str(src), reason=error_text(error)))
            continue
        if size is None or not src.is_file():
            invalid.append({"id": item["id"], "path": str(src), "reason": "file missing"})
            continue
        reason, digest = read_reason(src)
        if reason is not None:
            invalid.append({"id": item["id"], "path": str(src), "reason": reason})
            continue
        kind, class_reason = entry_class(src), None
        suffix = src.suffix.lower()
        if kind == "unsupported":
            class_reason = f"suffix {suffix or 'none'} has no reader"
        elif suffix in DATABASE_SUFFIXES:
            try:
                if not has_database_header(src):
                    kind, class_reason = "unsupported", "no SQLite header"
            except OSError as error:
                invalid.append({"id": item["id"], "path": str(src), "reason": f"read failed: {error_text(error)}"})
                continue
        elif is_pgp_file(src):
            kind, class_reason = "unsupported", PGP_REASON
        if suffix == ".pdf" and src not in valid:
            try:
                pdf_pages += pdf_page_count(src)
            except Exception as error:  # pypdfium2 raises errors of several classes
                invalid.append({"id": item["id"], "path": str(src), "reason": f"read failed: {error_text(error)}"})
                continue
        counter = classes.setdefault(kind, {"count": 0, "bytes": 0})
        counter["count"] += 1
        if src not in valid:
            counter["bytes"] += size
            valid.add(src)
        if kind == "unsupported":
            unsupported.append({"id": item["id"], "file": src.name, "reason": class_reason})
        by_digest.setdefault(digest, []).append(item["id"])
    duplicates = [{"sha256": digest, "ids": ids} for digest, ids in sorted(by_digest.items()) if len(ids) > 1]
    unnamed, scan = unnamed_files(source_list, named, valid, sources)
    return {"entries": len(entries), "classes": classes, "unsupported": unsupported, "invalid": invalid,
            "duplicates": duplicates, "pdf_pages": pdf_pages,
            "distinct_files": len(valid), "scan": scan,
            "unnamed_files": {"count": len(unnamed) if scan["complete"] else None, "paths": unnamed}}


def main(source_list, out_dir, extractions=None, pdf_route="windows"):
    """Restore pending replacements on restart or any exception before manifest publication."""
    out_dir = Path(out_dir)
    _recover_replacements(out_dir)
    try:
        return _extract_run(source_list, out_dir, extractions, pdf_route)
    finally:
        _recover_replacements(out_dir)


LONGEST_OUTPUT_SUFFIX = ".json.spans.json"  # longest text that a step adds to a source id (kb/load_sources.py)


def output_name_error(source_id, folder):
    """The reason why the id source_id gives no output file name in folder, or None."""
    if not isinstance(source_id, str):
        return "the source id is no text"
    if source_id in ("", ".", "..") or "\x00" in source_id or Path(source_id).name != source_id:
        return "the source id holds a path character, so it gives no output file name"
    size, limit = len(os.fsencode(source_id + LONGEST_OUTPUT_SUFFIX)), os.pathconf(folder, "PC_NAME_MAX")
    if size > limit:
        return (f"the source id gives a file name of {size} bytes, and the file system of the output folder takes "
                f"{limit} bytes")
    return None


def _extract_run(source_list, out_dir, extractions=None, pdf_route="windows"):
    """Extract each entry of source_list to out_dir and write manifest.json. With extractions (a folder), copy each
    DoclingDocument file that the run writes to that folder and write its location into the source list
    (record_extractions). Returns the manifest. An entry with the invalid source mark of kb/acquire.py, a missing
    file, an empty file or a file that code cannot read gets one line in OUT/EXTRACT_LOG (log_invalid_source) and
    no manifest entry, also when the earlier manifest holds the entry. A sqlite3 error of the read of a database
    source gives the same line with the reason "read failed: ...". An exception of a conversion (convert_source)
    gives the same line with the reason "conversion failed: CLASS: ...". The function then continues with the next
    entry. Run log: the first step reads OUT/EXTRACT_LOG and saves damaged bytes separately (check_log). Each
    log line of the run and the manifest hold the key run (the start time of the run). Each new manifest entry gets
    one log line with "status": EXTRACTED and the entry (log_extracted). The entries of the log lines of a stopped
    run (stopped_run_entries: run later than the run of the earlier manifest) replace the entries of the earlier
    manifest for the keep rule. The function writes manifest.json once, at the end of the run.
    Docling reads no structured source. A text document (TEXT_SUFFIXES) gets one DoclingDocument file from
    text_document. A database source (database_rows) and a table source (table_rows) get class
    structured, the row file OUT/rows/<id>.jsonl (write_row_file), the keys rows and rows_sha256 and docling null.
    A database file without the SQLite header gets class unsupported and the key class_reason. A table source
    (TABLE_SUFFIXES) goes through table_class and table_rows: an .xml file without the ClaML root element and a .json file
    without a table get class unsupported and the key class_reason; an error of a reader
    gives the invalid source mark with the reason "read failed: ...", a row output failure stops publication with
    "table output failed: ...". A table entry holds the keys rows, rows_sha256, tools, table and notes.
    Keep rule (kept_entry): the function reads OUT/manifest.json of the earlier run when it exists. An entry with
    the same id, the same source_sha256, the same file and the same class keeps its earlier manifest entry with no
    conversion and a metadata read for legacy entries only. For an HTML, Markdown or text file, when its DoclingDocument file exists
    with the recorded SHA-256, for a database or table file, when its row file exists with the recorded SHA-256. A table
    source takes the class of its earlier entry for this check, so a
    kept table entry gets no read of the file. A kept PDF keeps its key pdf; without its DoclingDocument file it gets
    docling null. Each other entry goes through the
    extraction. The manifest key extracted lists the ids that the run read and converted or listed anew; the key
    kept lists the ids of the kept entries. With extractions, the function also copies each kept DoclingDocument file
    whose source list entry holds no extraction value or names a missing or stale copy. A changed file under an
    existing id is another edition: register it with a new id. Error document: the function first removes the lines
    of step extract from OUT/errors.jsonl, appends one line for each invalid source mark and, after the manifest, the
    errors of each manifest entry (log_entry_errors). pdf_route: "docling" converts each PDF with
    kb/docling_convert.py; "windows" leaves each PDF to the window files."""
    if pdf_route not in PDF_ROUTES:
        raise ValueError(f"the PDF route {pdf_route!r} is none of {PDF_ROUTES}")
    from importlib.metadata import version
    out_dir = Path(out_dir)
    run = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    lines = check_log(out_dir)
    entries = acquire.read_source_list(source_list)
    # The entries of the log lines of a stopped run replace the entries of the earlier manifest for the keep rule.
    recovered = stopped_run_entries(lines, earlier_run(out_dir))
    earlier = {**earlier_entries(out_dir), **recovered}
    out_dir.mkdir(parents=True, exist_ok=True)
    error_document.clear(out_dir, "extract")
    (out_dir / DOCLING_DIR).mkdir(parents=True, exist_ok=True)
    files, documents, extracted, kept, not_read = [], {}, [], [], {}

    def leave_out(source_id, path, reason):
        """Record the invalid source mark of a source and go on with the next one."""
        not_read[source_id] = reason
        log_invalid_source(out_dir, source_id, path, reason, run)

    def add_entry(entry, item):
        """Add the manifest entry with the present unpack_gaps of the source list entry item (kb/acquire.py)."""
        entry.pop("unpack_gaps", None)
        if item.get("unpack_gaps"):
            entry["unpack_gaps"] = item["unpack_gaps"]
        files.append(entry)

    for item in entries:
        reason = output_name_error(item["id"], out_dir)
        if reason is not None:
            # The run log takes only an id that names a file, so the error document alone holds this line.
            not_read[str(item["id"])] = reason
            error_document.append(out_dir, "extract", item["id"], [(None, reason)])
            continue
        # Normalize relative parent components before a path enters the manifest. Otherwise paths.dumps() can
        # rewrite an embedded home-directory component as `~` while leaving the prefix before it intact.
        try:
            src = acquire.entry_path(source_list, item).resolve(strict=False)
        except (OSError, ValueError, TypeError) as error:
            leave_out(item["id"], item["path"], f"read failed: {error_text(error)}")
            continue
        if item.get("status") == acquire.INVALID_SOURCE:
            leave_out(item["id"], src, item.get("reason") or acquire.INVALID_SOURCE)
            continue
        if not src.is_file():
            leave_out(item["id"], src, "file missing")
            continue
        reason, digest = read_reason(src)
        if reason is not None:
            leave_out(item["id"], src, reason)
            continue
        errors = []
        kind = entry_class(src)
        database = src.suffix.lower() in DATABASE_SUFFIXES
        table = src.suffix.lower() in TABLE_SUFFIXES
        class_reason, parsed = None, NOT_PARSED
        if database and not has_database_header(src):
            kind, class_reason = "unsupported", "no SQLite header"
        if is_pgp_file(src):
            kind, class_reason = "unsupported", PGP_REASON
        entry = None
        if table:
            # The keep rule comes first: a kept table entry needs no read of the file.
            previous = earlier.get(item["id"]) or {}
            if previous.get("source_sha256") == digest and previous.get("file") == src.name \
                    and (previous.get("class") == "structured" or previous.get("class_reason")):
                entry = kept_entry(previous, item, src, digest, previous.get("class"), out_dir)
            if entry is None:
                try:
                    parsed, class_reason = table_class(src, item.get("encoding"))
                except Exception as error:  # the readers raise errors of several unrelated classes
                    leave_out(item["id"], src, f"read failed: {error_text(error)}")
                    continue
                if class_reason is not None:
                    kind = "unsupported"
        if entry is None:
            entry = kept_entry(earlier.get(item["id"]), item, src, digest, kind, out_dir, pdf_route)
        if entry is not None:
            add_entry(entry, item)
            kept.append(item["id"])
            # A stopped run wrote the DoclingDocument file of a recovered entry and copied it to no folder.
            if extractions is not None and entry.get("docling") and (
                    item["id"] in recovered or copy_missing(source_list, item, extractions, entry)):
                documents[item["id"]] = out_dir / entry["docling"]
            continue
        database_record = table_record = None
        log_sha256 = log_digest(src) if database else None
        knowledge_base = database and kind == "structured" and is_knowledge_base(src)
        if (database or table) and kind == "structured" and not knowledge_base:
            target = out_dir / ROWS_DIR / f"{item['id']}.jsonl"
            try:
                record, row_digest = _convert_rows(src, target, database, parsed, run, item.get("encoding"))
            except OutputFailure:
                raise
            except Exception as error:
                leave_out(item["id"], src, f"read failed: {error_text(error)}")
                continue
            if database:
                database_record = record
            else:
                table_record = record
            parsed = NOT_PARSED
        entry = {"id": item["id"], "file": src.name, "class": kind, "source_sha256": digest,
                 "source_metadata": source_metadata(src, {}, errors, digest)}
        if src.suffix.lower() in METADATA_SUFFIXES:
            entry["metadata_reader"] = METADATA_REVISION
        entry["metadata"] = dict(entry["source_metadata"])
        entry["metadata"].update({key:item[key] for key in METADATA_FIELDS if item.get(key)})
        if src.suffix.lower() == ".pdf" and item.get("source_checks"):
            entry["source_checks"] = item["source_checks"]
        if errors:
            entry["metadata_error"] = "; ".join(errors)
        if class_reason is not None:
            entry["class_reason"] = class_reason
        entry["docling"] = None
        if reader_state(src, item) and kind != "unsupported":
            entry["reader"] = reader_state(src, item)
        if knowledge_base:
            entry["tools"] = {"sqlite3": sqlite3.sqlite_version}
            entry["knowledge_base"] = True
        elif database_record is not None:
            record, gaps, texts = database_record
            entry["tools"] = {"sqlite3": sqlite3.sqlite_version}
            entry["rows"] = str(target.relative_to(out_dir))
            entry["rows_sha256"] = row_digest
            entry["database"] = record
            entry["database_gaps"] = gaps
            if texts:
                entry["source_gaps"] = texts
            if log_sha256 is not None:
                entry["log_sha256"] = log_sha256
        elif table_record is not None:
            tables, tools, notes, gaps = table_record
            entry["tools"] = tools
            entry["rows"] = str(target.relative_to(out_dir))
            entry["rows_sha256"] = row_digest
            entry["table"] = tables
            entry["notes"] = notes
            if gaps:
                entry["source_gaps"] = gaps
        elif kind == "structured":
            entry["tools"] = {"rdflib": "metadata only, listed for kb/rdfimport.py"}
        elif kind == "unsupported":
            entry["tools"] = {}
        else:
            if src.suffix.lower() == ".pdf" and (earlier.get(item["id"]) or {}).get("source_sha256"):
                note_seen_file(out_dir, item["id"], earlier[item["id"]]["source_sha256"])
            try:
                converted = convert_source(src, item["id"], digest, out_dir, entry, version, run, pdf_route,
                                           item.get("language"), item.get("encoding"))
            except OutputFailure:
                raise
            except Exception as error:  # Docling, docling-core and pypdfium2 raise errors of unrelated classes
                leave_out(item["id"], src,
                                   f"conversion failed: {type(error).__name__}: {error_text(error)}")
                continue
            if converted is not None:
                documents[item["id"]] = converted
        add_entry(entry, item)
        extracted.append(item["id"])
        log_extracted(out_dir, entry, src, run)
    no_reader = Counter(Path(entry["file"]).suffix.lower() or "(none)" for entry in files
                        if entry["class"] == "unsupported" and not entry.get("class_reason"))
    for suffix, count in sorted(no_reader.items()):
        record_stop(ValueError(f"no reader of the suffix {suffix} ({count} of {len(files)} sources)"))
    manifest = {"run_date": date.today().isoformat(), "run": run, "extracted": extracted, "kept": kept,
                "files": files}
    if not_read:
        manifest["not_read"] = not_read
    try:
        write_json(out_dir / "manifest.json", manifest, 2)
    except Exception as error:
        raise OutputFailure(f"manifest publication failed for {extracted} at {out_dir / 'manifest.json'}: {error}") from error
    _recover_replacements(out_dir)
    log_entry_errors(out_dir, files)
    if extractions is not None and documents:
        record_extractions(source_list, documents, extractions)
    return manifest


def write_json(path, data, indent=1):
    """Replace the JSON file path after the full text is written to a temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(paths.dumps(data, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def read_json(path):
    """Read JSON from an ordinary path or a home-abbreviated path written by paths.dumps()."""
    return json.loads(Path(path).expanduser().read_text(encoding="utf-8"))


def read_manifest(out_dir):
    path = Path(out_dir) / "manifest.json"
    if not path.is_file():
        raise ValueError(f"{path} is missing; run extract first")
    return read_json(path)


def pdf_ids(out_dir):
    """The ids of the manifest entries that hold the key "pdf", in manifest order."""
    return [entry["id"] for entry in read_manifest(out_dir)["files"] if entry.get("pdf")]


def pdf_folder(out_dir, source_id):
    return Path(out_dir) / PDF_DIR / source_id


def state_digest(folder):
    """The SHA-256 of the PDF of the state folder, or None. A state of an earlier program has source_sha256 null: its
    key seen_sha256 holds the digest of the PDF of the last run with this state (plan, note_seen_file)."""
    path = Path(folder) / "plan.json"
    data = read_json(path) if path.is_file() else {}
    return data.get("source_sha256") or data.get("seen_sha256")


def note_seen_file(out_dir, source_id, digest):
    """Write the SHA-256 digest of the earlier manifest into the key seen_sha256 of a state without a digest."""
    path = pdf_folder(out_dir, source_id) / "plan.json"
    if path.is_file() and state_digest(path.parent) is None:
        write_json(path, dict(read_json(path), seen_sha256=digest))


def keep_state(out_dir, source_id, digest):
    """Give OUT/pdf/<id> the state of the PDF with the SHA-256 digest. A state of another digest (state_digest)
    moves to OUT/pdf-earlier/<id>/<its digest>, and the state of digest moves back when an earlier run left one there.
    Returns the new place of the state that left, relative to OUT, or None. A state without a digest stays."""
    folder, earlier, moved = pdf_folder(out_dir, source_id), Path(out_dir) / EARLIER_PDF_DIR / source_id, None
    stored = state_digest(folder)
    if stored and stored != digest:
        earlier.mkdir(parents=True, exist_ok=True)
        folder.rename(earlier / stored)
        moved = str((earlier / stored).relative_to(out_dir))
    if not folder.exists() and (earlier / digest).is_dir():
        folder.parent.mkdir(parents=True, exist_ok=True)
        (earlier / digest).rename(folder)
    return moved


def state_difference(out_dir, entry):
    """The text for the reader when the page texts of OUT/pdf/<id> come from another PDF than the manifest entry entry,
    else None."""
    stored = state_digest(pdf_folder(out_dir, entry["id"]))
    if stored and stored != entry["source_sha256"]:
        return (f"the page texts come from the PDF with the SHA-256 {stored}, and the present PDF has the SHA-256 "
                f"{entry['source_sha256']}; no document of the present PDF exists")
    return None


def sequences(record, short_pdf_pages, page_ranges=None):
    """The sequences of one PDF (key "pdf" of its manifest entry): [{sequence, start_page, end_page}]."""
    pages = record["pages"]
    if page_ranges is not None:
        parts = []
        for number, (first, last) in enumerate(page_ranges, 1):
            if type(first) is not int or type(last) is not int or first < 1 or last < first or last > pages:
                raise ValueError(f"PDF page range {first}-{last} is outside 1-{pages}")
            parts.append({"sequence": number, "start_page": first, "end_page": last})
        if not parts:
            raise ValueError("a selected PDF page range is required")
        return parts
    if pages <= short_pdf_pages:
        return [{"sequence": 1, "start_page": 1, "end_page": pages}]
    marks = [mark for mark in record["outline"] if mark["page"] and 1 <= mark["page"] <= pages]
    starts = []
    if marks:
        top = min(mark["level"] for mark in marks)
        starts = sorted({mark["page"] for mark in marks if mark["level"] == top})
    if not starts or starts[0] != 1:
        starts = [1] + starts
    return [{"sequence": number, "start_page": first,
             "end_page": starts[number] - 1 if number < len(starts) else pages}
            for number, first in enumerate(starts, 1)]


def plan(out_dir, short_pdf_pages=SHORT_PDF_PAGES, page_ranges=None):
    """Write OUT/pdf/<id>/plan.json for each PDF of the manifest. Returns {id: count of sequences}. A PDF that
    kb/docling_convert.py converted (converted_pdf) has no sequence."""
    if short_pdf_pages < 1:
        raise ValueError("--short-pdf-pages must be 1 or more")
    report = {}
    for entry in read_manifest(out_dir)["files"]:
        if not entry.get("pdf"):
            continue
        record = entry["pdf"]
        selected = page_ranges.get(entry["id"]) if isinstance(page_ranges, dict) else page_ranges
        parts = [] if converted_pdf(entry) else sequences(record, short_pdf_pages, selected)
        keep_state(out_dir, entry["id"], entry["source_sha256"])
        folder = pdf_folder(out_dir, entry["id"])
        # A state of an earlier program names no digest, so the PDF of its page texts stays unknown.
        unknown = (folder / "progress.json").is_file() and not (
            (folder / "plan.json").is_file() and read_json(folder / "plan.json").get("source_sha256"))
        digest = {"source_sha256": None, "seen_sha256": entry["source_sha256"]} if unknown else {
            "source_sha256": entry["source_sha256"]}
        write_json(folder / "plan.json",
                   {"source_id": entry["id"], **digest,
                    "pdf": record["path"], "pages": record["pages"],
                    "short_pdf_pages": short_pdf_pages, "page_ranges": selected,
                    "sequences": parts})
        report[entry["id"]] = len(parts)
    return report


def extend_page_selection(out_dir, source_id, first, last):
    """Widen one selected PDF range and append only newly selected physical pages to its resumable plan."""
    folder = pdf_folder(out_dir, source_id)
    plan_path = folder / "plan.json"
    plan_data = read_json(plan_path)
    if plan_data.get("page_ranges") is None:
        raise ValueError("only an explicitly selected PDF page range can be widened")
    if type(first) is not int or type(last) is not int or first < 1 or last < first or last > plan_data["pages"]:
        raise ValueError(f"PDF page range {first}-{last} is outside 1-{plan_data['pages']}")
    old_ranges = plan_data["page_ranges"]
    if len(old_ranges) != 1 or first > old_ranges[0][0] or last < old_ranges[0][1] or \
            (first == old_ranges[0][0] and last == old_ranges[0][1]):
        raise ValueError("the new PDF page range must strictly contain the existing selected range")
    progress = read_progress(folder, plan_data)
    if any(not state["ended"] for state in progress["sequences"].values()):
        raise ValueError("finish or recover the current selected PDF range before widening it")
    additions = []
    if first < old_ranges[0][0]:
        additions.append((first, old_ranges[0][0] - 1))
    if last > old_ranges[0][1]:
        additions.append((old_ranges[0][1] + 1, last))
    next_sequence = max((part["sequence"] for part in plan_data["sequences"]), default=0) + 1
    new_parts = [{"sequence": next_sequence + i, "start_page": start, "end_page": end}
                 for i, (start, end) in enumerate(additions)]
    plan_data["sequences"].extend(new_parts)
    plan_data["page_ranges"] = [[first, last]]
    write_json(plan_path, plan_data)
    for part in new_parts:
        progress["sequences"][str(part["sequence"])] = {
            "next": {"start_page": part["start_page"], "start": None, "attempt": 1},
            "accepted": [], "failed_pages": [], "outputs": [], "ended": False}
    write_json(folder / "progress.json", progress)
    return plan_data


def read_progress(folder, plan_data):
    """OUT/pdf/<id>/progress.json, or the start state of the plan when the file does not exist. Per sequence:
    next (the start of the open window: start_page, start cursor, attempt; for attempt 2 also end_page and failed,
    the first page and the defects of the failed window), accepted (the accepted windows with their end cursor),
    failed_pages ({page, defects}), outputs (each output path that record_result read) and ended. The key
    recovery_cuts ({window file name: defects}) holds each failed cut of a recovery window file (open_recovery).
    Each page number counts in the original PDF."""
    path = Path(folder) / "progress.json"
    if path.is_file():
        return read_json(path)
    return {"source_id": plan_data["source_id"],
            "sequences": {str(part["sequence"]): {"next": {"start_page": part["start_page"], "start": None,
                                                           "attempt": 1},
                                                  "accepted": [], "failed_pages": [], "outputs": [], "ended": False}
                          for part in plan_data["sequences"]}}


def next_windows(out_dir, short_pdf_pages=SHORT_PDF_PAGES):
    """The open windows: one per sequence that has not ended, for each PDF of the manifest. A window holds
    source_id, sequence, attempt (1 or 2), start_page, end_page (the pages of the original PDF), start (cursor
    {page, text} or None; its page counts in the window file), window_file (path of the window file, window_name),
    output (path of the agent output file), prompt (path of the prompt file, relative to the repository root),
    sequence_end_page (the last page of the sequence, counted in the window file from 1, or None when the sequence
    ends after the window) and page_sizes ([width, height] in PDF points of each page of the window file, first page
    first, from page_sizes of the manifest entry) and page_boxes (the original page CropBox and MediaBox). A window
    holds no path of the original PDF. An attempt-1 window
    holds at most short_pdf_pages pages. The function cuts no window file (open_windows)."""
    windows = []
    entries = {entry["id"]: entry for entry in read_manifest(out_dir)["files"] if entry.get("pdf")}
    for source_id, entry in entries.items():
        folder = pdf_folder(out_dir, source_id)
        plan_data = read_json(folder / "plan.json")
        progress = read_progress(folder, plan_data)
        for part in plan_data["sequences"]:
            state = progress["sequences"][str(part["sequence"])]
            if state["ended"]:
                continue
            following = state["next"]
            first = following["start_page"]
            last = following.get("end_page") or min(first + short_pdf_pages - 1, part["end_page"])
            name = f"{part['sequence']}-{first}-{following['attempt']}"
            used = {str(Path(path).expanduser().resolve()) for path in state["outputs"]}
            output, number = folder / f"{name}.json", 2
            while str(output.resolve()) in used:
                output, number = folder / f"{name}-{number}.json", number + 1
            record = entry["pdf"]
            windows.append({"source_id": source_id, "sequence": part["sequence"],
                            "attempt": following["attempt"], "start_page": first, "end_page": last,
                            "start": shift_cursor(following["start"], 1 - first),
                            "window_file": str(folder / WINDOW_DIR / window_name(first, last, entry["file"])),
                            "output": str(output), "prompt": PDF_PROMPT,
                            "semantic_classification": "unverified",
                            "retry_defects": following.get("failed", {}).get("defects", []),
                            "sequence_end_page": part["end_page"] - first + 1 if part["end_page"] <= last else None,
                            "page_sizes": [list(size) for size in record["page_sizes"][first - 1:last]],
                            "page_boxes": record.get("page_boxes", [None] * len(record["page_sizes"]))[first - 1:last]})
    return windows


def window_name(start_page, end_page, pdf_name):
    """The file name of the window file of the pages start_page to end_page of the PDF file pdf_name (key file of
    the manifest entry): the page range with 6 digits per page number, "_", then pdf_name. One page:
    000001_OC-S026.pdf. Pages 21 to 25: 000021-000025_OC-S026.pdf."""
    pages = f"{start_page:06d}" if start_page == end_page else f"{start_page:06d}-{end_page:06d}"
    return f"{pages}_{pdf_name}"


def page_content(document, page_no):
    """The text lines and the image count of the page page_no (from 1) of a docling-parse document."""
    from docling_core.types.doc.page import TextCellUnit
    page = document.get_page(page_no)
    return [cell.text for cell in page.iterate_cells(TextCellUnit.LINE)], len(page.bitmap_resources)


def window_differences(pdf, window_file, start_page, end_page):
    """Compare each page of the window file with its page of the original PDF. docling-parse reads both files, as a
    reader independent of PDFium: page k of the window file against page start_page + k - 1 of pdf, the text lines
    and the image count. Returns {page of the original PDF: [defect]}. An empty dict means no difference."""
    from docling_parse.pdf_parser import ContentConfig, DoclingPdfParser, PdfLoadError
    pdf = paths.local(pdf)
    pages = range(start_page, end_page + 1)
    parser = DoclingPdfParser(loglevel="fatal")
    documents = []
    try:
        for path in (pdf, window_file):
            documents.append(parser.load(path_or_stream=str(path), lazy=True,
                                         content_config=ContentConfig(include_bitmap_bytes=False)))
        original, window = documents
        if window.number_of_pages() != len(pages):
            return {page: [f"cut: the window file holds {window.number_of_pages()} pages, not {len(pages)}"]
                    for page in pages}
        differences = {}
        for number, page in enumerate(pages, 1):
            lines, images = page_content(window, number)
            original_lines, original_images = page_content(original, page)
            defects = []
            if lines != original_lines:
                defects.append(f"cut: the text of page {number} of the window file differs from page {page} of the PDF")
            if images != original_images:
                defects.append(f"cut: page {number} of the window file holds {images} images, page {page} of the "
                               f"PDF holds {original_images}")
            if defects:
                differences[page] = defects
        return differences
    except (PdfLoadError, RuntimeError) as error:  # PdfLoadError is a RuntimeError; get_page raises RuntimeError
        return {page: [f"cut: docling-parse: {' '.join(str(error).split())[:300]}"] for page in pages}
    finally:
        for document in documents:
            document.unload()


def remove_empty(folder):
    """Remove the folder when it is empty."""
    try:
        Path(folder).rmdir()
    except OSError:
        pass


def delete_window_file(window_file):
    """Delete the window file and its folder when the folder is empty."""
    Path(window_file).unlink(missing_ok=True)
    remove_empty(Path(window_file).parent)


def cut_window(pdf, window_file, start_page, end_page):
    """Copy the pages start_page to end_page of pdf, unchanged, into one PDF file (PdfDocument.import_pages of
    pypdfium2), then compare its pages with the original pages (window_differences). Code writes the file under the
    name window_file + ".part" and gives it the name window_file only when no page holds a difference; else code
    deletes it. Returns {page of pdf: [defect]}. An empty dict means a valid window file."""
    import pypdfium2
    pdf = paths.local(pdf)
    window_file = Path(window_file)
    window_file.parent.mkdir(parents=True, exist_ok=True)
    part = window_file.with_name(window_file.name + ".part")
    try:
        source = pypdfium2.PdfDocument(str(pdf))
        try:
            target = pypdfium2.PdfDocument.new()
            try:
                target.import_pages(source, pages=list(range(start_page - 1, end_page)))
                target.save(str(part))
            finally:
                target.close()
        finally:
            source.close()
    except (OSError, pypdfium2.PdfiumError) as error:
        differences = {page: [f"cut: pypdfium2: {error}"] for page in range(start_page, end_page + 1)}
    else:
        differences = window_differences(pdf, part, start_page, end_page)
    if differences:
        delete_window_file(part)
    else:
        part.replace(window_file)
    return differences


def open_windows(out_dir, short_pdf_pages=SHORT_PDF_PAGES):
    """The open windows of next_windows after the cut of each window file that does not exist (cut_window). A window
    file that exists belongs to a window that waits for its agent: code cuts it no second time. A failed cut gives
    no window to an agent: record_cut_failure records it, and code cuts the next window of the sequence."""
    while True:
        windows, cut_failed = next_windows(out_dir, short_pdf_pages), False
        for window in windows:
            if Path(window["window_file"]).is_file():
                continue
            pdf = read_json(Path(window["output"]).parent / "plan.json")["pdf"]
            differences = cut_window(pdf, window["window_file"], window["start_page"], window["end_page"])
            if differences:
                record_cut_failure(window, differences)
                cut_failed = True
        if not cut_failed:
            return windows


def shift_cursor(cursor, offset):
    """The cursor or point (a dict with an integer page) with offset added to its page. Another value stays
    unchanged."""
    if isinstance(cursor, dict) and type(cursor.get("page")) is int:
        return dict(cursor, page=cursor["page"] + offset)
    return cursor


def shift_prov(item, offset):
    """Add offset to page_no of each prov of the item (a dict). Another value stays unchanged."""
    for prov in item.get("prov") if isinstance(item.get("prov"), list) else []:
        if isinstance(prov, dict) and type(prov.get("page_no")) is int:
            prov["page_no"] += offset


def to_original(data, offset):
    """A copy of an agent output whose page numbers count in the window file, with offset (start_page - 1 of the
    window) added to each page number: page_no of each prov of each item, the page of start and of end, each page of
    empty_pages and the page of each not_found point. A value of another type stays unchanged for the check."""
    data = copy.deepcopy(data)
    for kind in ITEM_LISTS:
        for item in data.get(kind) if isinstance(data.get(kind), list) else []:
            if isinstance(item, dict):
                shift_prov(item, offset)
    for key in ("start", "end"):
        if key in data:
            data[key] = shift_cursor(data[key], offset)
    if isinstance(data.get("empty_pages"), list):
        data["empty_pages"] = [page + offset if type(page) is int else page for page in data["empty_pages"]]
    if isinstance(data.get("not_found"), list):
        data["not_found"] = [shift_cursor(point, offset) for point in data["not_found"]]
    return data


def read_output(window):
    """The agent output file of the window (an accepted window or an output of stitch.json) with the page numbers of
    the original PDF (to_original)."""
    return to_original(read_json(window["output"]), window["start_page"] - 1)


def normalize(text):
    """Whitespace normalization: runs of white space become one space; no space at the ends."""
    return " ".join(str(text or "").split())


def text_model(label):
    """The docling_core model of a text item of the label."""
    from docling_core.types.doc import CodeItem, FormulaItem, ListItem, SectionHeaderItem, TextItem, TitleItem
    return {"title": TitleItem, "section_header": SectionHeaderItem, "list_item": ListItem, "code": CodeItem,
            "formula": FormulaItem}.get(label, TextItem)


def check_items(data):
    """Defects of the item lists texts, tables and pictures of an agent output. Code sets self_ref of each item to
    its position (#/texts/N, #/tables/N, #/pictures/N) before the check. Each item validates with the docling_core
    model of its kind (TextItem and its subclasses by label, TableItem, PictureItem) and holds at least one prov.
    A caption, reference or footnote refers to an item of texts of the same file."""
    from docling_core.types.doc import PictureItem, TableItem
    from pydantic import ValidationError
    defects = []
    reports = data.get("source_review_errors", [])
    if not isinstance(reports, list) or not all(isinstance(issue, str) and issue.strip() for issue in reports):
        defects.append("source_review_errors: expected a list of non-empty descriptions")
    else:
        defects.extend(f"source review: {issue}" for issue in reports)
    for kind in ITEM_LISTS:
        if not isinstance(data.get(kind), list):
            defects.append(f"{kind}: no list")
            continue
        for index, item in enumerate(data[kind]):
            where = f"{kind}[{index}]"
            if not isinstance(item, dict):
                defects.append(f"{where}: no JSON object")
                continue
            model = text_model(item.get("label")) if kind == "texts" else TableItem if kind == "tables" \
                else PictureItem
            try:
                parsed = model.model_validate(dict(item, self_ref=f"#/{kind}/{index}"))
            except ValidationError as error:
                details = []
                for detail in error.errors():
                    path = where
                    for part in detail.get("loc", ()):
                        path += f"[{part}]" if isinstance(part, int) else f".{part}"
                    message = detail.get("msg", "invalid value")
                    location = detail.get("loc", ())
                    if detail.get("type") == "extra_forbidden" and len(location) == 1 \
                            and location[0] in {"page_no", "bbox", "charspan"}:
                        message += f" (put at {where}.prov[].{location[0]})"
                    details.append(f"{path}: {message}")
                defects.append(f"{where}: no valid {model.__name__}: {'; '.join(details)}"[:500])
                continue
            if not parsed.prov:
                defects.append(f"{where}: no prov")
            elif kind == "texts":
                pages = {prov.page_no for prov in parsed.prov}
                if len(pages) != len(parsed.prov):
                    defects.append(f"{where}.prov: expected one entry per page")
                if len(pages) == 1:
                    expected = (0, len(item["text"]))
                    for number, prov in enumerate(parsed.prov):
                        if tuple(prov.charspan) != expected:
                            defects.append(f"{where}.prov[{number}].charspan: expected {list(expected)}, "
                                           f"got {list(prov.charspan)}")
            for key in ("captions", "references", "footnotes"):
                for ref in getattr(parsed, key, None) or []:
                    match = re.fullmatch(r"#/texts/(\d+)", ref.cref)
                    if not match or int(match.group(1)) >= len(data.get("texts") or []):
                        defects.append(f"{where}: {key} {ref.cref} names no item of texts")
    return defects


def item_pages(item):
    return {prov["page_no"] for prov in item.get("prov") or [] if isinstance(prov, dict) and "page_no" in prov}


def check_output(window):
    """Structural defects and reported source errors. The checker cannot verify labels against the page image.
    (a) schema: the keys OUTPUT_KEYS, the values of source_id, sequence, start_page and end_page of the window, a
    producer, a boolean sequence_end, and items that validate with check_items. (b) continuity: start repeats the
    start cursor of the window; the end cursor page lies inside the window and on or after the start cursor page;
    its text equals the end of the text of the last item of texts after whitespace normalization; the end cursor
    differs from the start cursor; sequence_end is true only when the window holds the last page of the sequence.
    (c) coverage: each page from the start page to the end cursor page (to the last page of the window when
    sequence_end is true) has an item or is listed in empty_pages. (d) stop point, when sequence_end is false: no
    prov lies on a page after the end cursor page, and no table or picture comes after the last text item in the
    reading order of ordered_items (heights from page_sizes of the window); the next window starts at the end
    cursor and extracts these items. The page numbers of the output count in the window file; code converts them
    to the pages of the original PDF (to_original) after the check of start and before the checks of the pages."""
    path = Path(window["output"])
    if not path.is_file():
        return [f"no output file {path.name}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return [f"{path.name}: no JSON ({error})"]
    if not isinstance(data, dict):
        return [f"{path.name}: no JSON object"]
    missing = [key for key in OUTPUT_KEYS if key not in data]
    if missing:
        return [f"{path.name}: no key {key}" for key in missing]
    defects = [f"{key} {data[key]!r} differs from the window value {window[key]!r}"
               for key in ("source_id", "sequence", "start_page", "end_page") if data[key] != window[key]]
    if not isinstance(data["producer"], str) or not data["producer"].strip():
        defects.append("no producer")
    defects += check_items(data)
    if not isinstance(data["empty_pages"], list) or not all(isinstance(p, int) for p in data["empty_pages"]):
        defects.append("empty_pages: no list of page numbers")
    if not isinstance(data["not_found"], list):
        defects.append("not_found: no list")
    if not isinstance(data["sequence_end"], bool):
        defects.append("sequence_end: no boolean")
    if defects:
        return defects
    if data["start"] != window["start"]:
        defects.append(f"start {data['start']!r} differs from the start cursor of the window {window['start']!r}")
    data = to_original(data, window["start_page"] - 1)
    if window.get("source_checks"):
        review = pdf_content_review(data, window["source_checks"])
        defects.extend(f"source review: {gap}" for gap in review["evidence_gaps"])
    start, end = shift_cursor(window["start"], window["start_page"] - 1), data["end"]
    if not isinstance(end, dict) or not isinstance(end.get("page"), int) or not isinstance(end.get("text"), str):
        return defects + ["end: no cursor {page, text}"]
    if not window["start_page"] <= end["page"] <= window["end_page"]:
        defects.append(f"end page {end['page']} lies outside the window")
    elif start and end["page"] < start["page"]:
        defects.append(f"end page {end['page']} lies before the start cursor page {start['page']}")
    plan_data = read_json(Path(window["output"]).parent / "plan.json")
    sequence_end_page = next(p["end_page"] for p in plan_data["sequences"] if p["sequence"] == window["sequence"])
    if data["sequence_end"] and window["end_page"] < sequence_end_page:
        defects.append(f"sequence_end is true, and the last page {sequence_end_page} of the sequence "
                       "lies outside the window")
    last = data["texts"][-1]["text"] if data["texts"] else None
    if last is None or not normalize(end["text"]) or not normalize(last).endswith(normalize(end["text"])):
        defects.append("end text differs from the end of the text of the last text item")
    if start and end["page"] == start["page"] and normalize(end["text"]) == normalize(start["text"]):
        defects.append("end cursor equals the start cursor")
    covered = set(data["empty_pages"])
    for kind in ITEM_LISTS:
        for item in data[kind]:
            covered |= item_pages(item)
    first = start["page"] if start else window["start_page"]
    for page in range(first, (window["end_page"] if data["sequence_end"] else end["page"]) + 1):
        if page not in covered:
            defects.append(f"page {page} has no item and is not listed in empty_pages")
    if not data["sequence_end"]:
        for kind in ITEM_LISTS:
            for index, item in enumerate(data[kind]):
                for page in sorted(page for page in item_pages(item) if page > end["page"]):
                    defects.append(f"{kind}[{index}]: prov on page {page} after the end cursor page {end['page']}")
        if data["texts"]:
            heights = {window["start_page"] + number: size[1]
                       for number, size in enumerate(window.get("page_sizes") or [])}
            order = ordered_items(data, heights)
            last_text = max(number for number, (kind, _) in enumerate(order) if kind == "texts")
            for kind, index in order[last_text + 1:]:
                defects.append(f"{kind}[{index}]: the item comes after the last text item in reading order")
    return defects


def record_result(window, defects):
    """Record the check result of the open window into OUT/pdf/<id>/progress.json. Valid output: the window is
    accepted; the sequence ends when the output states sequence_end true, else the next window starts at the end
    cursor page with the end cursor. Defects at attempt 1: one retry (attempt 2) from the same point with one page
    fewer (2 or more pages), else with one page earlier as a pre-page and the same cursor (when the sequence holds
    that page). Defects at attempt 2, or no changed window: the first page of the window fails with the defects,
    and the next window starts at the page after it with no cursor. Code then deletes the window file of the
    window. Returns the state of the sequence."""
    folder, progress, part, state = window_state(window)
    following = state["next"]
    state["outputs"].append(window["output"])

    def fail(page, reasons):
        state["failed_pages"].append({"page": page, "defects": reasons})
        if page + 1 > part["end_page"]:
            state.update(next=None, ended=True)
        else:
            state["next"] = {"start_page": page + 1, "start": None, "attempt": 1}

    if not defects:
        data = read_output(window)
        end = data["end"]
        state["accepted"].append({key: window[key] for key in ("output", "attempt", "start_page", "end_page")}
                                 | {"start": following["start"], "end": end, "semantic_classification": "unverified"})
        if data["sequence_end"]:
            state.update(next=None, ended=True)
        else:
            state["next"] = {"start_page": end["page"], "start": end, "attempt": 1}
    elif window["attempt"] == 1:
        first, last = window["start_page"], window["end_page"]
        failed = {"start_page": first, "defects": list(defects)}
        if last - first + 1 >= 2:
            state["next"] = {"start_page": first, "end_page": last - 1, "start": following["start"], "attempt": 2,
                             "failed": failed}
        elif first - 1 >= part["start_page"]:
            state["next"] = {"start_page": first - 1, "end_page": last, "start": following["start"],
                             "attempt": 2, "failed": failed}
        else:
            fail(first, list(defects))
    else:
        fail(following["failed"]["start_page"], following["failed"]["defects"] + list(defects))
    write_json(folder / "progress.json", progress)
    delete_window_file(window["window_file"])
    return state


def window_state(window):
    """(folder, progress, sequence of the plan, state of the sequence) of the open window. ValueError when the
    window is not the open window of its sequence."""
    folder = Path(window["output"]).parent
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    part = next(p for p in plan_data["sequences"] if p["sequence"] == window["sequence"])
    state = progress["sequences"][str(window["sequence"])]
    following = state["next"]
    if state["ended"] or following["start_page"] != window["start_page"] or \
            following["attempt"] != window["attempt"]:
        raise ValueError(f"{window['output']}: the window is not the open window of sequence {window['sequence']}")
    return folder, progress, part, state


def record_cut_failure(window, differences):
    """Record a failed cut of the open window (cut_window) into OUT/pdf/<id>/progress.json. Each page with a
    difference fails with its defects. For an attempt-2 window, the start page of the failed attempt-1 window also
    fails with its defects. The next window starts at the page after the window with no cursor; the sequence ends
    when the window reaches the last page of the sequence. Code runs no second cut of the window. Returns the state
    of the sequence."""
    folder, progress, part, state = window_state(window)
    pages = {page: list(defects) for page, defects in differences.items()}
    earlier = state["next"].get("failed")
    if earlier:
        pages[earlier["start_page"]] = earlier["defects"] + pages.get(earlier["start_page"], [])
    state["failed_pages"] += [{"page": page, "defects": pages[page]} for page in sorted(pages)]
    if window["end_page"] + 1 > part["end_page"]:
        state.update(next=None, ended=True)
    else:
        state["next"] = {"start_page": window["end_page"] + 1, "start": None, "attempt": 1}
    write_json(folder / "progress.json", progress)
    return state


def failed_page_text(out_dir, source_id):
    """The text of each failed page of the PDF (PdfTextPage.get_text_range() of pypdfium2), for the recovery only:
    [{sequence, page, defects, text}] in page order."""
    folder = pdf_folder(out_dir, source_id)
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    pages = [{"sequence": int(number), "page": failed["page"], "defects": failed["defects"]}
             for number, state in progress["sequences"].items() for failed in state["failed_pages"]]
    if pages:
        import pypdfium2
        document = pypdfium2.PdfDocument(str(paths.local(plan_data["pdf"])))
        try:
            for failed in pages:
                page = document.get_page(failed["page"] - 1)
                textpage = page.get_textpage()
                failed["text"] = textpage.get_text_range(index=0, count=-1, errors="ignore")
                textpage.close()
                page.close()
        finally:
            document.close()
    return sorted(pages, key=lambda failed: failed["page"])


def accepted_outputs(folder, plan_data, progress):
    """The accepted windows of the PDF in physical-page order and sequence acceptance order."""
    accepted = [(window["start_page"], part["sequence"], index, dict(window, sequence=part["sequence"]))
                for part in plan_data["sequences"]
                for index, window in enumerate(progress["sequences"][str(part["sequence"])]["accepted"])]
    return [window for _, _, _, window in sorted(accepted, key=lambda item: item[:3])]


def item_key(kind, item):
    """The normalized text of an item: the text of a text item, the cell texts of a table, the description of a
    picture."""
    if kind == "texts":
        return normalize(item.get("text"))
    if kind == "tables":
        return normalize(" ".join(cell.get("text", "") for cell in (item.get("data") or {}).get("table_cells", [])))
    return normalize(((item.get("meta") or {}).get("description") or {}).get("text"))


def cursor_page(window):
    return window["start"]["page"] if window["start"] else window["start_page"]


def stitch(out_dir, source_id):
    """The code stitch of one PDF after all its sequences end. Reads the failed page text (failed_page_text). Where
    an output without a start cursor starts on or before the end cursor page of the output before it (a pre-page
    retry with no cursor; the output of a pre-page retry with a cursor starts at the cursor), code drops each item
    of the later output on the overlap pages whose page, kind and normalized text equal an item of the earlier
    output. The overlap stays unresolved when no item of the later output matches while both outputs hold items on
    the overlap pages, or when an unmatched text item comes before a matched text item.
    Writes OUT/pdf/<id>/stitch.json: source_id, pdf, outputs, dropped ({output: {kind: [index]}}), overlaps
    ({before, after, pages, dropped, resolved}) and failed_pages. Returns the file content. A PDF without a sequence
    (plan) has no output, no overlap and no failed page."""
    folder = pdf_folder(out_dir, source_id)
    plan_data = read_json(folder / "plan.json")
    if not plan_data["sequences"]:
        result = {"source_id": source_id, "pdf": plan_data["pdf"], "outputs": [], "dropped": {}, "overlaps": [],
                  "failed_pages": []}
        write_json(folder / "stitch.json", result)
        return result
    progress = read_progress(folder, plan_data)
    if not all(state["ended"] for state in progress["sequences"].values()):
        raise ValueError(f"{source_id}: a sequence has not ended")
    outputs = accepted_outputs(folder, plan_data, progress)
    dropped, overlaps = {}, []
    for before, after in zip(outputs, outputs[1:]):
        if after["start"] is not None or after["start_page"] > before["end"]["page"]:
            continue
        pages = set(range(after["start_page"], before["end"]["page"] + 1))
        earlier, later = read_output(before), read_output(after)
        known = {(page, kind, item_key(kind, item)) for kind in ITEM_LISTS for item in earlier[kind]
                 for page in item_pages(item) if page in pages}
        drop, count, matched_text, unmatched_text, conflict, later_items = {}, 0, False, False, False, False
        for kind in ITEM_LISTS:
            for index, item in enumerate(later[kind]):
                on_pages = item_pages(item) & pages
                if not on_pages:
                    continue
                later_items = True
                if any((page, kind, item_key(kind, item)) in known for page in on_pages):
                    drop.setdefault(kind, []).append(index)
                    count += 1
                    if kind == "texts":
                        conflict = conflict or unmatched_text
                        matched_text = True
                elif kind == "texts":
                    unmatched_text = True
        if drop:
            dropped[after["output"]] = drop
        overlaps.append({"before": before["output"], "after": after["output"], "pages": sorted(pages),
                         "dropped": count, "resolved": not conflict and not (count == 0 and known and later_items)})
    result = {"source_id": source_id, "pdf": plan_data["pdf"],
              "outputs": [{key: window[key] for key in ("output", "sequence", "start_page", "end_page", "start",
                                                         "end")} for window in outputs],
              "dropped": dropped, "overlaps": overlaps, "failed_pages": failed_page_text(out_dir, source_id)}
    write_json(folder / "stitch.json", result)
    return result


def window_copy(data, start_page, end_page, window_file_name):
    """A copy of an agent output for a recovery window file of the pages start_page to end_page of the original PDF.
    data holds the page numbers of the original PDF (read_output). The copy holds source_id, producer, window_file
    (the file name of the recovery window file) and the items of texts, tables and pictures with at least one prov
    on these pages. Each kept item keeps only its prov entries on these pages. Each page number counts in the
    recovery window file, from 1: page_no of each prov, the page of start and of end (null when the cursor page lies
    outside the window file) and each page of empty_pages (only the pages inside the window file). Each reference
    #/texts/N, #/tables/N or #/pictures/N under the key $ref or cref names the position of its item in the copy and
    keeps its key; a reference to an item outside the copy goes out of its list, or becomes null outside a list. Returns (copy, {kind: {index in data: index in
    the copy}})."""
    pages, offset = range(start_page, end_page + 1), 1 - start_page
    kept, positions = {kind: [] for kind in ITEM_LISTS}, {kind: {} for kind in ITEM_LISTS}
    for kind in ITEM_LISTS:
        for index, item in enumerate(data[kind]):
            provs = [prov for prov in item.get("prov") or [] if isinstance(prov, dict) and prov.get("page_no") in pages]
            if provs:
                positions[kind][index] = len(kept[kind])
                kept[kind].append(dict(copy.deepcopy(item), prov=copy.deepcopy(provs)))

    def renumber(value):
        if isinstance(value, dict):
            for ref_key in ("$ref", "cref"):
                match = re.fullmatch(r"#/(texts|tables|pictures)/(\d+)", str(value.get(ref_key, "")))
                if match:
                    position = positions[match.group(1)].get(int(match.group(2)))
                    return None if position is None else dict(value, **{ref_key: f"#/{match.group(1)}/{position}"})
            return {key: renumber(item) for key, item in value.items()}
        if isinstance(value, list):
            return [item for item in map(renumber, value) if item is not None]
        return value

    result = {"source_id": data["source_id"], "producer": data["producer"], "window_file": window_file_name}
    for key in ("start", "end"):
        cursor = data.get(key)
        result[key] = shift_cursor(cursor, offset) if isinstance(cursor, dict) and cursor.get("page") in pages \
            else None
    for kind in ITEM_LISTS:
        result[kind] = [renumber(item) for item in kept[kind]]
        for item in result[kind]:
            shift_prov(item, offset)
    result["empty_pages"] = [page + offset for page in data.get("empty_pages") or [] if page in pages]
    return result, positions


def recovery_parts(out_dir, source_id):
    """(recovery input, {path of a copy: content}) of one PDF, or (None, {}) when the stitch holds no failed page
    and no unresolved overlap. recovery_input describes the recovery input; window_copy describes each copy."""
    folder = pdf_folder(out_dir, source_id)
    data = read_json(folder / "stitch.json")
    unresolved = [overlap for overlap in data["overlaps"] if not overlap["resolved"]]
    if not data["failed_pages"] and not unresolved:
        return None, {}
    plan_data = read_json(folder / "plan.json")
    cuts = read_progress(folder, plan_data).get("recovery_cuts", {})
    entry = next(e for e in read_manifest(out_dir)["files"] if e["id"] == source_id)
    windows = {window["output"]: window for window in data["outputs"]}
    copies, dropped, overlaps = {}, {}, []

    def window(side, pages):
        start, end = max(1, min(pages) - 1), min(plan_data["pages"], max(pages) + 1)
        name = window_name(start, end, entry["file"])
        sources, number = {}, len(sides) + 1
        for role in ("before", "after"):
            if side[role] is None:
                continue
            path = str(folder / WINDOW_DIR / f"{Path(name).stem}.{number}.{role}.json")
            copies[path], positions = window_copy(read_output(windows[side[role]]), start, end, name)
            sources[side[role]] = path
            drop = {kind: [positions[kind][index] for index in indexes if index in positions[kind]]
                    for kind, indexes in data["dropped"].get(side[role], {}).items()}
            if any(drop.values()):
                dropped[path] = {kind: indexes for kind, indexes in drop.items() if indexes}
            side[role] = path
        for overlap in data["overlaps"]:
            inside = [page for page in overlap["pages"] if start <= page <= end]
            if inside and (overlap["before"] in sources or overlap["after"] in sources):
                overlaps.append({"window_file": None if name in cuts else str(folder / WINDOW_DIR / name),
                                 "before": sources.get(overlap["before"]), "after": sources.get(overlap["after"]),
                                 "pages": [page - start + 1 for page in inside], "dropped": overlap["dropped"],
                                 "resolved": overlap["resolved"]})
        side.update(window_file=str(folder / WINDOW_DIR / name), start_page=start, end_page=end,
                    window_pages=[page - start + 1 for page in pages],
                    page_sizes=[list(size) for size in entry["pdf"]["page_sizes"][start - 1:end]],
                    page_boxes=entry["pdf"].get("page_boxes", [None] * len(entry["pdf"]["page_sizes"]))[start - 1:end])
        if name in cuts:
            side.update(window_file=None, cut_defects=cuts[name])
        return side

    sides = []
    for failed in data["failed_pages"]:
        before = [w["output"] for w in data["outputs"] if w["end"]["page"] <= failed["page"]]
        after = [w["output"] for w in data["outputs"] if cursor_page(w) > failed["page"]]
        sides.append(window({"failed_page": failed["page"], "before": before[-1] if before else None,
                             "after": after[0] if after else None}, [failed["page"]]))
    for overlap in unresolved:
        sides.append(window({"overlap_pages": overlap["pages"], "before": overlap["before"],
                             "after": overlap["after"]}, overlap["pages"]))
    recovery = {"source_id": source_id, "outputs": sides, "dropped": dropped, "overlaps": overlaps,
                "failed_pages": data["failed_pages"], "output": str(folder / "recovery.json"),
                "prompt": RECOVERY_PROMPT}
    return recovery, copies


def recovery_input(out_dir, source_id):
    """The input of the recovery agent of one PDF, or None when the stitch holds no failed page and no unresolved
    overlap: {source_id, outputs, dropped, overlaps, failed_pages (with text), output (path of recovery.json),
    prompt}. outputs holds one entry per failed page and per unresolved overlap: window_file (path of the recovery
    window file of the gap: the pages of the gap, the page before and the page after, inside the PDF), start_page
    and end_page of the window file (pages of the original PDF), window_pages (the pages of the gap, counted in the
    window file), page_sizes ([width, height] in PDF points of each page of the window file, from page_sizes of the
    manifest entry), and before and after: the path of the copy of the output before and after the gap, with the
    page numbers of the window file (window_copy), or None. A copy lies next to the window file, with the name of
    the window file without .pdf, then the number of the entry in outputs (from 1), then .before.json or
    .after.json: two entries with the same window file get two copies. dropped ({path of a copy: {kind: [index in the
    copy]}}) holds the items of each copy that the code stitch dropped. overlaps holds each overlap of the stitch on
    the pages of a window file whose before or after output has a copy for that window file: window_file, before
    and after (path of the copy, or None), pages (counted in the window file), dropped (count) and resolved. After a
    failed cut (key recovery_cuts of progress.json), window_file is None and cut_defects holds the defects. The input
    holds no path of the original PDF and no path of stitch.json. The function cuts no window file and writes no
    copy (open_recovery)."""
    return recovery_parts(out_dir, source_id)[0]


def open_recovery(out_dir, source_id):
    """The recovery input of one PDF (recovery_input) after the cut of each of its window files that does not exist
    (cut_window: same cut, name rule and content check as a window of an extraction agent) and after the write of
    each copy of an output (window_copy). A failed cut goes into the key recovery_cuts of progress.json; code cuts
    that window file no second time. None when the PDF needs no recovery."""
    recovery, copies = recovery_parts(out_dir, source_id)
    if recovery is None:
        return None
    for path, content in copies.items():
        write_json(path, content)
    folder = pdf_folder(out_dir, source_id)
    plan_data = read_json(folder / "plan.json")
    failed = {}
    for side in recovery["outputs"]:
        if side["window_file"] and not Path(side["window_file"]).is_file():
            differences = cut_window(plan_data["pdf"], side["window_file"], side["start_page"], side["end_page"])
            if differences:
                failed[Path(side["window_file"]).name] = [defect for page in sorted(differences)
                                                          for defect in differences[page]]
    if not failed:
        return recovery
    progress = read_progress(folder, plan_data)
    progress.setdefault("recovery_cuts", {}).update(failed)
    write_json(folder / "progress.json", progress)
    return recovery_input(out_dir, source_id)


def gap_pages(data):
    """The pages of the original PDF that the stitch data leaves to the recovery: each failed page and each page of an
    unresolved overlap."""
    return {failed["page"] for failed in data["failed_pages"]} | {
        page for overlap in data["overlaps"] if not overlap["resolved"] for page in overlap["pages"]}


def recovery_windows(recovery):
    """{file name of the window file: side of the recovery input} for each side with a window file."""
    return {Path(side["window_file"]).name: side for side in (recovery or {}).get("outputs", [])
            if side["window_file"]}


def window_defects(data, recovery):
    """Defects of the window file references of a recovery output. Each item names a window file of the recovery
    input in its meta key pdf__window_file, and each not_found point in its key window_file (the path or the file
    name). Each page number lies in that window file."""
    windows, defects = recovery_windows(recovery), []

    def check(where, name, pages):
        side = windows.get(Path(name).name) if isinstance(name, str) else None
        if side is None:
            defects.append(f"{where}: {name!r} names no window file of the recovery input")
            return
        count = side["end_page"] - side["start_page"] + 1
        for page in pages:
            if type(page) is not int or not 1 <= page <= count:
                defects.append(f"{where}: page {page!r} lies outside the {count} pages of the window file {name}")

    for kind in ITEM_LISTS:
        for index, item in enumerate(data[kind]):
            check(f"{kind}[{index}]", (item.get("meta") or {}).get(WINDOW_META),
                  [prov["page_no"] for prov in item["prov"]])
    for index, point in enumerate(data["not_found"]):
        if not isinstance(point, dict):
            defects.append(f"not_found[{index}]: no JSON object")
        else:
            check(f"not_found[{index}]", point.get("window_file"), [point.get("page")])
    return defects


def recovery_to_original(data, recovery):
    """A copy of a valid recovery output with the page numbers of the original PDF: code adds start_page - 1 of the
    window file that each item names (meta key pdf__window_file) or that each not_found point names (key
    window_file), and removes these two keys."""
    windows, data = recovery_windows(recovery), copy.deepcopy(data)
    for kind in ITEM_LISTS:
        for item in data[kind]:
            shift_prov(item, windows[Path(item["meta"].pop(WINDOW_META)).name]["start_page"] - 1)
    data["not_found"] = [shift_cursor({key: value for key, value in point.items() if key != "window_file"},
                                      windows[Path(point["window_file"]).name]["start_page"] - 1)
                         for point in data["not_found"]]
    return data


def check_recovery(out_dir, source_id):
    """Check the recovery output OUT/pdf/<id>/recovery.json once: the keys RECOVERY_KEYS, the source_id, a producer,
    items that validate with check_items and the window file references (window_defects). Records {output, defects}
    under the key recovery of progress.json, then deletes the window files and the copies of the recovery input.
    Returns the defects; an empty list means the output is valid."""
    folder = pdf_folder(out_dir, source_id)
    path = folder / "recovery.json"
    defects = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        data, defects = None, [f"{path.name}: no JSON ({error})"]
    if data is not None and not isinstance(data, dict):
        data, defects = None, [f"{path.name}: no JSON object"]
    if data is not None:
        defects = [f"{path.name}: no key {key}" for key in RECOVERY_KEYS if key not in data]
        if not defects:
            if data["source_id"] != source_id:
                defects.append(f"source_id {data['source_id']!r} differs from {source_id!r}")
            if not isinstance(data["producer"], str) or not data["producer"].strip():
                defects.append("no producer")
            if not isinstance(data["not_found"], list):
                defects.append("not_found: no list")
            defects += check_items(data)
    recovery = recovery_input(out_dir, source_id)
    if data is not None and not defects:
        defects = window_defects(data, recovery)
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    progress["recovery"] = {"output": str(path), "defects": defects}
    write_json(folder / "progress.json", progress)
    for side in (recovery or {}).get("outputs", []):
        for path in (side["window_file"], side["before"], side["after"]):
            if path:
                delete_window_file(path)
    return defects


def recovery_state(out_dir, source_id):
    """The recorded check of the recovery output ({output, defects}), else None."""
    folder = pdf_folder(out_dir, source_id)
    return read_progress(folder, read_json(folder / "plan.json")).get("recovery")


def ordered_items(data, heights):
    """(kind, index) of the items of one output in reading order: the text items in list order; each table and
    picture goes before the first text item of the same page that starts below its top edge."""
    from docling_core.types.doc import BoundingBox

    def position(item):
        prov = item["prov"][0]
        page = prov["page_no"]
        top = BoundingBox.model_validate(prov["bbox"]).to_top_left_origin(heights.get(page, 0)).t
        return page, top

    order = [("texts", index) for index in range(len(data["texts"]))]
    for kind in ("tables", "pictures"):
        for index, item in enumerate(data[kind]):
            here = position(item)
            at = next((n for n, (k, i) in enumerate(order) if k == "texts" and position(data["texts"][i]) > here),
                      len(order))
            order.insert(at, (kind, index))
    return order


def pdf_content_review(document, requirements=(), *, source_id=None):
    """Compare explicit source observations to individual physical pages and item references.

    Each observation names a page, optional item anchor, optional label, and expected text.
    Use source_limit instead of expected text to preserve a clipped original. The result
    covers only the supplied checks. Presence of a page alone never completes a check.
    """
    items = []
    for group in ITEM_LISTS:
        for index, node in enumerate(document.get(group, [])):
            ref = f"#/{group}/{index}"
            if node.get("self_ref", ref) != ref:
                raise ValueError(f"{ref}: inconsistent item reference")
            pages = sorted(item_pages(node))
            text = node.get("text", "")
            marker = node.get("marker")
            if marker and not text.startswith(marker):
                text = marker + " " + text
            if group == "tables":
                text = "\n".join(cell.get("text", "") for cell in node["data"]["table_cells"])
            if group == "pictures":
                description = (node.get("meta") or {}).get("description") or {}
                text = description.get("text", "")
            item = dict(anchor=ref, pages=pages, label=node.get("label"), text=text,
                        provenance=node.get("prov", []),
                        links={k: node[k] for k in ("captions", "references", "footnotes") if node.get(k)})
            if source_id:
                item["passage_id"] = f"psg:{source_id}:pdf-{group}-{index}"
            items.append(item)
    gaps, limitations, verified = [], [], []
    for check in requirements:
        page = check["page"]
        if type(page) is not int or page < 1:
            raise ValueError("review requires a positive physical page")
        if "source_limit" in check:
            if not normalize(check["source_limit"]):
                raise ValueError("supply the source limitation")
            limitations.append(check)
            continue
        if not isinstance(check.get("text"), str) or not normalize(check["text"]):
            raise ValueError("review requires expected source text")
        candidates = [i for i in items if page in i["pages"]
                      and ("anchor" not in check or i["anchor"] == check["anchor"])
                      and ("label" not in check or i["label"] == check["label"])
                      and len(i["pages"]) == 1
                      and normalize(check["text"]) in normalize(i["text"])]
        if len(candidates) != 1:
            gaps.append(dict(check, reason="ambiguous match" if candidates
                             else "missing, mislabelled or spans multiple pages"))
        else:
            verified.append(dict(check, anchor=candidates[0]["anchor"]))
    return dict(items=items, evidence_gaps=gaps, verified=verified, source_limits=limitations,
                outcome="incomplete" if gaps else "checked" if verified else "unverified")


def hyphen_review(texts):
    """Flag ambiguous joins without guessing whether the printed hyphen belongs to a compound."""
    findings = []
    for index, item in enumerate(texts):
        for left, right in re.findall(r"(\w+)-[ \t]*\r?\n[ \t]*(\w+)", item.get("orig", "")):
            if left + right in item.get("text", ""):
                findings.append({"item": f"#/texts/{index}", "pages": sorted(item_pages(item)),
                                 "printed": left + "-" + right, "join": left + right})
    return findings


def _review_document(out_dir, source_id, entry, body):
    """Write OUT/pdf/<id>/item-locations.json of a PDF document and the entry key pdf_content. Return the gaps of the
    review: source_limits, evidence_gaps and hyphen_review, each one only when it holds a value."""
    review = pdf_content_review(body, entry.get("source_checks", []), source_id=source_id)
    detail = pdf_folder(out_dir, source_id) / "item-locations.json"
    write_json(detail, dict(source_sha256=entry["source_sha256"], **review))
    entry.pop("content_review_gap", None)
    entry["pdf_content"] = dict(path=str(detail.relative_to(out_dir)), sha256=sha256_file(detail),
                                outcome=review["outcome"], item_count=len(review["items"]))
    gaps = {name: review[name] for name in ("source_limits", "evidence_gaps") if review[name]}
    joins = hyphen_review(body["texts"])
    if joins:
        gaps["hyphen_review"] = joins
    return gaps


def assemble(out_dir, source_id, source_list=None, extractions=None):
    """Join the accepted outputs of one PDF, in page order, without the items that stitch dropped, into one
    DoclingDocument. An accepted recovery output (check_recovery without defects) gives the items of each gap page
    (gap_pages) that it holds; an extraction item whose pages all lie there is dropped. Each other extraction item
    stays. pdf_gaps names each recovery item without a gap page, which the document leaves out (key outside_gap), and
    each item that covers a gap page and another page, whose text the document can hold two times (key
    shared_pages). ValueError when the page texts come from another PDF (state_difference). Code converts the page numbers of each output to the
    pages of the original PDF (read_output, recovery_to_original). The document holds the body tree, texts, tables,
    pictures, the pages with the page sizes of the manifest and the origin with the SHA-256 of the PDF. Each item
    gets the meta key pdf__producer. Validates the document with DoclingDocument.model_validate, writes
    OUT/docling/<id>.json and writes into the manifest entry docling, docling_sha256 and pdf_gaps (failed pages
    without a recovery item, not_found points, unresolved overlaps without a recovery item). With source_list and
    extractions, copies the file to the folder extractions and writes its location into the source list
    (record_extractions). Returns pdf_gaps. A PDF that kb/docling_convert.py converted keeps its document."""
    from docling_core.types.doc import DoclingDocument, Size
    from docling_core.types.doc.document import DocumentOrigin
    out_dir = Path(out_dir)
    folder = pdf_folder(out_dir, source_id)
    data = read_json(folder / "stitch.json")
    manifest = read_manifest(out_dir)
    entry = next(e for e in manifest["files"] if e["id"] == source_id)
    if converted_pdf(entry):
        return entry["pdf_gaps"]
    difference = state_difference(out_dir, entry)
    if difference:
        raise ValueError(f"{source_id}: {difference}")
    record = entry["pdf"]
    heights = {number: size[1] for number, size in enumerate(record["page_sizes"], 1)}
    checked = recovery_state(out_dir, source_id)
    recovery = recovery_to_original(read_json(checked["output"]), recovery_input(out_dir, source_id)) \
        if checked and not checked["defects"] else None
    gap = gap_pages(data)
    recovered = {page for kind in ITEM_LISTS for item in (recovery or {}).get(kind, []) for page in item_pages(item)} & gap
    outside_gap, shared = [], []
    parts, not_found = [], []
    for window in data["outputs"]:
        output = read_output(window)
        parts.append((output, data["dropped"].get(window["output"], {})))
        not_found += [dict(point, output=window["output"]) for point in output["not_found"]]
    if recovery:
        parts.append((recovery, {}))
        not_found += [dict(point, output=checked["output"]) for point in recovery["not_found"]]
    entries = []
    for number, (output, drop) in enumerate(parts):
        from_recovery = recovery is not None and output is recovery
        for kind, index in ordered_items(output, heights):
            item = output[kind][index]
            page = min(item_pages(item))
            pages = set(item_pages(item))
            if index in drop.get(kind, []) or (not from_recovery and pages <= recovered):
                continue
            if from_recovery and not pages & gap:
                outside_gap.append({"page": page, "item": f"#/{kind}/{index}", "text": item_key(kind, item)})
                continue
            if pages & recovered and pages - recovered:
                shared.append({"pages": sorted(pages), "text": item_key(kind, item)})
            entries.append((page, len(entries), number, kind, index, item, output["producer"]))
    entries.sort(key=lambda e: e[:2])
    document = DoclingDocument(name=source_id, origin=DocumentOrigin(
        mimetype="application/pdf", binary_hash=int(entry["source_sha256"][:16], 16), filename=entry["file"]))
    for number, (width, height) in enumerate(record["page_sizes"], 1):
        document.add_page(number, Size(width=width, height=height))
    body = document.model_dump(mode="json", by_alias=True)
    refs, counts = {}, dict.fromkeys(ITEM_LISTS, 0)
    for _, _, number, kind, index, _, _ in entries:
        refs[(number, kind, index)] = f"#/{kind}/{counts[kind]}"
        counts[kind] += 1
    for _, _, number, kind, index, item, producer in entries:
        node = dict(item, self_ref=refs[(number, kind, index)], parent={"$ref": "#/body"}, children=[])
        node["meta"] = dict(item.get("meta") or {}, **{PRODUCER_META: producer})
        for key in ("captions", "references", "footnotes"):
            if key in node:
                targets = [(number, "texts", int((ref.get("$ref") or ref.get("cref")).rsplit("/", 1)[1]))
                           for ref in node[key]]
                node[key] = [{"$ref": refs[target]} for target in targets if target in refs]
        body[kind].append(node)
        body["body"]["children"].append({"$ref": node["self_ref"]})
    document = DoclingDocument.model_validate(body)
    target = out_dir / DOCLING_DIR / f"{source_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    document.save_as_json(target)
    gaps = {"failed_pages": [{"page": f["page"], "defects": f["defects"]} for f in data["failed_pages"]
                             if f["page"] not in recovered],
            "not_found": not_found,
            "unresolved_overlaps": [{key: o[key] for key in ("before", "after", "pages")} for o in data["overlaps"]
                                    if not o["resolved"] and not set(o["pages"]) <= recovered]}
    if outside_gap:
        gaps["outside_gap"] = outside_gap
    if shared:
        gaps["shared_pages"] = shared
    if read_json(folder / "plan.json").get("source_sha256") is None:
        gaps["unknown_file"] = ("an earlier program read the page texts and recorded no SHA-256 of the PDF; the equality "
                                "of that PDF and the present PDF is unknown for each page")
    gaps.update(_review_document(out_dir, source_id, entry, body))
    entry.update(docling=str(target.relative_to(out_dir)), docling_sha256=sha256_file(target), pdf_gaps=gaps)
    write_json(out_dir / "manifest.json", manifest, 2)
    if source_list is not None and extractions is not None:
        record_extractions(source_list, {source_id: target}, extractions)
    return gaps


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", choices=["extract", "plan", "review-pdf", "inventory"],
                        default="extract")
    parser.add_argument("--out", type=Path, help="extract, plan, review-pdf: output folder of the extraction run")
    parser.add_argument("--checks", type=Path,
                        help="review-pdf: JSON array of {page, anchor?, label?, text} or {page, source_limit}")
    parser.add_argument("--source-id", help="review-pdf: source in the extraction manifest")
    parser.add_argument("--source-list", type=Path, metavar="FILE", help="extract, inventory: JSON Lines source list")
    parser.add_argument("--sources", type=Path, metavar="DIR",
                        help="inventory: folder of the source files; default: the parent folders of valid "
                             "entry paths")
    parser.add_argument("--extractions", type=Path, metavar="DIR",
                        help="extract: folder of the Docling extractions of the knowledge base; the command copies "
                             "each DoclingDocument file there and writes its location into the source list; "
                             "default: the key extractions of kb.json in the folder of --source-list, else "
                             "$PWD/_local/sources/NAME with NAME the name of that folder")
    parser.add_argument("--pdf-route", choices=PDF_ROUTES, default=default_pdf_route(),
                        help="extract: docling converts each PDF with the local models (kb/docling_convert.py); "
                             "windows cuts window files for an extraction agent. Default: the environment variable "
                             f"{PDF_ROUTE_VARIABLE}, else docling. A PDF with a failed page goes to the windows")
    parser.add_argument("--short-pdf-pages", type=int, default=SHORT_PDF_PAGES, metavar="N",
                        help="plan: page count of a short PDF and maximum page count of a window")
    args = parser.parse_args()
    if args.action != "inventory" and args.out is None:
        parser.error("the following arguments are required: --out")
    try:
        if args.action == "inventory":
            if not args.source_list:
                parser.error("inventory requires --source-list")
            print(json.dumps(inventory(args.source_list, args.sources), ensure_ascii=False))
        elif args.action == "review-pdf":
            if not args.checks or not args.source_id:
                parser.error("review-pdf requires --checks and --source-id")
            records = [e for e in read_manifest(args.out)["files"] if e["id"] == args.source_id]
            if len(records) != 1 or not records[0].get("pdf"):
                raise ValueError("expected one PDF in the manifest")
            record = records[0]
            target = (args.out / record["docling"]).resolve()
            if not target.is_relative_to(args.out.resolve()) or sha256_file(target) != record["docling_sha256"]:
                raise ValueError("PDF derivative path or digest changed")
            result = pdf_content_review(read_json(target), read_json(args.checks), source_id=args.source_id)
            print(json.dumps(dict(source_sha256=record["source_sha256"], **result), ensure_ascii=False))
            if result["outcome"] != "checked":
                raise SystemExit(2)
        elif args.action == "extract":
            if not args.source_list:
                parser.error("extract requires --source-list")
            extractions = args.extractions
            if extractions is None:
                extractions = kb_extractions(Path(args.source_list).absolute().parent)
            result = main(args.source_list, args.out, extractions, args.pdf_route)
            for line in report_lines(result):
                print(line)
            print(f'{len(result["files"])} entries listed, {len(result["kept"])} kept')
        else:
            print(json.dumps({"sequences": plan(args.out, args.short_pdf_pages)}))
    except (OSError, ValueError, KeyError) as error:
        record_stop(error)
        raise SystemExit(json.dumps({"error": str(error)}))
