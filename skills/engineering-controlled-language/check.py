"""Read-only English draft review. Accept one JSON request on stdin."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import json
from copy import deepcopy
import re
import sys


def digest(value):
    data = (
        value
        if isinstance(value, bytes)
        else json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    )
    return hashlib.sha256(data).hexdigest()


def needed(condition, diagnostic):
    if not condition:
        raise ValueError(diagnostic)


WORD = re.compile(r"[^\W_]+(?:[-’'][^\W_]+)*", re.UNICODE)
NUMBER = re.compile(
    r"(?<!\w)[+−-]?\d+(?:[.,]\d+)?(?:\s*(?:°[CF]|%|[A-Za-zµμ]+(?:/[A-Za-z]+)?))?"
)
NEGATIONS = (
    "not never unless without no none neither nor nobody nothing nowhere cannot "
    "non ne pas jamais aucun aucune sans ni personne rien nul nulle"
).split()
NEGATION = re.compile(
    r"\b(?:" + "|".join(NEGATIONS) + r"|\w+n['’]t|n(?=['’]\w))\b", re.I
)
# The French "un" and "une" are also articles, so they are no number words here.
NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million "
    "billion dozen half twice double triple "
    "zéro deux trois quatre cinq sept huit neuf dix onze douze treize quatorze quinze seize vingt vingts trente "
    "quarante cinquante soixante cent cents mille milliard demi"
).split()
NUMBER_WORD = re.compile(r"\b(?:" + "|".join(NUMBER_WORDS) + r")\b", re.I)
GUARDS = {
    "negation": [*NEGATIONS, "n't", "n'"],
    "quantity": ["digits with the word or the unit after them", "each word that holds a digit, for example M8",
                 *NUMBER_WORDS],
    "limit": "meaning beyond these forms: not checked",
}
DIGIT_WORD = re.compile(r"\w*\d\w*")
OPEN = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
PREFIX = re.compile(r"^(\s*)(#{1,6}\s+|[-+*]\s+|\d+[.)]\s+|>\s+)")
# Match a dollar pair only when it encloses non-space content. A closing
# dollar before a digit would capture the prose between two prices.
MATH = re.compile(
    r"\$\$(?:\\.|[^\\$\n])+\$\$|\\\[(?:\\(?!\])|[^\\\n])+\\\]|"
    r"\\\((?:\\(?!\))|[^\\\n])+\\\)|"
    r"\$(?![\s$])(?:\\.|[^\\$\n])+(?<!\s)\$(?![\d$])"
)
TOKEN = re.compile(
    MATH.pattern + r"|\\\$|\$\$|\\[()]|\$(?=[^\s\d$])|"
    r"\\[\\`*{}\[\]()#+.!_|>~-]|`+|\[[^\]\n]+\]\([^()\n]+\)|“[^”\n]*”|\"[^\"\n]*\""
)
HEADER = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")


def negations(text):
    """The negation words in order. A short form with n't and "cannot" count as "not"."""
    words = [m.group().lower().replace("’", "'") for m in NEGATION.finditer(text)]
    return ["not" if w == "cannot" or w.endswith("n't") else "ne" if w == "n" else w for w in words]


def quantities(text):
    """The digits with their unit, each other word with a digit and the number words, in the order of the text."""
    found = list(NUMBER.finditer(text))
    covered = {i for m in found for i in range(*m.span())}
    found += [m for m in DIGIT_WORD.finditer(text) if not covered.issuperset(range(*m.span()))]
    found += NUMBER_WORD.finditer(text)
    return [m.group().lower() if m.re is NUMBER_WORD else m.group()
            for m in sorted(found, key=lambda m: m.start())]


def strings(value):
    """Each text and each number of a JSON value, as text."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from strings(item)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def plain_quantity(text):
    return re.sub(r"\s+", "", text).replace(",", ".").replace("−", "-").lstrip("+")


def quantity_anchors(request, regions):
    """List each quantity of the draft that no evidence text and no request text holds."""
    drafts = []
    for region, text in regions:
        drafts += [(region, m) for m in NUMBER.finditer(text)]

    def result(execution, finding, applicability, reason, region="document", *span):
        return verdict("project.quantity_anchor", region, execution, finding, applicability, reason, *span)

    left_out = "; no comparison of digits in code, in a quotation, in protected text or in a word such as M8"
    if not drafts:
        return [result("ran", "none_within_checked_scope", "inapplicable",
                       "the compared text holds no quantity in digits" + left_out)]
    if not request.get("evidence"):
        return [result("did_not_run", "review_required", "undetermined",
                       "the request holds no evidence, so no comparison ran for these quantities of the draft: "
                       + ", ".join(dict.fromkeys(m.group() for _, m in drafts)) + left_out)]
    known = {
        plain_quantity(m.group())
        for text in strings([request[k] for k in ("evidence", "original_request", "amendments") if k in request])
        for m in NUMBER.finditer(text)
    }
    missing = []
    for region, m in drafts:
        quantity = plain_quantity(m.group())
        # A source can hold the number and its unit in separate fields.
        if quantity not in known and re.match(r"[+-]?\d+(?:\.\d+)?", quantity)[0] not in known:
            missing.append(result(
                "ran", "review_required", "applicable",
                f"the draft states {m.group()}, and no evidence text and no request text holds it; "
                "text comparison, a match proves no meaning" + left_out, region["id"],
                region["mapping"][m.start()][0], region["mapping"][m.end() - 1][1]))
    return missing or [result("ran", "none_within_checked_scope", "applicable",
                              "an evidence text or a request text holds each compared quantity; "
                              "text comparison, a match proves no meaning" + left_out)]


def inventory(request):
    """Map the supported Markdown subset to rendered characters and original UTF-8 bytes."""
    source = request["text"]
    artifact = digest(source.encode())
    regions, gaps, boundaries = [], [], [0]
    literal_spans = []
    for ch in source:
        boundaries.append(boundaries[-1] + len(ch.encode()))
    protects = request.get("protected", [])
    byte_offsets = set(boundaries)
    for span in protects:
        lo, hi = span["start"], span["end"]
        needed(
            lo in byte_offsets
            and hi in byte_offsets
            and lo < hi
            and span["reason"]
            and digest(source.encode()[lo:hi]) == span["digest"],
            "invalid_protected_range",
        )

    def region(start, end, path, kind, literal=False):
        if end < start or (end == start and kind != "cell"):
            return
        chars = []
        mapping = []
        immutable = []

        def add(lo, hi, locked=False):
            for i in range(lo, hi):
                chars.append(source[i])
                mapping.append([boundaries[i], boundaries[i + 1]])
                immutable.append(
                    locked
                    or any(
                        p["start"] <= boundaries[i] and boundaries[i + 1] <= p["end"]
                        for p in protects
                    )
                )

        def inline(cursor, end):
            while match := TOKEN.search(source, cursor, end):
                add(cursor, match.start())
                token = match.group()
                a, b = match.span()
                if token.startswith(("$", "\\(", "\\[")) and len(token) > 2:
                    literal_spans.append(("math", token))
                    add(a, b, True)
                elif token in ("$", "$$", "\\(", "\\)", "\\[", "\\]"):
                    gaps.append({"path": path, "reason": "unmatched_math_delimiter"})
                    add(a, b, True)
                elif token.startswith("\\"):
                    add(a + 1, b)
                    mapping[-1][0] = boundaries[a]
                elif token.startswith("`"):
                    close = re.compile(r"(?<!`)" + token + r"(?!`)").search(
                        source, b, end
                    )
                    if close:
                        literal_spans.append(("code_span", source[a : close.end()]))
                        add(b, close.start(), True)
                        b = close.end()
                    else:
                        gaps.append(
                            {"path": path, "reason": "unmatched_code_delimiter"}
                        )
                        add(a, b)
                elif token.startswith("["):
                    inline(a + 1, a + token.index("]"))
                else:
                    literal_spans.append(("quotation", source[a:b]))
                    add(a, b, True)
                cursor = b
            add(cursor, end)

        if literal:
            literal_spans.append((kind, source[start:end]))
            add(start, end, True)
        else:
            inline(start, end)
        rendered = "".join(chars)
        if not rendered.strip() and kind != "cell":
            return
        rid = f"region-{len(regions) + 1}"
        reg = dict(
            id=rid,
            path=path,
            kind=kind,
            start=boundaries[start],
            end=boundaries[end],
            rendered=rendered,
            mapping=mapping,
            immutable=immutable,
            words=[],
        )
        for m in WORD.finditer(rendered):
            reg["words"].append(
                dict(
                    id=f"{rid}/word-{len(reg['words']) + 1}",
                    text=m.group(),
                    start=mapping[m.start()][0],
                    end=mapping[m.end() - 1][1],
                    protected=all(immutable[m.start() : m.end()]),
                )
            )
        regions.append(reg)

    if request.get("format", "markdown") != "markdown":
        return dict(
            version=1,
            artifact=artifact,
            format=request["format"],
            regions=[],
            gaps=[{"path": "document", "reason": "unsupported_format"}],
        )
    section = "document"
    fence = None
    offset = 0
    lines = source.splitlines(keepends=True)
    table_end = 0
    table_header = None

    def cell_ranges(line):
        separators = []
        ticks = 0
        for match in re.finditer(r"\\.|`+|\|", line):
            token = match.group()
            if token.startswith("`"):
                if not ticks:
                    ticks = len(token)
                elif ticks == len(token):
                    ticks = 0
            elif token == "|" and not ticks:
                separators.append(match.start())
        if not separators or line[: separators[0]].strip():
            return []
        ends = separators[1:]
        if line[separators[-1] + 1 :].strip():
            ends = ends + [len(line)]
        return [(start + 1, end) for start, end in zip(separators, ends)]

    # Resume independent paragraphs after a broken display block.
    last_close = {raw.strip(): i for i, raw in enumerate(lines, 1)
                  if raw.strip() in ("$$", r"\]")}
    display = None
    for line_no, raw in enumerate(lines, 1):
        line = raw.rstrip("\r\n")
        start = offset
        offset += len(raw)
        path = f"{section}/line-{line_no}"
        if display:
            delimiter, first, first_path = display
            if line.strip() == delimiter:
                region(first, start + len(line), first_path, "math", True)
                display = None
                continue
            if not OPEN.match(line) and (line.strip() or line_no < last_close.get(delimiter, 0)):
                continue
            gaps.append({"path": first_path, "reason": "unmatched_math_delimiter"})
            region(first, start, first_path, "math", True)
            display = None
        if fence:
            if re.fullmatch(
                r"\s*" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line
            ):
                literal_spans.append(("fence_end", line))
                fence = None
                continue
            region(start, start + len(line), path, "code", True)
            if line.strip() and request.get("review_code_comments", True):
                comment = re.match(r"^\s*(?:#|//)\s*(.+)", line)
                if comment:
                    region(
                        start + comment.start(1),
                        start + len(line),
                        path + "/comment",
                        "comment",
                    )
                elif any(sym in line for sym in ("#", "//", "/*", "<!--")):
                    gaps.append({"path": path, "reason": "unparsed_code_comment"})
            continue
        opening = OPEN.match(line)
        if opening:
            literal_spans.append(("fence_start", line))
            fence = opening[1]
            continue
        if line.strip() in ("$$", r"\[", r"\]"):
            table_header = None
            if line.strip() == r"\]":
                gaps.append({"path": path, "reason": "unmatched_math_delimiter"})
                region(start, start + len(line), path, "math", True)
            else:
                display = ("$$" if line.strip() == "$$" else r"\]", start, path)
            continue
        if not line.strip():
            table_header = None
            continue
        if table_header and line_no == table_header + 1:
            table_end = line_no
            continue
        if re.search(
            r"^ {4}[^ ]|^ {0,3}(?:-{3,}|={3,}|[*_]{3,})\s*$|~~|&(?:#\d+|[A-Za-z]+);|^\s*[-*] \[[ xX]\]|^\s*\d+[.)]\S",
            line,
        ):
            gaps.append({"path": path, "reason": "unsupported_markdown_construct"})
        pref = PREFIX.match(line)
        if pref and pref[2].startswith("#"):
            section = f"heading-{line_no}"
            path = f"{section}/line-{line_no}"
        # Keep offsets intact and exclude mathematical subscripts, bars and
        # comparison operators from Markdown emphasis, table and HTML checks.
        markup = MATH.sub(lambda m: "x" * len(m.group()), line)
        if ("|" in markup and not markup.strip().startswith("|")) or re.search(
            r"!\[|<[/!A-Za-z]|(?<!\\)[*_]{1,3}\S|^\s*\[.+?\]:", markup
        ):
            gaps.append({"path": path, "reason": "unverified_rendering_or_figure"})
        cells = cell_ranges(markup)
        if cells and line_no < len(lines):
            delimiter = lines[line_no].rstrip("\r\n")
            separators = cell_ranges(delimiter)
            if len(cells) == len(separators) and all(
                re.fullmatch(r":?-{3,}:?", delimiter[a:b].strip())
                for a, b in separators
            ):
                table_header = line_no
                table_end = line_no
        if (
            cells
            and table_header is not None
            and (line_no == table_header or line_no == table_end + 1)
        ):
            table_end = line_no
            for index, (a, b) in enumerate(cells, 1):
                region(start + a, start + b, path + f"/cell-{index}", "cell")
            if line_no == table_header:
                for r in regions[-len(cells) :]:
                    r["header"] = True
        else:
            table_header = None
            kind = "paragraph"
            n = 0
            if pref:
                n = pref.end()
                kind = (
                    "heading"
                    if pref[2].startswith("#")
                    else "quote"
                    if pref[2].startswith(">")
                    else "list"
                )
            region(start + n, start + len(line), path, kind, kind == "quote")
    if display:
        _, first, first_path = display
        gaps.append({"path": first_path, "reason": "unmatched_math_delimiter"})
        region(first, len(source), first_path, "math", True)
    if fence:
        gaps.append({"path": "document", "reason": "unclosed_code_fence"})
    if not regions:
        gaps.append({"path": "document", "reason": "no_reviewable_content"})
    return dict(
        version=1,
        format="markdown",
        artifact=artifact,
        regions=regions,
        gaps=gaps,
        literal_spans=literal_spans,
    )


def verdict(
    rule, region, execution, finding, applicability, reason, start=None, end=None
):
    return dict(
        rule=rule,
        region=region,
        execution=execution,
        finding=finding,
        applicability=applicability,
        reason=reason,
        start=start,
        end=end,
    )


def edition_records(request, units):
    """Retrieve cited records through the installed, rights-checked source reader."""
    try:
        binding = Path(os.environ["ENGINEERING_SKILLS_BINDING"]).resolve(strict=True)
        if (
            binding.name != "binding.json"
            or binding.parent.name != ".engineering-skills"
        ):
            return None
        pins = request["pins"]
        scope = request["source_scope"]
        selector = binding.parent / "private" / "issue9-selection.json"
        selected = json.loads(selector.read_bytes())
        if (
            selected["qualification"] != "source_reconciled"
            or selected["track"] != "issue9"
            or selected["snapshot"] != pins["snapshot"]
            or selected["inventory_digest"] != pins["edition_inventory"]
        ):
            return None
        items = [
            dict(
                id=unit,
                unit=unit,
                context="source verification",
                role="review",
                domain=request.get("domain", ""),
            )
            for unit in sorted(units)
        ]
        records = {}
        for start in range(0, max(1, len(items)), 256):
            query = dict(
                project=scope["project"],
                edition=scope["edition"],
                purpose=scope["purpose"],
                recipient=pins["recipient"],
                snapshot=pins["snapshot"],
                locale="en",
                request_id=request["request_id"],
                items=items[start : start + 256],
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(binding.parent / "run.py"),
                    "kb/controlled_language.py",
                    "lookup",
                ],
                input=json.dumps(query),
                text=True,
                capture_output=True,
                timeout=60,
                check=False,
            )
            if proc.returncode:
                return None
            answer = json.loads(proc.stdout)
            if answer["track"] != "issue9" or any(
                answer[k] != pins[k] for k in ("snapshot", "policy", "glossary")
            ):
                return None
            for item in answer["items"]:
                for record in item["records"]:
                    records[record["id"]] = record
        return records
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None


def numbered_title_spacing(text):
    """Check raw Markdown blank lines around numbered bold-title items."""
    lines = text.splitlines()
    findings = []
    fence = None
    title_pattern = re.compile(r"^ {0,3}\d+[.)]\s+\*\*.+\*\*\s*$")
    fence_pattern = re.compile(r"^ {0,3}(`{3,}|~{3,})")

    for index, line in enumerate(lines):
        fence_match = fence_pattern.match(line)
        if fence is not None:
            if (
                fence_match
                and fence_match[1][0] == fence[0]
                and len(fence_match[1]) >= len(fence)
            ):
                fence = None
            continue
        if fence_match:
            fence = fence_match[1]
            continue
        if not title_pattern.match(line):
            continue

        line_number = index + 1
        blank_before = 0
        cursor = index - 1
        while cursor >= 0 and not lines[cursor].strip():
            blank_before += 1
            cursor -= 1
        if cursor >= 0 and blank_before != 2:
            findings.append(
                {
                    "line": line_number,
                    "issue": "before_title",
                    "expected": 2,
                    "actual": blank_before,
                }
            )

        blank_after = 0
        cursor = index + 1
        while cursor < len(lines) and not lines[cursor].strip():
            blank_after += 1
            cursor += 1
        if blank_after != 1 or cursor >= len(lines):
            findings.append(
                {
                    "line": line_number,
                    "issue": "after_title",
                    "expected": 1,
                    "actual": blank_after,
                }
            )

    return findings


def assess(request, inv):
    checks = []
    if request.get("format", "markdown") == "markdown":
        spacing = numbered_title_spacing(request["text"])
        if spacing:
            for item in spacing:
                checks.append(
                    verdict(
                        "format.numbered_title_spacing",
                        f"line-{item['line']}",
                        "ran",
                        "confirmed",
                        "applicable",
                        f"{item['issue']}: expected {item['expected']} empty lines; "
                        f"found {item['actual']}",
                    )
                )
        else:
            checks.append(
                verdict(
                    "format.numbered_title_spacing",
                    "document",
                    "ran",
                    "none_within_checked_scope",
                    "applicable",
                    "raw Markdown spacing around numbered bold-title items",
                )
            )
    unlocked = [
        (reg, "".join(" " if lock else ch for ch, lock in zip(reg["rendered"], reg["immutable"])))
        for reg in inv["regions"]
    ]
    for reg, text in unlocked:
        for rule, forms, pattern in (
            (
                "project.enumeration",
                "three single words in a list with a comma and with and/or",
                r"\b\w+\s*,\s*\w+\s*,?\s+(?:and|or)\s+\w+",
            ),
            (
                "project.wording",
                "handle(s), thing(s), stuff, better, superior, obviously, excellent, efficient, was <word>ed",
                r"\b(?:handles?|things?|stuff|better|superior|obviously|excellent|efficient|was\s+\w+ed)\b",
            ),
        ):
            searched = f"searched forms: {forms}; no other form is checked"
            matches = list(re.finditer(pattern, text, re.I))
            found = [
                verdict(
                    rule,
                    reg["id"],
                    "ran",
                    "review_required",
                    "applicable",
                    f"judge in sentence context; {searched}",
                    reg["mapping"][m.start()][0],
                    reg["mapping"][m.end() - 1][1],
                )
                for m in matches
            ] or [
                verdict(rule, reg["id"], "ran", "none_within_checked_scope", "applicable", searched)
            ]
            checks += [{**row, "pattern": pattern} for row in found]
    checks += quantity_anchors(request, unlocked)
    cols = request.get("columns")
    if cols is not None:
        heads = {}
        for r in inv["regions"]:
            if r.get("header"):
                heads.setdefault(r["path"].split("/cell")[0], []).append(
                    r["rendered"].strip()
                )
        actual = next(iter(heads.values()), [])
        checks.append(
            verdict(
                "request.columns",
                "document",
                "ran",
                "none_within_checked_scope" if actual == cols else "confirmed",
                "applicable",
                "exact first table header comparison",
            )
        )
    if request.get("required_lines"):
        for line in request["required_lines"]:
            matched = any(
                r["rendered"].strip() == line
                and r["kind"] not in ("code", "quote")
                and not all(r["immutable"])
                for r in inv["regions"]
            )
            checks.append(
                verdict(
                    "request.line",
                    "document",
                    "ran",
                    "none_within_checked_scope" if matched else "confirmed",
                    "applicable",
                    "required rendered instruction",
                )
            )
    checks.append(
        verdict(
            "project.task_fit",
            "document",
            "did_not_run",
            "review_required",
            "applicable",
            "compare original request, claim evidence, vocabulary and final answer",
        )
    )
    for line in request.get("required_source_lines", []):
        checks.append(
            verdict(
                "request.source_line",
                "document",
                "ran",
                "none_within_checked_scope"
                if line in request["text"].splitlines()
                else "confirmed",
                "applicable",
                "exact source line comparison",
            )
        )
    groups = request.get("count_reviews", [])
    if not groups:
        checks.append(
            verdict(
                "source.sentence_counts",
                "document",
                "did_not_run",
                "review_required",
                "undetermined",
                "requires source counting method, sentence boundaries and sentence function",
            )
        )
    real_counts = request.get("track") == "issue9" and groups
    source = (
        edition_records(request, {g["rule"] for g in groups}) if real_counts else {}
    )
    for g in groups:
        # Reviewer assigns the counting units using the cited edition's conventions.
        # The local check verifies the partition and compares its size with the cited limit.
        reg = next((r for r in inv["regions"] if r["id"] == g.get("region")), None)
        words = [
            w
            for w in (reg or {}).get("words", [])
            if g["start"] <= w["start"] and w["end"] <= g["end"]
        ]
        covered = [word for group in g["groups"] for word in group]
        rule = next(
            (
                rule
                for rule in request.get("rules", [])
                if rule.get("id") == g.get("rule")
            ),
            None,
        )
        valid = (
            rule
            and rule.get("locator")
            and rule.get("limit") == g.get("limit")
            and rule.get("role") == g.get("role")
            and g.get("basis") == inv["artifact"]
            and g.get("reviewer") == request["owner"]
            and g.get("reason")
            and words
            and words[0]["start"] == g["start"]
            and words[-1]["end"] == g["end"]
            and covered == [w["id"] for w in words]
            and all(g["groups"])
            and type(g["limit"]) is int
            and g["limit"] > 0
        )
        if real_counts and valid:
            row = (source or {}).get(g["rule"], {})
            expected = {"rule-5.1": ("procedure", 20), "rule-6.3": ("description", 25)}
            valid = (
                row.get("kind") == "rule"
                and row.get("locator") == rule["locator"]
                and expected.get(g["rule"]) == (g["role"], g["limit"])
            )
        if not valid:
            checks.append(
                verdict(
                    g.get("rule"),
                    g.get("region"),
                    "did_not_run",
                    "review_required",
                    "undetermined",
                    "count evidence incomplete",
                )
            )
        else:
            passed = len(g["groups"]) <= g["limit"]
            checks.append(
                verdict(
                    g["rule"],
                    g["region"],
                    "ran",
                    "none_within_checked_scope" if passed else "confirmed",
                    "applicable",
                    f"{len(g['groups'])} counting units; limit {g['limit']}",
                    g["start"],
                    g["end"],
                )
            )
    return checks


def quotation_spans(rendered, quotations):
    """Pin exact quotation bytes in the rendered artifact for local language review."""
    raw = rendered.encode("utf-8")
    spans = {}
    for quotation in quotations:
        excerpt = quotation.encode("utf-8")
        if not excerpt:
            continue
        for match in re.finditer(re.escape(excerpt), raw):
            start, end = match.span()
            spans[start, end] = dict(start=start, end=end, digest=digest(excerpt), reason="supplied quotation")
    return [spans[key] for key in sorted(spans)]


def review(request):
    needed(
        all(
            isinstance(request.get(k), str) and request[k]
            for k in ("request_id", "owner", "original_request", "text")
        ),
        "missing_request_context",
    )
    inv = inventory(request)
    checks = assess(request, inv)
    return dict(
        scope="local_draft_checks",
        inventory=inv,
        checks=checks,
        handoff={
            "request": request["original_request"],
            "amendments": request.get("amendments", []),
            "evidence": request.get("evidence", {}),
            "rules": request.get("rules", []),
            "pins": request.get("pins", {}),
            "request_id": request["request_id"],
            "owner": request["owner"],
            "revision": inv["artifact"],
            "questions": [
                "Does the result answer each requested part in scope?",
                "Which evidence supports each claim, quantity, condition and action order?",
                "Which sense, term and comparison is necessary in this sentence?",
                "Does an apparent enumeration require separate list lines?",
            ],
        },
    )


def revision_basis(request, candidate):
    """Pin all review inputs, including transaction owner, request and old/new revisions."""
    context = {k: v for k, v in request.items() if k not in ("proposal", "operation")}
    return digest(["revision-v2", context, digest(candidate.encode())])


def locked_spans(result, text):
    raw = text.encode()
    spans = []
    for reg in result["inventory"]["regions"]:
        start = None
        previous = None
        for (lo, hi), locked in zip(reg["mapping"], reg["immutable"]):
            if start is not None and (not locked or lo != previous):
                spans.append((reg["kind"], raw[start:previous]))
                start = None
            if locked and start is None:
                start = lo
            previous = hi
        if start is not None:
            spans.append((reg["kind"], raw[start:previous]))
    return spans


class Revision:
    """One outer, in-memory transaction. Nested skills receive its existing instance."""

    def __init__(self, request):
        self.request = deepcopy(request)
        self.key = (request["request_id"], request["owner"])
        self.budget = {"audit": 0, "answer": 1, "procedure": 1, "release_revision": 2}[
            request.get("mode", "answer")
        ]
        self.remaining = self.budget
        self.original = review(request)
        self.result = self.original
        self.seen = {self.original["inventory"]["artifact"]}
        self.closed = False

    def revise(self, request_id, owner, candidate, confirmation):
        answer = self._revise(request_id, owner, candidate, confirmation)
        if answer["status"] in ("verified_revision", "rejected", "unresolved"):
            answer["guards"] = GUARDS
        return answer

    def _revise(self, request_id, owner, candidate, confirmation):
        if (request_id, owner) != self.key:
            return {"status": "return_to_owner"}
        if self.closed or not self.remaining:
            return {"status": "stopped"}
        self.remaining -= 1
        old = self.request["text"]
        new_digest = digest(candidate.encode())
        self.closed = True
        if new_digest in self.seen:
            return {"status": "stopped", "reason": "repeated_revision"}
        self.seen.add(new_digest)
        if self.request.get("mode", "answer") in (
            "procedure",
            "release_revision",
        ) and not self.request.get("revision_authorized"):
            return {"status": "rejected", "reason": "read_only_scope"}
        # Reject changes to measured literals and declared invariants independently of reviewer votes.
        invariant = self.request.get("invariants", [])
        if quantities(old) != quantities(candidate) or any(
            not v or not old.count(v) or candidate.count(v) != old.count(v)
            for v in invariant
        ):
            return {"status": "rejected", "reason": "fact_or_quantity_changed"}
        if negations(old) != negations(candidate):
            return {"status": "rejected", "reason": "negation_changed"}
        markers = self.request.get("ordered_actions", [])
        if any(old.count(v) != 1 or candidate.count(v) != 1 for v in markers) or sorted(
            markers, key=old.index
        ) != sorted(markers, key=candidate.index):
            return {"status": "rejected", "reason": "action_order_changed"}
        for r in self.result["inventory"]["regions"]:
            locked = "".join(
                c if k else "\0" for c, k in zip(r["rendered"], r["immutable"])
            )
            if any(
                candidate.count(v) != old.count(v)
                for v in filter(None, locked.split("\0"))
            ):
                return {"status": "rejected", "reason": "protected_content_changed"}
        if not (
            confirmation
            and confirmation.get("basis") == revision_basis(self.request, candidate)
            and confirmation.get("reviewer") == owner
            and confirmation.get("reason")
            and confirmation.get("facts_scope_order_conditions_preserved") is True
            and confirmation.get("request_answered") is True
        ):
            return {"status": "unresolved", "reason": "revision_receipt_required"}
        updated = {**self.request, "text": candidate}
        # Explicit byte coordinates from the old artifact cannot be silently reused.
        if self.request.get("protected") and candidate != old:
            updated["protected"] = confirmation.get("protected", [])
            original = [(p["digest"], p["reason"]) for p in self.request["protected"]]
            if original != [(p["digest"], p["reason"]) for p in updated["protected"]]:
                return {"status": "rejected", "reason": "protected_mapping_required"}
        result = review(updated)

        if locked_spans(result, candidate) != locked_spans(self.result, old) or result[
            "inventory"
        ].get("literal_spans") != self.result["inventory"].get("literal_spans"):
            return {"status": "rejected", "reason": "protected_rendering_changed"}
        if any(c["finding"] == "confirmed" for c in result["checks"]):
            return {
                "status": "rejected",
                "reason": "failed_recheck",
                "checks": result["checks"],
            }
        self.request = updated
        self.result = result
        return {
            "status": "verified_revision",
            "revision": new_digest,
            "remaining": self.remaining,
            "checks": result["checks"],
            "recheck_can_correct": False,
        }


def entry(request):
    if request.get("operation", "review") == "review":
        return review(request)
    needed(request.get("operation") == "verify_revision", "unknown_operation")
    transaction = Revision(request)
    proposal = request["proposal"]
    return transaction.revise(
        proposal["request_id"],
        proposal["owner"],
        proposal["text"],
        proposal.get("confirmation"),
    )


def cli(handler):
    try:
        answer = handler(json.load(sys.stdin))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "execution": "error",
                    "finding": "review_required",
                    "diagnostic": str(exc),
                }
            )
        )
        return 2
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(cli(entry))
