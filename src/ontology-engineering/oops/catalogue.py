"""Build catalogue.json from OC-S035.html (OOPS! catalogue page)
and pitfalls.json (Java and JSP data, written by extract_oops.py).
Standard library only.
Run: uv run python src/ontology-engineering/oops/catalogue.py --html FILE --pitfalls FILE --extraction-date YYYY-MM-DD --out FILE [--manifest FILE]"""
import argparse, datetime, json, re, hashlib
from html.parser import HTMLParser
from pathlib import Path

SCRIPT = "src/ontology-engineering/oops/catalogue.py"
EXTRACT = Path(__file__).resolve().with_name("extract_oops.py")
HTML_NAME = "OC-S035.html"
VOID = {"br", "img", "meta", "link", "hr", "input"}
EXTRACTION_SCRIPTS = ["src/ontology-engineering/oops/extract_oops.py", SCRIPT]

# Header block of the catalogue file. The script adds extraction_scripts, extraction_date and the
# two pitfall lists of licence_evidence.
HEADER = {
    "source": "OOPS! pitfall catalogue (OC-S035), https://oops.linkeddata.es/catalogue.jsp; "
              "Java and README files of the OOPS! repository",
    "archive_url": "https://github.com/oeg-upm/OOPS",
    "title": "OOPS! pitfall catalogue, extracted knowledge",
    "description": "Knowledge that scripts extracted from the OOPS! catalogue page and from the OOPS! repository files. "
                   "The file holds extracted knowledge, not the original files. "
                   "Provenance, extraction method and licence are in kb/ontology-engineering/OOPS-PROVENANCE.md.",
    "provenance_document": "kb/ontology-engineering/OOPS-PROVENANCE.md",
    "wayback_machine": "https://web.archive.org/web/2026*/https://oops.linkeddata.es/catalogue.jsp "
                       "(snapshot of 2026-12-04; the exact snapshot URL is not recorded)",
    "licence_statement": "SPDX-License-Identifier: Apache-2.0 (OC-S035-oops-README.md:5; OC-S035-oops-catalogue.jsp:6; "
                         "OC-S035-oops-CheckersCatalogue.java:5; OC-S035-oops-PitfallCategory.java:4; "
                         "OC-S035-oops-PitfallId.java:4; OC-S035-oops-PitfallInfo.java:4). "
                         "No OOPS! file states another licence.",
    "licence": "Apache-2.0 (SPDX-License-Identifier: Apache-2.0 in OC-S035-oops-README.md:5 and the Java and JSP headers); "
               "copyright 2014 Maria Poveda Villalon, 2025 Pieter Hijma, 2025 Robin Vobruba",
}
LICENCE_STATEMENT = ("The Apache-2.0 headers are in the README, Java and JSP files of the OOPS! repository. "
                     "The page OC-S035.html holds no licence statement.")
LICENCE_OPEN_POINT = ("The licence of the page text of the pitfalls of the second list has no recorded evidence. "
                      "The owner of this repository decides: record a locator in the Apache-2.0 repository for each of "
                      "these texts, or remove these entries. The repository holds no copy of the Apache-2.0 licence text "
                      "and no change notice for this file.")

# Role of each input file in the key inputs, by kind of input.
ROLE_HTML = "source file: the saved page https://oops.linkeddata.es/catalogue.jsp"
ROLE_PITFALLS = ("work file of the catalogue build: the pitfall records that "
                 "src/ontology-engineering/oops/extract_oops.py wrote; not in the repository")
ROLE_EXTRACT = "script of the catalogue build: src/ontology-engineering/oops/extract_oops.py"
ROLE_MANIFEST = "manifest of kb/extract.py for the source folder; not in the repository"

# Inputs of the catalogue build that ran catalogue.py from outside the repository. The catalogue file of that
# build recorded these SHA-256 values.
# No file in the repository has these SHA-256 values. The script writes these records in each run, so that the
# key inputs keeps this evidence.
RECORDED_INPUTS = [
    {"name": "extract_oops.py",
     "role": "work script of the catalogue build that ran catalogue.py from outside the repository; "
             "the file is absent from the repository; "
             "the catalogue file of that build recorded this SHA-256",
     "sha256": "4a269f2d274969ffe51632c02208be3f640e708305d7cf2239c45cc5c4a9b615"},
    {"name": "manifest.json",
     "role": "manifest of kb/extract.py for the source folder, an input of the catalogue build that ran "
             "catalogue.py from outside the repository; "
             "the file is absent from the repository; the catalogue file of that build recorded this SHA-256",
     "sha256": "4ff8c25e861266c9b7ea8b712115d406176929b28a35eb2130cb765a97d0555e"},
]


def ws(s):
    return re.sub(r"\s+", " ", s).strip()


class Page(HTMLParser):
    """Collects accordion items: header button text, badge text, body text, with line numbers."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []        # (tag, class, id)
        self.items = []        # accordion items in document order
        self.cur = None
        self.section = "pitfalls"
        self.mode = None       # "button", "badge", "body"
        self.mode_depth = None
        self.h3 = None

    def path(self):
        return "/".join(t + ("#" + i if i else "") + ("." + c.replace(" ", ".") if c and t != "html" else "")
                        for t, c, i in self.stack if t not in ("html",))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        line = self.getpos()[0]
        if tag == "br" and self.mode:
            self.buf.append(" ")
        if tag in VOID:
            return
        self.stack.append((tag, a.get("class", ""), a.get("id", "")))
        cls = a.get("class", "") or ""
        if tag == "h3" and a.get("id") == "references":
            self.section = "references"
        if tag == "div" and "accordion-item" in cls.split():
            self.cur = {"section": self.section, "line": line, "path": self.path(),
                        "header_id": None, "button": "", "badge": "", "badge_class": "", "body": "",
                        "button_line": None, "body_line": None, "badge_line": None}
            self.items.append(self.cur)
        elif self.cur is not None:
            if tag == "h2":
                self.cur["header_id"] = a.get("id")
            elif tag == "button" and self.mode is None:
                self.mode, self.buf, self.mode_depth = "button", [], len(self.stack)
                self.cur["button_line"] = line
                self.cur["button_path"] = self.path()
            elif tag == "span" and "badge" in cls.split() and self.mode == "button":
                self.cur["button"] = ws("".join(self.buf)) if self.cur["button"] == "" else self.cur["button"]
                self.mode, self.buf, self.mode_depth = "badge", [], len(self.stack)
                self.cur["badge_class"] = cls
                self.cur["badge_line"] = line
                self.cur["badge_path"] = self.path()
            elif tag == "div" and "accordion-body" in cls.split():
                self.mode, self.buf, self.mode_depth = "body", [], len(self.stack)
                self.cur["body_line"] = line
                self.cur["body_path"] = self.path()

    def handle_data(self, data):
        if self.mode:
            self.buf.append(data)

    def handle_endtag(self, tag):
        if tag in VOID or not self.stack:
            return
        if self.mode and len(self.stack) == self.mode_depth and self.stack[-1][0] == tag:
            text = ws("".join(self.buf))
            if self.mode == "button":
                if not self.cur["button"]:
                    self.cur["button"] = text
            elif self.mode == "badge":
                self.cur["badge"] = text
                self.mode, self.buf = "button", []
                self.stack.pop()
                return
            elif self.mode == "body":
                self.cur["body"] = text
            self.mode = None
        self.stack.pop()


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def examples_of(text):
    out = []
    for s in re.split(r"(?<=[.;])\s+", text):
        if re.search(r"\bexamples?\b|\be\.g\.", s, re.I):
            out.append(s.strip())
    return out


def header(pitfalls, extraction_date):
    """Header block: the fixed fields, the scripts, the date and the pitfalls by licence evidence."""
    out = {}
    for key, value in HEADER.items():
        if key == "licence_statement":
            out["extraction_scripts"] = list(EXTRACTION_SCRIPTS)
        out[key] = value
    out["extraction_date"] = extraction_date
    in_file = [p["id"] for p in pitfalls if any(f != HTML_NAME for f in p["source_files"])]
    out["licence_evidence"] = {
        "statement": LICENCE_STATEMENT,
        "pitfalls_with_text_in_a_file_with_an_apache_2_0_header": in_file,
        "pitfalls_with_text_in_the_page_only": [p["id"] for p in pitfalls if p["id"] not in in_file],
        "open_point": LICENCE_OPEN_POINT,
    }
    return out


def iso_date(text):
    return datetime.date.fromisoformat(text).isoformat()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--html", required=True, type=Path, help="path of the saved page OC-S035.html")
    ap.add_argument("--pitfalls", required=True, type=Path, help="path of the pitfalls.json file of extract_oops.py")
    ap.add_argument("--extraction-date", required=True, type=iso_date,
                    help="date of the extraction run, YYYY-MM-DD; the header key extraction_date holds it")
    ap.add_argument("--out", required=True, type=Path, help="path of the catalogue.json file to write")
    ap.add_argument("--manifest", type=Path, help="optional manifest file; the key inputs holds its SHA-256")
    a = ap.parse_args()
    HTML, JAVA, OUT = a.html, a.pitfalls, a.out
    page = Page()
    page.feed(HTML.read_text(encoding="utf-8"))
    java = json.loads(JAVA.read_text(encoding="utf-8"))

    html_p, html_refs = {}, []
    for it in page.items:
        if it["section"] == "pitfalls":
            m = re.match(r"^(P\d{2}(?:-[A-Z])?)\.\s*(.*)$", it["button"])
            if not m:
                raise SystemExit("unparsed pitfall header at line %s: %r" % (it["line"], it["button"]))
            pid, title = m.group(1), m.group(2)
            title = ws(title)
            body = it["body"]
            html_p[pid] = {
                "id": pid, "title": title, "description": body,
                "importance": it["badge"].upper(),
                "refs": sorted({int(x) for x in re.findall(r"\[(\d+)\]", body)}),
                "examples": examples_of(body),
                "locators": {
                    "title": {"file": HTML_NAME, "line": it["button_line"], "path": it["button_path"]},
                    "importance": {"file": HTML_NAME, "line": it["badge_line"], "path": it["badge_path"]},
                    "description": {"file": HTML_NAME, "line": it["body_line"], "path": it["body_path"]},
                },
            }
        else:
            m = re.match(r"^\[(\d+)\]\s*(.*)$", it["button"])
            html_refs.append({
                "ref": int(m.group(1)), "authors_year": m.group(2), "title_text": it["body"],
                "locator": {"file": HTML_NAME, "line": it["line"], "path": it["path"]},
            })

    java_p = {p["id"]: p for p in java["pitfalls"]}
    jsp = java["jsp"]
    jsp_title = {"P%02d" % o["numeral"]: o for o in jsp["title_overrides"]}

    pitfalls = []
    for pid in sorted(set(html_p) | set(java_p)):
        h, j = html_p.get(pid), java_p.get(pid)
        rec = {"id": pid, "source_files": [], "title": None, "description": None, "importance": None,
               "categories": [], "examples": [], "references": [], "texts": {}, "locators": {}}
        if h:
            rec["source_files"].append(HTML_NAME)
            rec["texts"][HTML_NAME] = {"title": h["title"], "description": h["description"]}
            rec["locators"][HTML_NAME] = h["locators"]
            rec["title"], rec["description"] = h["title"], h["description"]
            rec["importance"] = h["importance"]
            rec["examples"] = [{"text": e, "source_file": HTML_NAME, "locator": h["locators"]["description"]}
                               for e in h["examples"]]
            rec["references"] = [{"ref": n, "source_file": HTML_NAME, "locator": h["locators"]["description"]}
                                 for n in h["refs"]]
        if j:
            f = j["locator"]["file"]
            rec["source_files"].append(f)
            t = {"title": j["title"], "description": j["explanation"]}
            rec["texts"][f] = t
            rec["locators"][f] = {"title": j["locator"], "description": j["locator"],
                                  "importance": j["locator"], "categories": j["locator"]}
            rec["categories"] = j["categories"]
            rec["implementation_status"] = j["status"]
            rec["arity"] = j["arity"]
            if rec["title"] is None:
                rec["title"], rec["description"] = j["title"], j["explanation"]
            if rec["importance"] is None:
                rec["importance"] = j["importance"]
            elif rec["importance"] != j["importance"]:
                rec["importance_conflict"] = {HTML_NAME: rec["importance"], f: j["importance"]}
        if pid in jsp_title:
            jf = jsp_title[pid]["locator"]["file"]
            rec["source_files"].append(jf)
            rec["texts"][jf] = {"title": jsp_title[pid]["title"]}
            rec["locators"][jf] = {"title": jsp_title[pid]["locator"]}
        rec["texts_differ"] = len({(ws(v["title"]), ws(v.get("description") or "")) for k, v in rec["texts"].items()
                                   if "description" in v}) > 1
        rec["titles_differ"] = len({ws(v["title"]).replace(" ", "") for v in rec["texts"].values()}) > 1
        pitfalls.append(rec)

    cats = [dict(c) for c in java["categories"]]
    levels = [{"java": k, "page_label": v, "locator": jsp["importance_label_locator"]}
              for k, v in jsp["importance_labels"].items()]
    inputs = [{"name": p.name, "role": role, "sha256": sha(p)} for p, role in
              ((HTML, ROLE_HTML), (JAVA, ROLE_PITFALLS), (EXTRACT, ROLE_EXTRACT))
              + (((a.manifest, ROLE_MANIFEST),) if a.manifest else ())]
    inputs += [dict(record) for record in RECORDED_INPUTS]
    html_only = sorted(set(html_p) - set(java_p))
    java_only = sorted(set(java_p) - set(html_p))
    ids = [p["id"] for p in pitfalls]
    checks = {
        "pitfall_count": len(pitfalls),
        "html_pitfall_count": len(html_p),
        "java_pitfall_count": len(java_p),
        "ids_unique": len(ids) == len(set(ids)),
        "every_pitfall_has_title": all(p["title"] for p in pitfalls),
        "every_pitfall_has_description": all(p["description"] for p in pitfalls),
        "ids_in_html_only": html_only,
        "ids_in_java_only": java_only,
        "ids_P01_to_P41_complete": ids == ["P%02d" % n for n in range(1, 42)],
        "ids_with_differing_description_text_after_whitespace_normalisation": [p["id"] for p in pitfalls if p["texts_differ"]],
        "ids_with_differing_titles_across_files": [p["id"] for p in pitfalls if p["titles_differ"]],
        "ids_with_importance_conflict": [p["id"] for p in pitfalls if "importance_conflict" in p],
        "category_count": len(cats),
        "flavour_ids_present": [i for i in ids if "-" in i],
        "dimensions_in_html": False,
    }
    out = {
        "header": header(pitfalls, a.extraction_date),
        "detection_logic": "not in the sources; the Checker classes of OOPS! are absent",
        "pitfalls": pitfalls,
        "categories": cats,
        "importance_levels": levels,
        "html_references": html_refs,
        "inputs": inputs,
        "checks": checks,
        "notes": ["The HTML page lists no categories or dimensions per pitfall. Categories come only from the Java file, for 8 pitfalls.",
                  "No pitfall id has a flavour suffix such as P40-A."],
        "generated_by": SCRIPT,
    }
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(checks, indent=1))


if __name__ == "__main__":
    main()
