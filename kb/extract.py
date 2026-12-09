"""Once-only extraction of the HTML and PDF sources to text and images.

Reads every .html, .htm, .md and .pdf file of _local/sources/ (sorted by name).
Writes tmp/once/txt/<file name>.txt, tmp/once/img/<file name>/ and tmp/once/manifest.json.
Programs: pdftotext, pdfinfo, pdfimages, pdftoppm (Poppler) and tesseract, in /opt/homebrew/bin.
Usage: python3 kb/extract.py [source_dir] [out_dir]
"""
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = Path("/opt/homebrew/bin")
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
    res = subprocess.run([str(BIN / name), "--version" if name == "tesseract" else "-v"],
                         capture_output=True, text=True)
    lines = (res.stdout + res.stderr).strip().splitlines()
    return lines[0] if lines else ""


def pdf_page_count(pdf):
    out = run([BIN / "pdfinfo", pdf], text=True).stdout
    return int(re.search(r"^Pages:\s+(\d+)", out, re.M).group(1))


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def extract_images(pdf, img_dir):
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True)
    run([BIN / "pdfimages", "-png", "-p", pdf, img_dir / "img"])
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
            probe = run([BIN / "pdftotext", "-f", n, "-l", n, "-enc", "UTF-8", pdf, "-"], text=True).stdout
            if len(re.sub(r"\s", "", probe)) >= MIN_CHARS:
                cls = "text"
                text = run([BIN / "pdftotext", "-layout", "-f", n, "-l", n, "-enc", "UTF-8", pdf, "-"],
                           text=True).stdout
            else:
                cls = "ocr"
                run([BIN / "pdftoppm", "-r", OCR_DPI, "-gray", "-f", n, "-l", n, pdf, Path(tmp) / "p"])
                page_img = sorted(Path(tmp).glob("p-*.pgm"))[0]
                text = run([BIN / "tesseract", page_img, "stdout", "-l", OCR_LANG], text=True).stdout
                page_img.unlink()
            classes.append(cls)
            parts.append(PAGE_SEPARATOR.format(n=n, cls=cls) + "\n" + text.rstrip("\n") + "\n")
    kept, skipped = extract_images(pdf, img_dir)
    return "".join(parts), classes, kept, skipped


def rel(path):
    path = Path(path)
    return str(path.relative_to(REPO)) if path.is_relative_to(REPO) else str(path)


def main(source_dir=None, out_dir=None):
    source_dir = Path(source_dir) if source_dir else REPO / "_local" / "sources"
    out_dir = Path(out_dir) if out_dir else REPO / "tmp" / "once"
    txt_dir = out_dir / "txt"
    txt_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in source_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in (".html", ".htm", ".md", ".pdf")
                   and p.name != "REGISTER.md")
    entries = []
    for src in files:
        out = txt_dir / (src.name + ".txt")
        entry = {"file": src.name, "source_sha256": sha256_file(src)}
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
            entry["image_dir"] = rel(img_dir) if kept else None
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
        entry["output"] = rel(out)
        entry["output_sha256"] = sha256_bytes(data)
        entries.append(entry)
    manifest = {"run_date": date.today().isoformat(), "min_chars": MIN_CHARS,
                "min_image_px": MIN_IMAGE_PX, "files": entries}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
    return manifest


if __name__ == "__main__":
    result = main(*sys.argv[1:3])
    print(len(result["files"]), "files extracted")
