"""Read-only English draft review. Accept one JSON request on stdin."""

from __future__ import annotations

import hashlib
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
OPEN = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
PREFIX = re.compile(r"^(\s*)(#{1,6}\s+|[-+*]\s+|\d+[.)]\s+|>\s+)")
TOKEN = re.compile(
    r"\\[\\`*{}\[\]()#+.!_|>~-]|`+|\[[^\]\n]+\]\([^()\n]+\)|“[^”\n]*”|\"[^\"\n]*\""
)
HEADER = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")


def inventory(request):
    """Map the supported Markdown subset to rendered characters and original UTF-8 bytes."""
    source = request["text"]
    artifact = digest(source.encode())
    regions, gaps, boundaries = [], [], [0]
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
        if end <= start:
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

        cursor = start
        if not literal:
            while match := TOKEN.search(source, cursor, end):
                add(cursor, match.start())
                token = match.group()
                a, b = match.span()
                if token.startswith("\\"):
                    add(a + 1, b)
                    mapping[-1][0] = boundaries[a]
                elif token.startswith("`"):
                    close = re.compile(r"(?<!`)" + token + r"(?!`)").search(
                        source, b, end
                    )
                    if close:
                        add(b, close.start(), True)
                        b = close.end()
                    else:
                        gaps.append(
                            {"path": path, "reason": "unmatched_code_delimiter"}
                        )
                        add(a, b)
                elif token.startswith("["):
                    add(a + 1, a + token.index("]"))
                else:
                    add(a, b, True)
                cursor = b
        add(cursor, end, literal)
        rendered = "".join(chars)
        if not rendered.strip():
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
    for line_no, raw in enumerate(source.splitlines(keepends=True), 1):
        line = raw.rstrip("\r\n")
        start = offset
        offset += len(raw)
        path = f"{section}/line-{line_no}"
        if fence:
            if re.fullmatch(
                r"\s*" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line
            ):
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
            fence = opening[1]
            continue
        if not line.strip() or HEADER.match(line):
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
        if ("|" in line and not line.strip().startswith("|")) or re.search(
            r"!\[|<[/!A-Za-z]|(?<!\\)[*_]{1,3}\S|^\s*\[.+?\]:", line
        ):
            gaps.append({"path": path, "reason": "unverified_rendering_or_figure"})
        if "|" in line and line.strip().startswith("|"):
            # Locate separators outside inline literals and escaped pipe characters.
            fences = 0
            begin = None
            cell = 0
            for tok in re.finditer(r"\\.|`+|\|", line):
                if tok.group().startswith("`"):
                    n = len(tok.group())
                    if not fences:
                        fences = n
                    elif fences == n:
                        fences = 0
                elif tok.group() == "|" and not fences:
                    if begin is not None:
                        cell += 1
                        region(
                            start + begin,
                            start + tok.start(),
                            path + f"/cell-{cell}",
                            "cell",
                        )
                    begin = tok.end()
            if begin is not None and line[begin:].strip():
                region(
                    start + begin, start + len(line), path + f"/cell-{cell + 1}", "cell"
                )
        else:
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
    if fence:
        gaps.append({"path": "document", "reason": "unclosed_code_fence"})
    if not regions:
        gaps.append({"path": "document", "reason": "no_reviewable_content"})
    return dict(
        version=1, format="markdown", artifact=artifact, regions=regions, gaps=gaps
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


def assess(request, inv):
    checks = []
    for reg in inv["regions"]:
        text = "".join(
            " " if lock else ch for ch, lock in zip(reg["rendered"], reg["immutable"])
        )
        for rule, pattern in (
            ("project.enumeration", r"\b\w+\s*,\s*\w+\s*,?\s+(?:and|or)\s+\w+"),
            (
                "project.wording",
                r"\b(?:handles?|things?|stuff|better|superior|obviously|excellent|efficient|was\s+\w+ed)\b",
            ),
        ):
            matches = list(re.finditer(pattern, text, re.I))
            if not matches:
                checks.append(
                    verdict(
                        rule,
                        reg["id"],
                        "ran",
                        "none_within_checked_scope",
                        "applicable",
                        "pattern scan",
                    )
                )
            for m in matches:
                checks.append(
                    verdict(
                        rule,
                        reg["id"],
                        "ran",
                        "review_required",
                        "applicable",
                        "judge in sentence context",
                        reg["mapping"][m.start()][0],
                        reg["mapping"][m.end() - 1][1],
                    )
                )
    cols = request.get("columns")
    if cols is not None:
        heads = {}
        for r in inv["regions"]:
            if r["kind"] == "cell":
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
            matched = line in request["text"].splitlines()
            checks.append(
                verdict(
                    "request.line",
                    "document",
                    "ran",
                    "none_within_checked_scope" if matched else "confirmed",
                    "applicable",
                    "required literal line",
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
        if (request_id, owner) != self.key:
            return {"status": "return_to_owner"}
        if self.closed or not self.remaining:
            return {"status": "stopped"}
        self.remaining -= 1
        old = self.request["text"]
        old_digest = digest(old.encode())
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
        if NUMBER.findall(old) != NUMBER.findall(candidate) or any(
            not v or not old.count(v) or candidate.count(v) != old.count(v)
            for v in invariant
        ):
            return {"status": "rejected", "reason": "fact_or_quantity_changed"}
        if [
            m.group().lower()
            for m in re.finditer(r"\b(?:not|never|unless|without)\b", old, re.I)
        ] != [
            m.group().lower()
            for m in re.finditer(r"\b(?:not|never|unless|without)\b", candidate, re.I)
        ]:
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
        evidence = self.request.get("evidence", {})
        if not (
            confirmation
            and confirmation.get("basis")
            == digest(
                [self.request["original_request"], evidence, old_digest, new_digest]
            )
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

        def protected_words(view):
            return [
                (w["text"], r["kind"])
                for r in view["inventory"]["regions"]
                for w in r["words"]
                if w["protected"]
            ]

        if protected_words(result) != protected_words(self.result):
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
