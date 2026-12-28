"""Read-only coherence findings over scoped, pinned inventory and evidence records."""

from datetime import date
from itertools import combinations
import json

from kb.units import UNITS, base

HOOK_STAGES = ("declared", "packaged", "installed", "active", "registered", "invoked", "host_acknowledged")
IDENTITY = ("project", "owner", "kind", "id", "revision", "digest")


def pin(row):
    """Retain the full revision reference. The owning reader still checks access on expansion."""
    return tuple(row[key] for key in IDENTITY) if isinstance(row, dict) and all(row.get(key) for key in IDENTITY) else None


def finding(code, result, *, evidence=(), missing=(), **details):
    return dict(code=code, result=result, information="INCOMPLETE" if missing else "COMPLETE",
                evidence=list(evidence), missing=list(missing), **details)


def proof_status(supports, current):
    """Keep distinct support origins, and distinguish surviving proof from an invalidated premise."""
    live, stale, missing = {}, [], []
    for support in supports:
        reference, origin = support.get("reference"), support.get("origin")
        key = pin(reference)
        if key is None or not isinstance(origin, str) or not origin:
            missing.append("support origin or revision")
        elif key in current:
            live.setdefault(origin, reference)
        else:
            stale.append(reference)
    if live:
        return finding("claim-support", "PASS", evidence=live.values(), missing=missing, needs_review=stale)
    return finding("claim-support", "UNKNOWN", evidence=stale,
                   missing=[*missing, "current independent support"], needs_review=stale)


def absent(observations, coverage, scope, kind, window):
    """Report a known negative only for the exact exhaustive observation window."""
    if not scope or not kind or not window:
        return finding("observed-presence", "UNKNOWN", missing=["explicit scope, observation kind and time window"])
    eligible = [row for row in observations if row.get("scope") == scope and row.get("kind") == kind
                and row.get("window") == window and pin(row.get("reference"))]
    if eligible:
        return finding("observed-presence", "PASS", evidence=[row["reference"] for row in eligible])
    receipt = next((row for row in coverage if row.get("scope") == scope and row.get("kind") == kind
                    and row.get("window") == window and row.get("coverage") == "complete"
                    and row.get("detects") is True and row.get("capture") is True
                    and pin(row.get("reference"))), None)
    if receipt is None:
        return finding("observed-presence", "UNKNOWN", missing=["complete eligible coverage for this window"])
    return finding("observed-presence", "FAIL", evidence=[receipt["reference"]])


def hook_stage(stage_receipts, host_scope):
    """Name the earliest missing stage using exact receipts for the requested host scope."""
    evidence = []
    for stage in HOOK_STAGES:
        receipt = next((row["reference"] for row in stage_receipts if row.get("stage") == stage
                        and row.get("scope") == host_scope and row.get("observed") is True
                        and pin(row.get("reference"))), None)
        if receipt is None:
            return finding("hook-delivery", "UNKNOWN", evidence=evidence, missing=[stage], next_stage=stage)
        evidence.append(receipt)
    return finding("hook-delivery", "PASS", evidence=evidence)


def feature_status(record, observations, coverage, scope, window):
    """Report implementation, observed use and rationale as separate checks."""
    implementation = absent(observations, coverage, scope, "implementation", window)
    use = absent(observations, coverage, scope, "runtime_use", window)
    rationale = record.get("decision_reference")
    return dict(feature=record.get("reference"), implementation=implementation, observed_use=use,
                rationale=finding("decision-rationale", "PASS", evidence=[rationale]) if pin(rationale)
                else finding("decision-rationale", "UNKNOWN", missing=["owner decision reference"]))


def claim_interval(claim):
    start, stop = claim.get("valid_from"), claim.get("valid_until")
    if type(start) is not str or type(stop) is not str:
        return None
    try:
        first, end = date.fromisoformat(start), date.fromisoformat(stop)
    except ValueError:
        return None
    return (first, end) if first < end else None


def compare_claims(left, right):
    """Compare only co-valid single-valued claims about one resolved subject and scope."""
    refs = [row["reference"] for row in (left, right) if pin(row.get("reference"))]
    fields = ("subject", "predicate", "scope", "version", "conditions")
    if len(refs) != 2 or any(key not in row or row[key] is None for key in fields for row in (left, right)):
        return finding("claim-comparison", "UNKNOWN", evidence=refs, missing=["resolved scope, conditions or source revisions"])
    if any(left[key] != right[key] for key in fields):
        return finding("claim-comparison", "NOT_APPLICABLE", evidence=refs, reason="different subject, predicate, scope, conditions or version")
    if left.get("cardinality") != "single" or right.get("cardinality") != "single":
        return finding("claim-comparison", "UNKNOWN", evidence=refs, missing=["single-valued predicate"])
    dates = claim_interval(left), claim_interval(right)
    if None in dates:
        return finding("claim-comparison", "UNKNOWN", evidence=refs, missing=["validity interval"])
    if max(dates[0][0], dates[1][0]) >= min(dates[0][1], dates[1][1]):
        return finding("claim-comparison", "NOT_APPLICABLE", evidence=refs, reason="disjoint validity intervals")
    units = [row.get("unit") for row in (left, right)]
    if not all(isinstance(unit, str) and unit in UNITS for unit in units):
        return finding("claim-comparison", "UNKNOWN", evidence=refs, missing=["known quantity units"])
    a, b = [base(row.get("value"), unit) for row, unit in zip((left, right), units, strict=True)]
    if a is None or b is None or a[0] != b[0]:
        return finding("claim-comparison", "UNKNOWN", evidence=refs, missing=["comparable quantities"])
    return finding("claim-comparison", "PASS" if a == b else "CONFLICT", evidence=refs)


def navigation(files, coverage, *, expected=(), claims=()):
    """Project navigation and coherence findings from already-authorized rows. Excluded files cannot appear."""
    visible = {path: row for path, row in files.items() if pin(row.get("reference"))}
    links, findings = [], []
    for path, row in sorted(visible.items()):
        extraction = row.get("extraction", {})
        for edge in extraction.get("links", ()):
            target = visible.get(edge["target"])
            evidence = [row["reference"]]
            if target:
                evidence.append(target["reference"])
                target_records = target.get("extraction", {}).get("records", ())
                fragment = edge.get("fragment")
                anchors = [record for record in target_records if record.get("anchor") == fragment]
                anchor_known = not fragment or len(anchors) == 1
                status = "PASS" if anchor_known else "UNKNOWN"
                missing = [] if anchor_known else ["exact target section"]
                links.append(dict(source=row["reference"], target=target["reference"], relation=edge["relation"],
                                  location=edge["location"], role=edge["role"], link_result=status,
                                  expansion=dict(reference=target["reference"],
                                                 location=anchors[0]["location"] if len(anchors) == 1 else None)))
            else:
                status, missing = "UNKNOWN", ["visible target"]
            if status != "PASS":
                findings.append(finding("document-link", status, evidence=evidence, missing=missing,
                                        location=edge["location"]))
    for binding in expected:
        reference = binding.get("reference")
        current = visible.get(binding.get("path"))
        if current and pin(reference) and pin(reference) != pin(current["reference"]):
            findings.append(finding("stale-reference", "FAIL", evidence=[reference, current["reference"]]))
        elif not current:
            findings.append(finding("reference-current", "UNKNOWN", missing=["current authorized source"]))
    findings.extend(compare_claims(left, right) for left, right in combinations(claims, 2)
                    if left.get("subject") == right.get("subject") and left.get("predicate") == right.get("predicate"))
    return dict(coverage=coverage, links=links, findings=findings)



DOCUMENT_RELATIONS = frozenset({"documents", "documents-script", "declares-file", "describes-skill",
                                "command-skill", "command-code", "command-test", "command-instruction"})


def source_arguments(reference, path):
    return dict(mode="source", id=reference["id"], path=path,
                expected_revision=reference["revision"], expected_digest=reference["digest"])


class ReferenceReader:
    """Qualify exact inventory records against their current, independently admitted source bytes."""

    def __init__(self, db, source_digest, visible):
        self.db = db
        self.source_digest = source_digest
        self.visible = visible
        self.records, self.sources, self.current = {}, {}, {}

    def source(self, path):
        if path not in self.sources:
            row = self.db.execute("SELECT body FROM graph_records WHERE path=? AND kind='source_file' LIMIT 1",
                                  (path,)).fetchone() if self.visible(path) else None
            self.sources[path] = json.loads(row[0]) if row else None
        return self.sources[path]

    def _record(self, ident):
        if ident not in self.records:
            identity = self.db.execute("SELECT path FROM graph_records WHERE id=?", (ident,)).fetchone()
            if identity and not self.visible(identity[0]):
                return identity[0], None
            row = self.db.execute("SELECT body FROM graph_records WHERE id=?", (ident,)).fetchone() if identity else None
            self.records[ident] = (identity[0], json.loads(row[0])) if row else None
        return self.records[ident]

    def reference(self, reference):
        expected = pin(reference)
        if not expected or not isinstance(reference.get("id"), str):
            return "UNKNOWN"
        stored = self._record(reference["id"])
        if stored is None:
            return "UNKNOWN"
        path, record = stored
        if not self.visible(path):
            return "HIDDEN"
        if expected != pin(record["reference"]):
            return "FAIL"
        source = self.source(path)
        if source is None or not source.get("source_sha256"):
            return "UNKNOWN"
        if path not in self.current:
            try:
                self.current[path] = self.source_digest(path)
            except (OSError, ValueError):
                self.current[path] = None
        if self.current[path] is None:
            return "UNKNOWN"
        return "PASS" if self.current[path] == source["source_sha256"] == record.get("source_sha256") else "FAIL"

    def fragment(self, path, anchor, named=None):
        if not path or not self.visible(path):
            return None
        rows = self.db.execute("""SELECT body FROM graph_records WHERE path=? AND kind='parsed_declaration'
                                  AND json_extract(body, '$.declaration.kind')='document-section'
                                  AND json_extract(body, '$.declaration.anchor')=? LIMIT 2""", (path, anchor)).fetchall()
        if len(rows) != 1:
            return None
        section = json.loads(rows[0][0])
        if named is not None and pin(named) != pin(section["reference"]):
            return None
        if self.reference(section["reference"]) != "PASS":
            return None
        return section

    def edge(self, edge):
        checks = [self.reference(edge.get(key)) for key in ("source", "target")]
        checks.extend(self.reference(proof.get("source")) for proof in edge.get("evidence", ()))
        relation = edge.get("relation")
        if relation in DOCUMENT_RELATIONS:
            metadata = _link_metadata(edge)
            target_path = metadata.get("target")
            if target_path and not self.visible(target_path):
                return "HIDDEN"
            if target_path and edge.get("target"):
                stored = self._record(edge["target"]["id"])
                if stored and target_path != stored[0]:
                    checks.append("FAIL")
            if anchor := metadata.get("fragment"):
                if self.fragment(target_path, anchor, metadata.get("fragment_reference")) is None:
                    checks.append("UNKNOWN")
        if relation == "calls" and not any(proof.get("basis") == "explicit_binding"
                                           and type(proof.get("location", {}).get("start_byte")) is int
                                           and type(proof["location"].get("end_byte")) is int
                                           and 0 <= proof["location"]["start_byte"] < proof["location"]["end_byte"]
                                           for proof in edge.get("evidence", ())):
            checks.append("UNKNOWN")
        if "HIDDEN" in checks:
            return "HIDDEN"
        if "FAIL" in checks:
            return "FAIL"
        return "PASS" if checks and all(check == "PASS" for check in checks) else "UNKNOWN"


def _link_metadata(edge):
    evidence = edge.get("evidence", ())
    return evidence[0].get("conditions", {}).get("producer_metadata", {}) if evidence else {}



def inventory_navigation(db, reader, *, path=None, command=None, after="", limit=40, byte_limit=30_720):
    """Page the permitted documentation links of a pinned inventory read.

    The caller installs visible_path and supplies a reader over the exact current sources.
    Rejected or inaccessible endpoints do not contribute to rows or counts.
    """
    from time import monotonic

    deadline = monotonic() + 2.0
    relations = sorted(DOCUMENT_RELATIONS)
    slots = ",".join("?" for _ in relations)
    rows = db.execute(f"""SELECT e.id,e.body,s.path AS source,t.path AS target
                          FROM graph_edges e JOIN graph_records s ON s.id=e.source
                          LEFT JOIN graph_records t ON t.id=e.target
                          WHERE e.id>? AND (? IS NULL OR e.path=?) AND visible_path(e.path)
                          AND visible_path(s.path) AND (t.id IS NULL OR visible_path(t.path))
                          AND COALESCE(visible_path(json_extract(e.body,
                              '$.evidence[0].conditions.producer_metadata.target')), 1)
                          AND e.relation IN ({slots}) AND e.disposition IN ('verified','unresolved')
                          AND (? IS NULL OR json_extract(e.body,
                              '$.evidence[0].conditions.producer_metadata.command')=?)
                          ORDER BY e.id""", (after, path, path, *relations, command, command))

    checks, links = [], []

    def assess(row):
        edge = json.loads(row["body"])
        origin, target = edge["source"], edge["target"]
        location = edge["evidence"][0]["location"]
        metadata = _link_metadata(edge)
        refs = [ref for ref in (origin, target) if ref]
        status = reader.edge(edge)
        if status == "FAIL":
            return checks, finding("stale-reference", "FAIL", evidence=refs, location=location)
        if status != "PASS" or edge["disposition"] != "verified":
            missing = "unique current target section" if metadata.get("fragment") else "current authorized source or endpoint"
            return checks, finding("document-link", "UNKNOWN", evidence=refs, location=location, missing=[missing])
        section = reader.fragment(row["target"], metadata["fragment"], metadata.get("fragment_reference")) if metadata.get("fragment") else None
        source = reader.source(row["target"])
        expansion = dict(reference=section["reference"] if section else target,
                         location=section["declaration"]["location"] if section else None,
                         next=dict(tool="eng_sk_project_inventory",
                                   arguments=source_arguments(source["reference"], row["target"])))
        return links, dict(source=origin, target=target, relation=edge["relation"], location=location,
                           role=metadata.get("role"), command=metadata.get("command"), link_result="PASS", expansion=expansion)

    used = checked = 0
    stop, last, next_id = None, None, None
    for row in rows:
        if checked >= limit:
            next_id = last
            break
        if checked and monotonic() >= deadline:
            stop, next_id = "time budget", last
            break
        collection, item = assess(row)
        size = len(json.dumps(item, ensure_ascii=False).encode())
        if size > byte_limit and not checked:
            collection = checks
            item = finding("document-link", "UNKNOWN", missing=["reply size budget"],
                           next=dict(tool="eng_sk_project_inventory", arguments=dict(mode="edge", id=row["id"])))
            size = len(json.dumps(item, ensure_ascii=False).encode())
        if checked and used + size > byte_limit:
            stop, next_id = "reply size budget", last
            break
        collection.append(item)
        used += size
        checked += 1
        last = row["id"]
    coverage = dict(scope="visible parsed link records", checked=checked, has_more=next_id is not None)
    if stop:
        coverage["limiting_cause"] = stop
    if command:
        coverage.update(command=command, command_evidence="visible declared file relationships", observed_execution="unknown")
        if not checked and not after:
            checks.append(finding("command-navigation", "UNKNOWN", missing=["visible declared command relationships"]))
    if path:
        origin = reader.source(path)
        coverage["source_extraction"] = ({"status": origin["status"], "gap": origin.get("gap")}
                                         if origin else {"status": "unavailable"})
    return dict(links=links, findings=checks, coverage=coverage), next_id
