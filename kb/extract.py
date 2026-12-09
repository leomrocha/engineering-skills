"""Extraction of the sources to text, images and source metadata.

Reads every .html, .htm, .md, .pdf, .ttl, .owl and .rdf file of --sources (sorted by name).
Writes OUT/txt/<file name>.txt (not for .ttl, .owl, .rdf), OUT/img/<file name>/ and OUT/manifest.json.
The manifest entry of each file holds `metadata`: title, publisher, edition, url, licence, download_url and sha256.
The metadata comes from the file: HTML head, PDF metadata (pdfinfo), owl:Ontology annotations (rdflib),
Markdown front matter or first heading. The optional file <file name>.acquisition.json next to a source supplies
`licence` and `download_url` (the acquisition step writes it) and any field that the file lacks. The command stops
when the key sha256 of that record differs from the SHA-256 of the source file.
A PDF file gives no edition: the fields of pdfinfo hold no edition. An .owl or .rdf file is RDF/XML or Turtle;
the command tries both. A metadata error (parse error, pdfinfo error) goes into the key `metadata_error` of the
manifest entry.
--exclude NAME (repeatable) names a file of --sources that is no source, for example a register file. The manifest
lists the excluded names under the key `excluded`.
Programs: pdftotext, pdfinfo, pdfimages, pdftoppm (Poppler) and tesseract. The command finds each program on PATH
(shutil.which). --bin DIR names another program folder.
Usage: uv run python -B kb/extract.py --sources DIR --out DIR [--exclude NAME ...] [--bin DIR]
"""
import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

PROGRAMS = ("pdftotext", "pdfinfo", "pdfimages", "pdftoppm", "tesseract")
_bin_dir = [None]


def use_bin(folder):
    """Take the programs from folder in the later calls of this process. None: find each program on PATH."""
    _bin_dir[0] = None if folder is None else Path(folder)


def program_path(name):
    """The path of the program name: in the folder of use_bin, else on PATH. None when the program is absent."""
    if _bin_dir[0] is not None:
        path = _bin_dir[0] / name
        return str(path) if path.is_file() else None
    return shutil.which(name)


def program(name):
    """The path of the program name. FileNotFoundError when the program is absent."""
    path = program_path(name)
    if path is None:
        where = f"the folder {_bin_dir[0]}" if _bin_dir[0] is not None else "PATH"
        raise FileNotFoundError(f"program {name} is not in {where}; install it or give --bin DIR")
    return path


MIN_CHARS = 50  # a PDF page has a text layer when pdftotext gives at least this many non-space characters
MIN_IMAGE_PX = 50  # images with width or height below this value are removed
OCR_DPI = 300
OCR_LANG = "eng"
PAGE_SEPARATOR = "=== page {n} ({cls}) ==="


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            ident = dict(attrs).get("id")
            self.out.append("\n\n#[" + tag + (" id=" + ident if ident else "") + "] ")
        if tag in ("p", "li", "tr", "dt", "dd", "br", "div", "pre"):
            self.out.append("\n")
        if tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(raw):
    parser = _TextParser()
    parser.feed(raw)
    text = "".join(parser.out)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text + "\n"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def run(args, **kw):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, **kw)


def tool_version(name):
    res = subprocess.run([program(name), "--version" if name == "tesseract" else "-v"],
                         capture_output=True, text=True)
    lines = (res.stdout + res.stderr).strip().splitlines()
    return lines[0] if lines else ""


def pdf_page_count(pdf):
    out = run([program("pdfinfo"), pdf], text=True).stdout
    return int(re.search(r"^Pages:\s+(\d+)", out, re.M).group(1))


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def extract_images(pdf, img_dir):
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True)
    run([program("pdfimages"), "-png", "-p", pdf, img_dir / "img"])
    kept = skipped = 0
    for png in sorted(img_dir.glob("*.png")):
        w, h = png_size(png)
        if w < MIN_IMAGE_PX or h < MIN_IMAGE_PX:
            png.unlink()
            skipped += 1
        else:
            kept += 1
    if kept == 0:
        shutil.rmtree(img_dir)
    return kept, skipped


def extract_pdf(pdf, img_dir):
    pages = pdf_page_count(pdf)
    classes = []
    parts = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in range(1, pages + 1):
            probe = run([program("pdftotext"), "-f", n, "-l", n, "-enc", "UTF-8", pdf, "-"], text=True).stdout
            if len(re.sub(r"\s", "", probe)) >= MIN_CHARS:
                cls = "text"
                text = run([program("pdftotext"), "-layout", "-f", n, "-l", n, "-enc", "UTF-8", pdf, "-"],
                           text=True).stdout
            else:
                cls = "ocr"
                run([program("pdftoppm"), "-r", OCR_DPI, "-gray", "-f", n, "-l", n, pdf, Path(tmp) / "p"])
                page_img = sorted(Path(tmp).glob("p-*.pgm"))[0]
                text = run([program("tesseract"), page_img, "stdout", "-l", OCR_LANG], text=True).stdout
                page_img.unlink()
            classes.append(cls)
            parts.append(PAGE_SEPARATOR.format(n=n, cls=cls) + "\n" + text.rstrip("\n") + "\n")
    kept, skipped = extract_images(pdf, img_dir)
    return "".join(parts), classes, kept, skipped


STRUCTURED = (".ttl", ".owl", ".rdf")
SUFFIXES = (".html", ".htm", ".md", ".pdf") + STRUCTURED
METADATA_FIELDS = ("title", "publisher", "edition", "url", "licence", "download_url")
ACQUISITION_SUFFIX = ".acquisition.json"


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
    """Title and publisher of the PDF information fields (pdfinfo). The edition stays None: pdfinfo gives no edition
    field, and the field Subject holds a topic. errors: a list that takes the message of a pdfinfo error."""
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


def acquisition_record(src):
    """Fields of the optional acquisition record next to SRC (<file name>.acquisition.json). ValueError when the
    key sha256 of the record differs from the SHA-256 of SRC."""
    path = src.with_name(src.name + ACQUISITION_SUFFIX)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    digest = sha256_file(src)
    if data.get("sha256") and data["sha256"] != digest:
        raise ValueError(f"{path}: sha256 {data['sha256']} differs from the SHA-256 of {src.name} ({digest})")
    out = {}
    for key in METADATA_FIELDS:
        if data.get(key):
            out[key] = data[key]
    if data.get("url") and not out.get("download_url"):
        out["download_url"] = data["url"]
    return out


def source_metadata(src, errors=None):
    suffix = src.suffix.lower()
    if suffix == ".pdf":
        meta = pdf_metadata(src, errors)
    elif suffix == ".md":
        meta = markdown_metadata(src.read_text(encoding="utf-8", errors="replace"))
    elif suffix in STRUCTURED:
        meta = rdf_metadata(src, errors)
    else:
        meta = html_metadata(src.read_text(encoding="utf-8", errors="replace"))
    record = acquisition_record(src)
    for key in ("licence", "download_url"):
        if record.get(key):
            meta[key] = record[key]
    for key in METADATA_FIELDS:
        if not meta.get(key) and record.get(key):
            meta[key] = record[key]
    meta["sha256"] = sha256_file(src)
    return meta


def main(source_dir, out_dir, exclude=()):
    """Extract each source of source_dir to out_dir and write the manifest. exclude: file names of source_dir that
    are no source. ValueError when source_dir holds no file with an excluded name."""
    source_dir = Path(source_dir)
    exclude = sorted(set(exclude))
    absent = [name for name in exclude if not (source_dir / name).is_file()]
    if absent:
        raise ValueError(f"--exclude names no file of {source_dir}: {', '.join(absent)}")
    out_dir = Path(out_dir)
    txt_dir = out_dir / "txt"
    txt_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in source_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in SUFFIXES
                   and not p.name.endswith(ACQUISITION_SUFFIX) and p.name not in exclude)
    entries = []
    for src in files:
        out = txt_dir / (src.name + ".txt")
        errors = []
        entry = {"file": src.name, "source_sha256": sha256_file(src), "metadata": source_metadata(src, errors)}
        if errors:
            entry["metadata_error"] = "; ".join(errors)
        if src.suffix.lower() in STRUCTURED:
            entry["tools"] = {"rdflib": "metadata only, no text output"}
            entry["output"] = None
            entry["output_sha256"] = None
            entries.append(entry)
            continue
        if src.suffix.lower() == ".pdf":
            img_dir = out_dir / "img" / src.name
            text, classes, kept, skipped = extract_pdf(src, img_dir)
            entry["tools"] = {n: tool_version(n) for n in ("pdftotext", "pdfinfo", "pdfimages")}
            args = {
                "pdftotext": f"-layout -f N -l N -enc UTF-8 (text pages; MIN_CHARS={MIN_CHARS} probe without -layout)",
                "pdfimages": f"-png -p (images under {MIN_IMAGE_PX}x{MIN_IMAGE_PX} removed)",
            }
            if "ocr" in classes:
                entry["tools"]["pdftoppm"] = tool_version("pdftoppm")
                entry["tools"]["tesseract"] = tool_version("tesseract")
                args["pdftoppm"] = f"-r {OCR_DPI} -gray -f N -l N"
                args["tesseract"] = f"stdout -l {OCR_LANG}"
            entry["arguments"] = args
            entry["page_classes"] = classes
            entry["image_count"] = kept
            entry["images_skipped_small"] = skipped
            entry["image_dir"] = f"img/{src.name}" if kept else None
        elif src.suffix.lower() == ".md":
            text = src.read_text(encoding="utf-8", errors="replace")
            entry["tools"] = {"markdown_copy": "kb/extract.py, text copy"}
            entry["arguments"] = {"markdown_copy": "UTF-8 text, no change"}
        else:
            text = html_to_text(src.read_text(encoding="utf-8", errors="replace"))
            entry["tools"] = {"html_to_text": "kb/extract.py, Python html.parser"}
            entry["arguments"] = {"html_to_text": "skip script and style; headings, p, li, tr, br as line breaks"}
        data = text.encode("utf-8")
        out.write_bytes(data)
        entry["output"] = f"txt/{out.name}"
        entry["output_sha256"] = sha256_bytes(data)
        entries.append(entry)
    manifest = {"run_date": date.today().isoformat(), "min_chars": MIN_CHARS,
                "min_image_px": MIN_IMAGE_PX, "excluded": exclude, "files": entries}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exclude", action="append", default=[], metavar="NAME",
                        help="file name of --sources that is no source; repeatable")
    parser.add_argument("--bin", type=Path, metavar="DIR", help="folder of the programs; default: PATH")
    args = parser.parse_args()
    use_bin(args.bin)
    try:
        result = main(args.sources, args.out, args.exclude)
    except (OSError, ValueError) as error:
        raise SystemExit(json.dumps({"error": str(error)}))
    print(len(result["files"]), "files extracted")
