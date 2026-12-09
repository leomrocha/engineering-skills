"""Extraction of the sources of a source list to DoclingDocument files, PDF metadata and the PDF extraction state.

Commands (the first argument; the default is extract):
  extract  --source-list FILE --out DIR
      Reads each file at the local path of each entry of the JSON Lines source list (written by kb/acquire.py).
      It never downloads a file and never writes the source list.
      .html, .htm, .md: Docling converts the file to one DoclingDocument JSON file OUT/docling/<id>.json.
      .pdf: no conversion. The metadata step writes the PDF metadata into the manifest entry, key "pdf": path (the
        absolute path of the PDF file), bytes, pages, page_sizes ([width, height] in points per page, page 1
        first, from pdfinfo), outline ([{title, level, page}] from PdfDocument.get_toc() of pypdfium2; level 1 is
        the top level; page is None when the bookmark has no page) and info (each field that pdfinfo prints). The
        step extracts no text. Agents read the PDF file (kb/EXTRACT.md); the function assemble writes the
        DoclingDocument file of the PDF.
      .ttl, .owl, .rdf: structured files. The manifest lists them with class `structured` for kb/rdfimport.py.
        They are not converted.
      Other suffixes (for example .java, .jsp): the manifest lists them with class `unsupported`.
      Writes OUT/manifest.json: per entry the id, file, class, metadata (title, publisher, edition, url, licence,
      download_url, sha256), the DoclingDocument file and, for a PDF, the key "pdf".
      The metadata of the entry wins. A field that the entry leaves empty comes from the file: HTML head, PDF
      metadata (pdfinfo), owl:Ontology annotations (rdflib), Markdown front matter or first heading.
  plan  --out DIR [--short-pdf-pages N]
      Reads OUT/manifest.json and writes OUT/pdf/<id>/plan.json for each PDF: {source_id, pdf, pages,
      short_pdf_pages, sequences: [{sequence, first_page, last_page}]}. A PDF with at most N pages (default
      SHORT_PDF_PAGES) is one sequence. A longer PDF holds one sequence per top-level chapter of the outline
      (outline entries of the lowest level number that carry a page): from the first page of the chapter to the
      page before the next chapter. Pages before the first chapter form one sequence. A longer PDF without an
      outline is one sequence. plan.json is code state, no task file for an agent.
Functions for kb/build.py: next_windows, check_output, record_result, failed_page_text, stitch, recovery_input,
check_recovery and assemble (kb/EXTRACT.md describes the windows, the agent output format, the retry, the recovery
and the assembly). State files: OUT/pdf/<id>/progress.json, OUT/pdf/<id>/stitch.json.
Programs: pdftotext and pdfinfo (Poppler) from PATH (shutil.which).
Usage: uv run python -B kb/extract.py [extract] --source-list FILE --out DIR
       uv run python -B kb/extract.py plan --out DIR [--short-pdf-pages N]
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import acquire  # noqa: E402
import settings  # noqa: E402

PROGRAMS = ("pdftotext", "pdfinfo")


def program(name):
    """The path of the program name on PATH. FileNotFoundError when the program is absent."""
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(f"program {name} is not on PATH; install it")
    return path


DOCLING_DIR = "docling"
PDF_DIR = "pdf"
DOCLING_SUFFIXES = (".html", ".htm", ".md", ".pdf")
STRUCTURED = (".ttl", ".owl", ".rdf")
METADATA_FIELDS = ("title", "publisher", "edition", "url", "licence", "download_url")
SHORT_PDF_PAGES = 4  # default of --short-pdf-pages: page count of a short PDF and maximum page count of a window
PDF_PROMPT = settings.value("PDF_PROMPT", "skills/knowledge-curation/agents/pdf.md")  # prompt file of the extraction agent
RECOVERY_PROMPT = settings.value("RECOVERY_PROMPT", "skills/knowledge-curation/agents/pdf-recovery.md")  # prompt file of the recovery agent
# Keys of the output file of an extraction agent and of the recovery agent (kb/EXTRACT.md).
OUTPUT_KEYS = ("producer", "source_id", "sequence", "first_page", "last_page", "start", "end", "texts", "tables",
               "pictures", "empty_pages", "not_found")
RECOVERY_KEYS = ("producer", "source_id", "texts", "tables", "pictures", "not_found")
ITEM_LISTS = ("texts", "tables", "pictures")
PRODUCER_META = "pdf__producer"  # item meta key of the assembled DoclingDocument: the producer of the item


def sha256_file(path):
    return acquire.sha256_file(path)


def run(args, **kw):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, **kw)


def tool_version(name):
    res = subprocess.run([program(name), "-v"], capture_output=True, text=True)
    lines = (res.stdout + res.stderr).strip().splitlines()
    return lines[0] if lines else ""


def pdf_page_sizes(pdf):
    """Page sizes of the PDF in points: list of (width, height), page 1 first (pdfinfo)."""
    pages = int(re.search(r"^Pages:\s+(\d+)", run([program("pdfinfo"), pdf], text=True).stdout, re.M).group(1))
    out = run([program("pdfinfo"), "-f", 1, "-l", pages, pdf], text=True).stdout
    sizes = {int(n): (float(w), float(h)) for n, w, h in
             re.findall(r"^Page\s+(\d+)\s+size:\s+([\d.]+) x ([\d.]+) pts", out, re.M)}
    return [sizes[n] for n in range(1, pages + 1)]


def pdf_info(pdf):
    """Each field that pdfinfo prints for the PDF: {field name: value}, for example Title, Author, CreationDate,
    ModDate, Producer, Pages, Page size, File size, PDF version."""
    fields = {}
    for line in run([program("pdfinfo"), pdf], text=True).stdout.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip():
            fields[key.strip()] = value.strip()
    return fields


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
            "page_sizes": [[width, height] for width, height in sizes], "outline": pdf_outline(pdf),
            "info": pdf_info(pdf)}


_converter = []


def converter():
    """The Docling converter of HTML and Markdown files, one per process."""
    if not _converter:
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter
        _converter.append(DocumentConverter(allowed_formats=[InputFormat.HTML, InputFormat.MD]))
    return _converter[0]


def convert_other(path):
    """DoclingDocument of an HTML or Markdown file."""
    return converter().convert(str(path)).document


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


def html_metadata(raw):
    parser = _HeadParser()
    parser.feed(raw)
    m = parser.meta
    out = blank_metadata()
    out["title"] = (" ".join(parser.title.split()) if parser.title else None) or _first(m, ("dc.title", "dcterms.title", "og:title"))
    out["publisher"] = _first(m, ("dc.publisher", "dcterms.publisher", "citation_publisher", "publisher", "og:site_name", "author"))
    out["edition"] = _first(m, ("dc.hasversion", "dcterms.hasversion", "edition", "version", "dc.identifier.version"))
    out["url"] = parser.canonical or _first(m, ("og:url", "dc.identifier", "dcterms.identifier"))
    out["licence"] = _first(m, ("dc.rights", "dcterms.license", "dcterms.rights", "license", "licence"))
    return out


def pdf_metadata(pdf, errors=None):
    """Title and publisher of the PDF information fields (pdfinfo of Poppler, found on PATH). The edition stays None:
    pdfinfo gives no edition field, and the field Subject holds a topic. errors: a list that takes the message of a
    pdfinfo error."""
    out = blank_metadata()
    try:
        info = run([program("pdfinfo"), pdf], text=True).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        if errors is not None:
            errors.append(f"pdfinfo: {error}")
        return out
    fields = {}
    for line in info.splitlines():
        key, _, value = line.partition(":")
        if value.strip():
            fields[key.strip().lower()] = value.strip()
    out["title"] = fields.get("title")
    out["publisher"] = fields.get("author") or fields.get("creator")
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
            out["publisher"] = _first(front, ("publisher", "author"))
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
    """Annotations of the first owl:Ontology subject, read with rdflib. A .ttl file is Turtle. An .owl or .rdf
    file is RDF/XML, else Turtle. errors: a list that takes the parse error of each syntax when no syntax parses."""
    from rdflib import Graph, Literal, URIRef
    from rdflib.namespace import DC, DCTERMS, OWL, RDF, RDFS
    out = blank_metadata()
    suffix = Path(path).suffix.lower()
    graph, failures = None, []
    for syntax in (("turtle",) if suffix == ".ttl" else ("xml", "turtle")):
        try:
            graph = Graph()
            graph.parse(str(path), format=syntax)
            break
        except Exception as error:  # rdflib raises parser errors of several unrelated classes
            failures.append(f"{syntax}: {type(error).__name__}: {' '.join(str(error).split())[:300]}")
            graph = None
    if graph is None:
        if errors is not None:
            errors.extend(failures)
        return out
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
    out["publisher"] = value(DCTERMS.publisher, DC.publisher, DCTERMS.creator, DC.creator)
    out["edition"] = value(OWL.versionInfo, OWL.versionIRI)
    out["licence"] = value(DCTERMS.license, DC.rights, DCTERMS.rights)
    if isinstance(ontology, URIRef):
        out["url"] = str(ontology)
    return out




def source_metadata(src, entry, errors=None):
    """Metadata of the entry. A field that the entry leaves empty comes from the file."""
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
    meta["sha256"] = sha256_file(src)
    return meta


def entry_class(src):
    suffix = src.suffix.lower()
    if suffix in DOCLING_SUFFIXES:
        return "docling"
    return "structured" if suffix in STRUCTURED else "unsupported"


def main(source_list, out_dir):
    """Extract each entry of source_list to out_dir and write manifest.json. Returns the manifest. ValueError when a
    file of an entry is missing."""
    from importlib.metadata import version
    out_dir = Path(out_dir)
    entries = acquire.read_source_list(source_list)
    (out_dir / DOCLING_DIR).mkdir(parents=True, exist_ok=True)
    files = []
    for item in entries:
        src = acquire.entry_path(source_list, item)
        if not src.is_file():
            raise ValueError(f"entry {item['id']}: no file at {src}")
        errors = []
        kind = entry_class(src)
        entry = {"id": item["id"], "file": src.name, "class": kind, "source_sha256": sha256_file(src),
                 "metadata": source_metadata(src, item, errors)}
        if errors:
            entry["metadata_error"] = "; ".join(errors)
        entry["docling"] = None
        if kind == "structured":
            entry["tools"] = {"rdflib": "metadata only, listed for kb/rdfimport.py"}
        elif kind == "unsupported":
            entry["tools"] = {}
        elif src.suffix.lower() == ".pdf":
            entry["tools"] = {"pdfinfo": tool_version("pdfinfo"), "pypdfium2": version("pypdfium2")}
            entry["pdf"] = pdf_record(src)
        else:
            target = out_dir / DOCLING_DIR / f"{item['id']}.json"
            convert_other(src).save_as_json(target)
            entry["tools"] = {"docling": "Docling, no OCR"}
            entry["docling"] = str(target.relative_to(out_dir))
            entry["docling_sha256"] = sha256_file(target)
        files.append(entry)
    manifest = {"run_date": date.today().isoformat(), "files": files}
    write_json(out_dir / "manifest.json", manifest, 2)
    return manifest


def write_json(path, data, indent=1):
    """Replace the JSON file path after the full text is written to a temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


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


def sequences(record, short_pdf_pages):
    """The sequences of one PDF (key "pdf" of its manifest entry): [{sequence, first_page, last_page}]."""
    pages = record["pages"]
    if pages <= short_pdf_pages:
        return [{"sequence": 1, "first_page": 1, "last_page": pages}]
    marks = [mark for mark in record["outline"] if mark["page"] and 1 <= mark["page"] <= pages]
    starts = []
    if marks:
        top = min(mark["level"] for mark in marks)
        starts = sorted({mark["page"] for mark in marks if mark["level"] == top})
    if not starts or starts[0] != 1:
        starts = [1] + starts
    return [{"sequence": number, "first_page": first,
             "last_page": starts[number] - 1 if number < len(starts) else pages}
            for number, first in enumerate(starts, 1)]


def plan(out_dir, short_pdf_pages=SHORT_PDF_PAGES):
    """Write OUT/pdf/<id>/plan.json for each PDF of the manifest. Returns {id: count of sequences}."""
    if short_pdf_pages < 1:
        raise ValueError("--short-pdf-pages must be 1 or more")
    report = {}
    for entry in read_manifest(out_dir)["files"]:
        if not entry.get("pdf"):
            continue
        record = entry["pdf"]
        parts = sequences(record, short_pdf_pages)
        write_json(pdf_folder(out_dir, entry["id"]) / "plan.json",
                   {"source_id": entry["id"], "pdf": record["path"], "pages": record["pages"],
                    "short_pdf_pages": short_pdf_pages, "sequences": parts})
        report[entry["id"]] = len(parts)
    return report


def read_progress(folder, plan_data):
    """OUT/pdf/<id>/progress.json, or the start state of the plan when the file does not exist. Per sequence:
    next (the start of the open window: first_page, start cursor, attempt; for attempt 2 also last_page and failed,
    the first page and the defects of the failed window), accepted (the accepted windows with their end cursor),
    failed_pages ({page, defects}), outputs (each output path that record_result read) and ended."""
    path = Path(folder) / "progress.json"
    if path.is_file():
        return read_json(path)
    return {"source_id": plan_data["source_id"],
            "sequences": {str(part["sequence"]): {"next": {"first_page": part["first_page"], "start": None,
                                                           "attempt": 1},
                                                  "accepted": [], "failed_pages": [], "outputs": [], "ended": False}
                          for part in plan_data["sequences"]}}


def next_windows(out_dir, short_pdf_pages=SHORT_PDF_PAGES):
    """The open windows: one per sequence that has not ended, for each PDF of the manifest. A window holds
    source_id, pdf (path), sequence, attempt (1 or 2), first_page, last_page, start (cursor {page, text} or None),
    output (path of the agent output file) and prompt (path of the prompt file, relative to the repository root).
    An attempt-1 window holds at most short_pdf_pages pages."""
    windows = []
    for source_id in pdf_ids(out_dir):
        folder = pdf_folder(out_dir, source_id)
        plan_data = read_json(folder / "plan.json")
        progress = read_progress(folder, plan_data)
        for part in plan_data["sequences"]:
            state = progress["sequences"][str(part["sequence"])]
            if state["ended"]:
                continue
            following = state["next"]
            first = following["first_page"]
            last = following.get("last_page") or min(first + short_pdf_pages - 1, part["last_page"])
            name = f"{part['sequence']}-{first}-{following['attempt']}"
            output, number = folder / f"{name}.json", 2
            while str(output) in state["outputs"]:
                output, number = folder / f"{name}-{number}.json", number + 1
            windows.append({"source_id": source_id, "pdf": plan_data["pdf"], "sequence": part["sequence"],
                            "attempt": following["attempt"], "first_page": first, "last_page": last,
                            "start": following["start"], "output": str(output), "prompt": PDF_PROMPT})
    return windows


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
                defects.append(f"{where}: no valid {model.__name__}: {' '.join(str(error).split())[:300]}")
                continue
            if not parsed.prov:
                defects.append(f"{where}: no prov")
            for key in ("captions", "references", "footnotes"):
                for ref in getattr(parsed, key, None) or []:
                    match = re.fullmatch(r"#/texts/(\d+)", ref.cref)
                    if not match or int(match.group(1)) >= len(data.get("texts") or []):
                        defects.append(f"{where}: {key} {ref.cref} names no item of texts")
    return defects


def item_pages(item):
    return {prov["page_no"] for prov in item.get("prov") or [] if isinstance(prov, dict) and "page_no" in prov}


def check_output(window):
    """Defects of the agent output file of the window (kb/EXTRACT.md). An empty list means the output is valid.
    (a) schema: the keys OUTPUT_KEYS, the values of source_id, sequence, first_page and last_page of the window, a
    producer, and items that validate with check_items. (b) continuity: start repeats the start cursor of the
    window; the end cursor page lies inside the window; its text equals the end of the text of the last item of
    texts after whitespace normalization; the end cursor differs from the start cursor. (c) coverage: each page from
    the start page to the end cursor page has an item or is listed in empty_pages."""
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
               for key in ("source_id", "sequence", "first_page", "last_page") if data[key] != window[key]]
    if not isinstance(data["producer"], str) or not data["producer"].strip():
        defects.append("no producer")
    defects += check_items(data)
    if not isinstance(data["empty_pages"], list) or not all(isinstance(p, int) for p in data["empty_pages"]):
        defects.append("empty_pages: no list of page numbers")
    if not isinstance(data["not_found"], list):
        defects.append("not_found: no list")
    if defects:
        return defects
    start, end = window["start"], data["end"]
    if data["start"] != start:
        defects.append(f"start {data['start']!r} differs from the start cursor of the window {start!r}")
    if not isinstance(end, dict) or not isinstance(end.get("page"), int) or not isinstance(end.get("text"), str):
        return defects + ["end: no cursor {page, text}"]
    if not window["first_page"] <= end["page"] <= window["last_page"]:
        defects.append(f"end page {end['page']} lies outside the window")
    last = data["texts"][-1]["text"] if data["texts"] else None
    if last is None or not normalize(end["text"]) or not normalize(last).endswith(normalize(end["text"])):
        defects.append("end text differs from the end of the text of the last text item")
    if start and end["page"] == start["page"] and normalize(end["text"]) == normalize(start["text"]):
        defects.append("end cursor equals the start cursor")
    covered = set(data["empty_pages"])
    for kind in ITEM_LISTS:
        for item in data[kind]:
            covered |= item_pages(item)
    first = start["page"] if start else window["first_page"]
    for page in range(first, end["page"] + 1):
        if page not in covered:
            defects.append(f"page {page} has no item and is not listed in empty_pages")
    return defects


def record_result(window, defects):
    """Record the check result of the open window into OUT/pdf/<id>/progress.json. Valid output: the window is
    accepted, and the next window starts at the end cursor page with the end cursor; the sequence ends when the
    window and the end cursor reach the last page of the sequence. Defects at attempt 1: one retry (attempt 2) from
    the same point with one page fewer (2 or more pages), else with one page earlier as a pre-page and no cursor
    (when the sequence holds that page). Defects at attempt 2, or no changed window: the first page of the window
    fails with the defects, and the next window starts at the page after it with no cursor. Returns the state of
    the sequence."""
    folder = Path(window["output"]).parent
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    part = next(p for p in plan_data["sequences"] if p["sequence"] == window["sequence"])
    state = progress["sequences"][str(window["sequence"])]
    following = state["next"]
    if state["ended"] or following["first_page"] != window["first_page"] or \
            following["attempt"] != window["attempt"]:
        raise ValueError(f"{window['output']}: the window is not the open window of sequence {window['sequence']}")
    state["outputs"].append(window["output"])

    def fail(page, reasons):
        state["failed_pages"].append({"page": page, "defects": reasons})
        if page + 1 > part["last_page"]:
            state.update(next=None, ended=True)
        else:
            state["next"] = {"first_page": page + 1, "start": None, "attempt": 1}

    if not defects:
        end = read_json(window["output"])["end"]
        state["accepted"].append({key: window[key] for key in ("output", "attempt", "first_page", "last_page",
                                                                "start")} | {"end": end})
        if end["page"] >= part["last_page"] and window["last_page"] >= part["last_page"]:
            state.update(next=None, ended=True)
        else:
            state["next"] = {"first_page": end["page"], "start": end, "attempt": 1}
    elif window["attempt"] == 1:
        first, last = window["first_page"], window["last_page"]
        failed = {"first_page": first, "defects": list(defects)}
        if last - first + 1 >= 2:
            state["next"] = {"first_page": first, "last_page": last - 1, "start": window["start"], "attempt": 2,
                             "failed": failed}
        elif first - 1 >= part["first_page"]:
            state["next"] = {"first_page": first - 1, "last_page": last, "start": None, "attempt": 2,
                             "failed": failed}
        else:
            fail(first, list(defects))
    else:
        fail(following["failed"]["first_page"], following["failed"]["defects"] + list(defects))
    write_json(folder / "progress.json", progress)
    return state


def failed_page_text(out_dir, source_id):
    """The text of each failed page of the PDF (pdftotext -f P -l P -layout), for the recovery only:
    [{sequence, page, defects, text}] in page order."""
    folder = pdf_folder(out_dir, source_id)
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    pages = []
    for number, state in progress["sequences"].items():
        for failed in state["failed_pages"]:
            text = run([program("pdftotext"), "-f", failed["page"], "-l", failed["page"], "-layout", "-enc", "UTF-8",
                        plan_data["pdf"], "-"], text=True).stdout
            pages.append({"sequence": int(number), "page": failed["page"], "defects": failed["defects"],
                          "text": text})
    return sorted(pages, key=lambda failed: failed["page"])


def accepted_outputs(folder, plan_data, progress):
    """The accepted windows of the PDF in sequence order, then in acceptance order."""
    return [dict(window, sequence=part["sequence"]) for part in plan_data["sequences"]
            for window in progress["sequences"][str(part["sequence"])]["accepted"]]


def item_key(kind, item):
    """The normalized text of an item: the text of a text item, the cell texts of a table, the description of a
    picture."""
    if kind == "texts":
        return normalize(item.get("text"))
    if kind == "tables":
        return normalize(" ".join(cell.get("text", "") for cell in (item.get("data") or {}).get("table_cells", [])))
    return normalize(((item.get("meta") or {}).get("description") or {}).get("text"))


def start_page(window):
    return window["start"]["page"] if window["start"] else window["first_page"]


def stitch(out_dir, source_id):
    """The code stitch of one PDF after all its sequences end. Reads the failed page text (failed_page_text). Where
    an output without a start cursor starts on or before the end cursor page of the output before it (a pre-page
    retry), code drops each item of the later output on the overlap pages whose page, kind and normalized text equal
    an item of the earlier output. The overlap stays unresolved when no item of the later output matches while both
    outputs hold items on the overlap pages, or when an unmatched text item comes before a matched text item.
    Writes OUT/pdf/<id>/stitch.json: source_id, pdf, outputs, dropped ({output: {kind: [index]}}), overlaps
    ({before, after, pages, dropped, resolved}) and failed_pages. Returns the file content."""
    folder = pdf_folder(out_dir, source_id)
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    if not all(state["ended"] for state in progress["sequences"].values()):
        raise ValueError(f"{source_id}: a sequence has not ended")
    outputs = accepted_outputs(folder, plan_data, progress)
    dropped, overlaps = {}, []
    for before, after in zip(outputs, outputs[1:]):
        if after["start"] is not None or after["first_page"] > before["end"]["page"]:
            continue
        pages = set(range(after["first_page"], before["end"]["page"] + 1))
        earlier, later = read_json(before["output"]), read_json(after["output"])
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
              "outputs": [{key: window[key] for key in ("output", "sequence", "first_page", "last_page", "start",
                                                         "end")} for window in outputs],
              "dropped": dropped, "overlaps": overlaps, "failed_pages": failed_page_text(out_dir, source_id)}
    write_json(folder / "stitch.json", result)
    return result


def recovery_input(out_dir, source_id):
    """The input of the recovery agent of one PDF, or None when the stitch holds no failed page and no unresolved
    overlap: {source_id, pdf, outputs (for each failed page and each unresolved overlap the output paths before and
    after it), failed_pages (with text), stitch (path of stitch.json), output (path of recovery.json), prompt}."""
    folder = pdf_folder(out_dir, source_id)
    data = read_json(folder / "stitch.json")
    unresolved = [overlap for overlap in data["overlaps"] if not overlap["resolved"]]
    if not data["failed_pages"] and not unresolved:
        return None
    sides = []
    for failed in data["failed_pages"]:
        before = [w["output"] for w in data["outputs"] if w["end"]["page"] <= failed["page"]]
        after = [w["output"] for w in data["outputs"] if start_page(w) > failed["page"]]
        sides.append({"failed_page": failed["page"], "before": before[-1] if before else None,
                      "after": after[0] if after else None})
    for overlap in unresolved:
        sides.append({"overlap_pages": overlap["pages"], "before": overlap["before"], "after": overlap["after"]})
    return {"source_id": source_id, "pdf": data["pdf"], "outputs": sides, "failed_pages": data["failed_pages"],
            "stitch": str(folder / "stitch.json"), "output": str(folder / "recovery.json"), "prompt": RECOVERY_PROMPT}


def check_recovery(out_dir, source_id):
    """Check the recovery output OUT/pdf/<id>/recovery.json once: the keys RECOVERY_KEYS, the source_id, a producer
    and items that validate with check_items. Records {output, defects} under the key recovery of progress.json.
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
    plan_data = read_json(folder / "plan.json")
    progress = read_progress(folder, plan_data)
    progress["recovery"] = {"output": str(path), "defects": defects}
    write_json(folder / "progress.json", progress)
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


def assemble(out_dir, source_id):
    """Join the accepted outputs of one PDF, in page order, without the items that stitch dropped, into one
    DoclingDocument. An accepted recovery output (check_recovery without defects) gives the items of each page that
    it holds; the extraction items of that page are dropped. The document holds the body tree, texts, tables,
    pictures, the pages with the page sizes of the manifest and the origin with the SHA-256 of the PDF. Each item
    gets the meta key pdf__producer. Validates the document with DoclingDocument.model_validate, writes
    OUT/docling/<id>.json and writes into the manifest entry docling, docling_sha256 and pdf_gaps (failed pages
    without a recovery item, not_found points, unresolved overlaps without a recovery item). Returns pdf_gaps."""
    from docling_core.types.doc import DoclingDocument, Size
    from docling_core.types.doc.document import DocumentOrigin
    out_dir = Path(out_dir)
    folder = pdf_folder(out_dir, source_id)
    data = read_json(folder / "stitch.json")
    manifest = read_manifest(out_dir)
    entry = next(e for e in manifest["files"] if e["id"] == source_id)
    record = entry["pdf"]
    heights = {number: size[1] for number, size in enumerate(record["page_sizes"], 1)}
    checked = recovery_state(out_dir, source_id)
    recovery = read_json(checked["output"]) if checked and not checked["defects"] else None
    recovered = {page for kind in ITEM_LISTS for item in (recovery or {}).get(kind, []) for page in item_pages(item)}
    parts, not_found = [], []
    for window in data["outputs"]:
        output = read_json(window["output"])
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
            if index in drop.get(kind, []) or (not from_recovery and page in recovered):
                continue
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
    entry.update(docling=str(target.relative_to(out_dir)), docling_sha256=sha256_file(target), pdf_gaps=gaps)
    write_json(out_dir / "manifest.json", manifest, 2)
    return gaps


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", choices=["extract", "plan"], default="extract")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-list", type=Path, metavar="FILE", help="extract: JSON Lines source list")
    parser.add_argument("--short-pdf-pages", type=int, default=SHORT_PDF_PAGES, metavar="N",
                        help="plan: page count of a short PDF and maximum page count of a window")
    args = parser.parse_args()
    try:
        if args.action == "extract":
            if not args.source_list:
                parser.error("extract requires --source-list")
            result = main(args.source_list, args.out)
            print(len(result["files"]), "entries listed")
        else:
            print(json.dumps({"sequences": plan(args.out, args.short_pdf_pages)}))
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(json.dumps({"error": str(error)}))
