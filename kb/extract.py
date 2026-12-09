"""Extraction of the sources of a source list to DoclingDocument files, an image list and source metadata.

Commands (the first argument; the default is extract):
  extract  --source-list FILE --out DIR
      Reads each file at the local path of each entry of the JSON Lines source list (written by kb/acquire.py).
      It never downloads a file and never writes the source list.
      .html, .htm, .md and .pdf: Docling converts the file to one DoclingDocument JSON file OUT/docling/<id>.json
        (Docling OCR is off). A PDF page has a text layer when pdftotext gives at least MIN_CHARS non-space
        characters. Pages without a text layer stay empty in the DoclingDocument.
      .ttl, .owl, .rdf: structured files. The manifest lists them with class `structured` for kb/rdfimport.py.
        They are not converted.
      Other suffixes (for example .java, .jsp): the manifest lists them with class `unsupported`.
      Writes OUT/manifest.json: per entry the id, file, class, metadata (title, publisher, edition, url, licence,
      download_url, sha256), the DoclingDocument file and, for a PDF, page_classes ("text" or "image" per page).
      The metadata of the entry wins. A field that the entry leaves empty comes from the file: HTML head, PDF
      metadata (pdfinfo), owl:Ontology annotations (rdflib), Markdown front matter or first heading.
      Renders each PDF page without a text layer and each PDF figure (a Docling picture on a page with a text
      layer) to a PNG with pdftoppm (Poppler) and writes the image list OUT/ocr/images.json:
      {"count": N, "images": [{id, source_id, kind (page or figure), page, bbox [left, top, right, bottom] in PDF
      points from the top left of the page, image (path relative to OUT), docling (path of the target
      DoclingDocument file relative to OUT), width_px, height_px, dpi}]}. No code runs OCR.
  split  --out DIR --ocr-agents N
      Reads OUT/ocr/images.json and writes OUT/ocr/group-1/group.json to OUT/ocr/group-N/group.json with the images
      that have no valid result file. The images go round robin in document order and page order to the groups. A
      group file holds {"group": K, "images": [...]}. N is the count that the caller chooses. The command holds no
      maximum.
  merge  --out DIR
      Reads for each image of OUT/ocr/images.json the agent result next to the image: the image path with the
      suffix .ocr.json in place of .png (image x-p0003.png, result x-p0003.ocr.json; the name x-p0003.png.ocr.json
      is no result file). Content: {"producer": MODEL_ID, "items": [{"text", "label", "page", "bbox",
      "producer"}]}. The keys producer and items are required: another key name (for example producer_model_id)
      is no producer. bbox is [left, top, right, bottom] in pixels of the image from its top left. label is a
      DocItemLabel value of Docling (text, section_header, list_item, caption, footnote, formula, code,
      page_header, page_footer, title); another label becomes text, and merge reads no other key of an item.
      page defaults to the page of the image. producer of an item defaults to the producer of the file. The
      command writes each item into the target DoclingDocument file, with the page, the bounding box in page
      points and the key ocr__producer and ocr__image in the item meta, and writes the new SHA-256 of the file
      into manifest.json. It skips an image that the DoclingDocument file already holds. It reports the images
      without a result file (missing) and the images whose result file has a defect (invalid: no JSON object, no
      items list, no producer, no item with text); it writes no item of a file with a defect.
Programs: pdftotext, pdfinfo and pdftoppm (Poppler) from PATH (shutil.which).
Usage: uv run python -B kb/extract.py [extract] --source-list FILE --out DIR
       uv run python -B kb/extract.py split --out DIR --ocr-agents N
       uv run python -B kb/extract.py merge --out DIR
"""
import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import acquire  # noqa: E402

PROGRAMS = ("pdftotext", "pdfinfo", "pdftoppm")


def program(name):
    """The path of the program name on PATH. FileNotFoundError when the program is absent."""
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(f"program {name} is not on PATH; install it")
    return path


MIN_CHARS = 50  # a PDF page has a text layer when pdftotext gives at least this many non-space characters
MIN_IMAGE_PX = 50  # figures with width or height below this value in pixels are not listed
IMAGE_DPI = 150
DOCLING_DIR = "docling"
OCR_DIR = "ocr"
DOCLING_SUFFIXES = (".html", ".htm", ".md", ".pdf")
STRUCTURED = (".ttl", ".owl", ".rdf")
METADATA_FIELDS = ("title", "publisher", "edition", "url", "licence", "download_url")
OCR_LABELS = ("text", "section_header", "list_item", "caption", "footnote", "formula", "code", "page_header",
              "page_footer", "title")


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


def page_classes(pdf, pages):
    """"text" or "image" for each page 1..pages: a page is "text" when pdftotext gives MIN_CHARS non-space characters."""
    classes = []
    for n in range(1, pages + 1):
        probe = run([program("pdftotext"), "-f", n, "-l", n, "-enc", "UTF-8", pdf, "-"], text=True).stdout
        classes.append("text" if len(re.sub(r"\s", "", probe)) >= MIN_CHARS else "image")
    return classes


def models_present():
    """True when the Docling layout model and the Docling table model are in the local Hugging Face cache. The check
    makes no download and no network call."""
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from huggingface_hub import scan_cache_dir
    needed = {PdfPipelineOptions().layout_options.model_spec.repo_id, "docling-project/docling-models"}
    try:
        cached = {repo.repo_id for repo in scan_cache_dir().repos if any(r.size_on_disk for r in repo.revisions)}
    except Exception:  # an absent cache folder raises an error of huggingface_hub
        return False
    return needed <= cached


_converters = {}


def converter(kind):
    """A Docling converter, one per kind ("pdf" or "other") and process. Docling OCR is off for PDF."""
    if kind not in _converters:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
        if kind == "pdf":
            options = PdfPipelineOptions(do_ocr=False)
            _converters[kind] = DocumentConverter(
                allowed_formats=[InputFormat.PDF],
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
        else:
            _converters[kind] = DocumentConverter(allowed_formats=[InputFormat.HTML, InputFormat.MD])
    return _converters[kind]


def convert_other(path):
    """DoclingDocument of an HTML or Markdown file."""
    return converter("other").convert(str(path)).document


def convert_pdf(path, name, classes, sizes):
    """DoclingDocument of a PDF. A PDF with no text-layer page gets a document that holds only its pages."""
    if "text" in classes:
        return converter("pdf").convert(str(path)).document
    from docling_core.types.doc import DoclingDocument, Size
    document = DoclingDocument(name=name)
    for number, (width, height) in enumerate(sizes, 1):
        document.add_page(number, Size(width=width, height=height))
    return document


def render(pdf, page, target, box=None, dpi=IMAGE_DPI):
    """Render page (1-based) of pdf to the PNG target with pdftoppm. box (left, top, right, bottom) in points from the
    top left crops the page. Returns the size of the PNG in pixels."""
    args = [program("pdftoppm"), "-png", "-r", dpi, "-f", page, "-l", page, "-singlefile"]
    if box:
        scale = dpi / 72
        left, top, right, bottom = (int(box[0] * scale), int(box[1] * scale),
                                    int(round(box[2] * scale)), int(round(box[3] * scale)))
        args += ["-x", left, "-y", top, "-W", max(right - left, 1), "-H", max(bottom - top, 1)]
    target = Path(target)
    run(args + [pdf, target.with_suffix("")])
    with open(target, "rb") as f:
        return struct.unpack(">II", f.read(24)[16:24])


def figure_boxes(document, classes, sizes):
    """Pictures of the DoclingDocument on pages with a text layer: list of (page, box) with box
    (left, top, right, bottom) in points from the top left, in document order."""
    out = []
    for picture in document.pictures:
        for prov in picture.prov[:1]:
            page = prov.page_no
            if not 1 <= page <= len(classes) or classes[page - 1] != "text":
                continue
            height = sizes[page - 1][1]
            box = prov.bbox.to_top_left_origin(height)
            out.append((page, (box.l, box.t, box.r, box.b)))
    return out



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


def image_id(source_id, page, kind, number):
    return f"{source_id}-p{page:04d}" if kind == "page" else f"{source_id}-p{page:04d}-fig{number:02d}"


def main(source_list, out_dir):
    """Extract each entry of source_list to out_dir and write manifest.json and ocr/images.json. Returns the
    manifest. ValueError when a file of an entry is missing or two entries share a DoclingDocument file name."""
    out_dir = Path(out_dir)
    entries = acquire.read_source_list(source_list)
    (out_dir / DOCLING_DIR).mkdir(parents=True, exist_ok=True)
    ocr_dir = out_dir / OCR_DIR
    ocr_dir.mkdir(parents=True, exist_ok=True)
    files, images = [], []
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
        else:
            target = out_dir / DOCLING_DIR / f"{item['id']}.json"
            if src.suffix.lower() == ".pdf":
                sizes = pdf_page_sizes(src)
                classes = page_classes(src, len(sizes))
                document = convert_pdf(src, item["id"], classes, sizes)
                entry["tools"] = {"docling": "Docling, OCR off", **{n: tool_version(n) for n in PROGRAMS}}
                entry["page_classes"] = classes
                number = {}
                for page, cls in enumerate(classes, 1):
                    if cls == "image":
                        name = image_id(item["id"], page, "page", 0)
                        path = ocr_dir / "images" / item["id"] / f"{name}.png"
                        path.parent.mkdir(parents=True, exist_ok=True)
                        width, height = render(src, page, path)
                        images.append(dict(id=name, source_id=item["id"], kind="page", page=page,
                                           bbox=[0, 0, sizes[page - 1][0], sizes[page - 1][1]],
                                           image=str(path.relative_to(out_dir)),
                                           docling=str(target.relative_to(out_dir)),
                                           width_px=width, height_px=height, dpi=IMAGE_DPI))
                for page, box in figure_boxes(document, classes, sizes):
                    scale = IMAGE_DPI / 72
                    if (box[2] - box[0]) * scale < MIN_IMAGE_PX or (box[3] - box[1]) * scale < MIN_IMAGE_PX:
                        continue
                    number[page] = number.get(page, 0) + 1
                    name = image_id(item["id"], page, "figure", number[page])
                    path = ocr_dir / "images" / item["id"] / f"{name}.png"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    width, height = render(src, page, path, box)
                    images.append(dict(id=name, source_id=item["id"], kind="figure", page=page,
                                       bbox=[round(v, 2) for v in box], image=str(path.relative_to(out_dir)),
                                       docling=str(target.relative_to(out_dir)),
                                       width_px=width, height_px=height, dpi=IMAGE_DPI))
            else:
                document = convert_other(src)
                entry["tools"] = {"docling": "Docling, no OCR"}
            document.save_as_json(target)
            entry["docling"] = str(target.relative_to(out_dir))
            entry["docling_sha256"] = sha256_file(target)
        files.append(entry)
    (ocr_dir / "images.json").write_text(json.dumps({"count": len(images), "images": images}, indent=1) + "\n",
                                         encoding="utf-8")
    manifest = {"run_date": date.today().isoformat(), "min_chars": MIN_CHARS, "min_image_px": MIN_IMAGE_PX,
                "image_dpi": IMAGE_DPI, "files": files}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
    return manifest


def read_images(out_dir):
    """The image list OUT/ocr/images.json: {count, images}. ValueError when the file is missing."""
    path = Path(out_dir) / OCR_DIR / "images.json"
    if not path.is_file():
        raise ValueError(f"{path} is missing; run extract first")
    return json.loads(path.read_text(encoding="utf-8"))


def result_path(out_dir, image):
    """Path of the agent result of an image: the image path with the suffix .ocr.json in place of .png."""
    return (Path(out_dir) / image["image"]).with_suffix(".ocr.json")


def result_problem(out_dir, image):
    """The defect of the agent result file of an image, else None. Defects: no result file, a file that is not a
    JSON object, no list under the key items, an item without the key producer in a file without the key producer,
    no item with text."""
    path = result_path(out_dir, image)
    if not path.is_file():
        return f"no result file {path.name}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return f"{path.name}: no JSON ({error})"
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return f"{path.name}: no list under the key items"
    if any(not isinstance(item, dict) for item in data["items"]):
        return f"{path.name}: an item is not a JSON object"
    if not data.get("producer") and any(not item.get("producer") for item in data["items"]):
        return f"{path.name}: no key producer in the file and in an item"
    if not any((item.get("text") or "").strip() for item in data["items"]):
        return f"{path.name}: no item with text"
    return None


def waiting_images(out_dir):
    """The images of the image list whose result file has a defect (result_problem), in list order."""
    return [image for image in read_images(out_dir)["images"] if result_problem(out_dir, image)]


def read_groups(out_dir):
    """The image lists of the files OUT/ocr/group-K/group.json, in the order of K. An empty list when no file exists."""
    files = sorted((Path(out_dir) / OCR_DIR).glob("group-*/group.json"),
                   key=lambda path: int(path.parent.name.split("-", 1)[1]))
    return [json.loads(path.read_text(encoding="utf-8"))["images"] for path in files]


def split(out_dir, agents):
    """Write OUT/ocr/group-K/group.json for K in 1..agents with the images that wait for a valid result file
    (waiting_images): waiting image i (document order, page order) goes to group i mod agents + 1. The command
    removes the earlier group folders first. Returns the count of images per group."""
    if agents < 1:
        raise ValueError("--ocr-agents must be 1 or more")
    out_dir = Path(out_dir)
    listing = waiting_images(out_dir)
    for old in (out_dir / OCR_DIR).glob("group-*"):
        if old.is_dir():
            shutil.rmtree(old)
    groups = [[] for _ in range(agents)]
    for index, image in enumerate(listing):
        groups[index % agents].append(image)
    for number, members in enumerate(groups, 1):
        folder = out_dir / OCR_DIR / f"group-{number}"
        folder.mkdir(parents=True)
        (folder / "group.json").write_text(json.dumps({"group": number, "images": members}, indent=1) + "\n",
                                           encoding="utf-8")
    return [len(members) for members in groups]


def merge(out_dir):
    """Write the agent results into the DoclingDocument files and the new SHA-256 of each changed file into
    manifest.json (key docling_sha256). Returns {merged, items, already_merged, missing, invalid, skipped_items}:
    counts, the ids of the images without a result file, and {id, reason} for each image whose result file has
    another defect (result_problem). merge writes no item of a file with a defect."""
    from docling_core.types.doc import (BaseMeta, BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument,
                                        ProvenanceItem)
    out_dir = Path(out_dir)
    report = dict(merged=0, items=0, already_merged=0, missing=[], invalid=[], skipped_items=0)
    documents = {}
    for image in read_images(out_dir)["images"]:
        result = result_path(out_dir, image)
        if not result.is_file():
            report["missing"].append(image["id"])
            continue
        problem = result_problem(out_dir, image)
        if problem:
            report["invalid"].append(dict(id=image["id"], reason=problem))
            continue
        target = out_dir / image["docling"]
        if image["docling"] not in documents:
            documents[image["docling"]] = DoclingDocument.model_validate_json(target.read_text(encoding="utf-8"))
        document = documents[image["docling"]]
        if any(getattr(t.meta, "ocr__image", None) == image["id"] for t in document.texts if t.meta):
            report["already_merged"] += 1
            continue
        data = json.loads(result.read_text(encoding="utf-8"))
        left, top, right, bottom = image["bbox"]
        sx = (right - left) / image["width_px"]
        sy = (bottom - top) / image["height_px"]
        for item in data.get("items", []):
            text = (item.get("text") or "").strip()
            producer = item.get("producer") or data.get("producer")
            if not text or not producer:
                report["skipped_items"] += 1
                continue
            page = int(item.get("page") or image["page"])
            box = item.get("bbox") or [0, 0, image["width_px"], image["height_px"]]
            prov = ProvenanceItem(
                page_no=page, charspan=(0, len(text)),
                bbox=BoundingBox(l=left + box[0] * sx, t=top + box[1] * sy, r=left + box[2] * sx,
                                 b=top + box[3] * sy, coord_origin=CoordOrigin.TOPLEFT))
            label = item.get("label") if item.get("label") in OCR_LABELS else "text"
            if label == "section_header":
                node = document.add_heading(text, level=int(item.get("level") or 1), prov=prov)
            elif label == "title":
                node = document.add_title(text, prov=prov)
            else:
                node = document.add_text(label=DocItemLabel(label), text=text, prov=prov)
            node.meta = BaseMeta.model_validate({"ocr__producer": producer, "ocr__image": image["id"]})
            report["items"] += 1
        report["merged"] += 1
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, document in documents.items():
        document.save_as_json(out_dir / name)
        for entry in manifest["files"]:
            if entry.get("docling") == name:
                entry["docling_sha256"] = sha256_file(out_dir / name)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", choices=["extract", "split", "merge"], default="extract")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-list", type=Path, metavar="FILE", help="extract: JSON Lines source list")
    parser.add_argument("--ocr-agents", type=int, metavar="N", help="split: count of OCR agents, chosen by the caller")
    args = parser.parse_args()
    try:
        if args.action == "extract":
            if not args.source_list:
                parser.error("extract requires --source-list")
            result = main(args.source_list, args.out)
            print(len(result["files"]), "entries listed")
        elif args.action == "split":
            if not args.ocr_agents:
                parser.error("split requires --ocr-agents")
            print(json.dumps({"groups": split(args.out, args.ocr_agents)}))
        else:
            print(json.dumps(merge(args.out)))
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(json.dumps({"error": str(error)}))
