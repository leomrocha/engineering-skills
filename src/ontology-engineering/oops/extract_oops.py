"""Write pitfalls.json from the OOPS! Java and JSP files of the sources folder.
Standard library only. Run: uv run python src/ontology-engineering/oops/extract_oops.py --sources DIR --out FILE"""
import argparse, json, re, os
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--sources", required=True, help="folder with the OC-S035-oops-*.java and OC-S035-oops-catalogue.jsp files")
ap.add_argument("--out", required=True, help="path of the pitfalls.json file to write")
args_ = ap.parse_args()
SRC = os.path.join(args_.sources, "")
OUT = args_.out
CK = "OC-S035-oops-CheckersCatalogue.java"
PC = "OC-S035-oops-PitfallCategory.java"
JSP = "OC-S035-oops-catalogue.jsp"

def read(n): return open(SRC + n, encoding="utf-8").read()
def line_of(text, pos): return text.count("\n", 0, pos) + 1

def matching(text, start):
    """index of ')' matching '(' at start, skipping string literals"""
    d = 0; i = start; instr = False
    while i < len(text):
        c = text[i]
        if instr:
            if c == "\\": i += 1
            elif c == '"': instr = False
        else:
            if c == '"': instr = True
            elif c == "(": d += 1
            elif c == ")":
                d -= 1
                if d == 0: return i
        i += 1
    raise ValueError

def java_strings(s):
    out = []
    for m in re.finditer(r'"((?:[^"\\]|\\.)*)"', s):
        out.append(re.sub(r'\\(.)', lambda k: {"n": "\n", "t": "\t"}.get(k.group(1), k.group(1)), m.group(1)))
    return "".join(out)

def split_top(s):
    parts = []; d = 0; instr = False; cur = ""; i = 0
    while i < len(s):
        c = s[i]
        if instr:
            cur += c
            if c == "\\": i += 1; cur += s[i]
            elif c == '"': instr = False
        else:
            if c == '"': instr = True; cur += c
            elif c in "(": d += 1; cur += c
            elif c == ")": d -= 1; cur += c
            elif c == "," and d == 0: parts.append(cur); cur = ""
            else: cur += c
        i += 1
    parts.append(cur)
    return parts

items = []
t = read(CK)
for m in re.finditer(r'new CheckerInfo\(', t):
    s = m.end() - 1; e = matching(t, s)
    args = split_top(t[s + 1:e])
    pid = int(re.search(r'CheckerId\((\d+)\)', args[0]).group(1))
    cats = re.findall(r"PitfallCategoryId\('(\w)', (\d+)\)", args[1])
    items.append({
        "id": "P%02d" % pid, "numeral": pid,
        "categories": ["%s%s" % c for c in cats],
        "importance": args[2].strip().split(".")[-1],
        "title": java_strings(args[3]),
        "explanation": java_strings(args[4]),
        "arity": args[5].strip().split(".")[-1],
        "status": "unimplemented (listed in CHECKER_INFOS_UNIMPLEMENTED)",
        "locator": {"file": CK, "line": line_of(t, m.start())},
    })

cats = []
t = read(PC)
for m in re.finditer(r'create\(id2category,\s*new PitfallCategoryId\(\'(\w)\', (\d+)\),\s*(null|new PitfallCategoryId\(\'(\w)\', (\d+)\)),\s*(null|"[^"]*")\);', t):
    cats.append({
        "id": "%s%s" % (m.group(1), m.group(2)),
        "parent": None if m.group(3) == "null" else "%s%s" % (m.group(4), m.group(5)),
        "title": None if m.group(6) == "null" else m.group(6)[1:-1],
        "locator": {"file": PC, "line": line_of(t, m.start())},
    })

j = read(JSP)
jsp = {
    "pitfall_number_list_with_plain_title": [int(x) for x in re.search(r'List\.of\(([\d, ]+)\)\.contains', j).group(1).split(",")],
    "title_overrides": [{"numeral": 3, "title": 'Creating the relationship "is" instead of using "rdfs:subClassOf", "rdf:type" or "owl:sameAs"',
                         "locator": {"file": JSP, "line": line_of(j, j.index("pfIdNum == 3"))}},
                        {"numeral": 23, "title": "Duplicating a datatype already provided by the implementation language",
                         "locator": {"file": JSP, "line": line_of(j, j.index("pfIdNum == 23"))}}],
    "importance_labels": dict(re.findall(r'case (\w+):\s*%><span[^>]*>(\w+)</span>', j)),
    "importance_label_locator": {"file": JSP, "line": line_of(j, j.index("switch (importanceLevel)"))},
    "note": "JSP renders CheckersCatalogue.getPitfallInfosAll(); implemented checkers come from ServiceLoader<Checker> and are absent from the 5 files.",
}
json.dump({"pitfalls": items, "categories": cats, "jsp": jsp}, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
print(len(items), "pitfalls", len(cats), "categories")
