"""Caller-owned comparison of independent reports from a single work revision."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
import json
import os
from pathlib import Path
from time import perf_counter

from . import reporting
from .state import digest, encode, require, stage_publication, text


def _publish(path, content):
    """Reuse identical bytes or publish once. Never replace an existing file."""
    prepared = stage_publication(path, content)
    candidate = path.with_name(prepared["candidate"])
    try:
        try:
            os.link(candidate, path)
        except FileExistsError:
            require(not path.is_symlink() and path.is_file() and path.read_bytes() == content,
                    f"{path} differs. Preserve edits and use a new revision directory.")
    finally:
        candidate.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return digest(content)


def verify_document(receipt):
    path = Path(receipt["path"])
    return (not path.is_symlink() and path.is_file()
            and digest(path.read_bytes()) == receipt["sha256"])


def compare_reports(request, current_path, write_current, *, revision, store=None,
                    settings=None, on_ready=None, **draft_options):
    """The normal writer owns its file. The pipeline owns only its two siblings.

    write_current receives the usual path and work revision, and returns the
    revision it actually wrote. It can use its existing project inputs throughout.
    """
    started = perf_counter()
    revision = text(revision)
    current = Path(current_path)
    require(current.suffix == ".md", "expected a Markdown document path")
    target = current.with_suffix(".pipeline.md")
    source = current.with_name("result.json")

    def ordinary():
        observed = write_current(current, revision)
        require(observed == revision, "current report revision differs")
        require(current.is_file() and not current.is_symlink(), "current report missing")
        return dict(path=str(current), sha256=digest(current.read_bytes()))

    def pipeline():
        record = deepcopy(request)
        require(type(record) is dict and "markdown" not in record,
                "supply structured findings without prior Markdown")
        require(record.get("work_revision", revision) == revision, "findings revision differs")
        record["work_revision"] = revision
        raw = encode(record)
        fingerprint = _publish(source, raw)
        saved = source.read_bytes()
        require(digest(saved) == fingerprint, "saved findings changed")
        effective = reporting.read_settings(store) if store is not None else settings
        result = reporting.report(json.loads(saved), store=store, settings=effective, **draft_options)
        require(result["markdown"], f'no report content. Check {result["gaps"]}')
        require(digest(source.read_bytes()) == fingerprint, "findings changed during drafting")
        body = f'Work revision {revision} · [Saved findings](result.json)\n\n' + result["markdown"]
        return dict(path=str(target), sha256=_publish(target, body.encode()),
                    source=str(source), source_sha256=fingerprint, source_bytes=len(raw),
                    status=result["status"], gaps=result["gaps"], writing=result.get("writing", {}))

    def timed(action):
        begin = perf_counter()
        try:
            result = action()
        except Exception as error:
            result = dict(error=f"{type(error).__name__}: {error}")
        return dict(result, revision=revision, start_s=begin-started, finish_s=perf_counter()-started)

    receipts = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {pool.submit(timed, action): name for name, action in
                (("current", ordinary), ("pipeline", pipeline))}
        for future in as_completed(jobs):
            name = jobs[future]
            receipts[name] = future.result()
            if on_ready:
                try:
                    on_ready(name, deepcopy(receipts[name]))
                except Exception as error:
                    receipts[name]["notification_error"] = str(error)
    overlap = max(0.0, min(r["finish_s"] for r in receipts.values())
                  - max(r["start_s"] for r in receipts.values()))
    return dict(revision=revision, elapsed_s=perf_counter()-started, overlap_s=overlap, **receipts)


def investigate_and_compare(request, current_path, investigate, write_current, *, revision, **options):
    """Run one investigation and pass independent snapshots to both writers."""
    start = perf_counter()
    findings = deepcopy(investigate(deepcopy(request)))
    require(findings.get("request_id") == request["request_id"], "investigation request differs")
    require(findings.get("work_revision") == revision, "investigation revision differs")
    if "delivery" not in findings and "assessments" in findings:
        from .decisions import combine_investigations, produce_characteristic_delivery
        basis = (combine_investigations(findings["investigations"]) if "investigations" in findings
                 else findings["investigation"])
        findings["delivery"] = produce_characteristic_delivery(basis, findings["assessments"])
    rows = findings["delivery"]
    delivery = reporting.grouped_delivery(rows)
    elapsed = perf_counter() - start

    def ordinary(path, rev):
        require(not path.exists() and not path.is_symlink(), "preserve existing ordinary report")
        return write_current(path, rev, deepcopy(findings))

    receipt = compare_reports(findings, current_path, ordinary, revision=revision, **options)
    checks = []
    for row in rows:
        for field in ("requirement", "evidence", "check", "consequence"):
            if field == "consequence" and row["verdict"] != "FAIL":
                continue
            if not row.get(field):
                checks.append(dict(id=row["id"], missing=field))
    for name in ("current", "pipeline"):
        if "error" not in receipt[name]:
            body = Path(receipt[name]["path"]).read_text(encoding="utf-8")
            receipt[name]["literal_omissions"] = [
                dict(id=r["id"], field=k) for r in rows
                for k in ("subject", "action", "consequence", "check")
                if isinstance(r.get(k), str) and r[k] not in body]
    metrics = findings.get("measurements", {})
    receipt["reported_measurements"] = {key: metrics[key] for key in
        ("reused_evidence", "repeated_lookups", "manual_interventions") if key in metrics}
    receipt.update(incomplete_checks=checks, total_s=perf_counter()-start, investigation_s=elapsed,
                   questions=len(findings.get("functional_context", {}).get("questions", [])),
                   proposals=len(delivery["proposals"]), gaps=len(delivery["gaps"]),
                   conflicts=len(delivery["conflicts"]),
                   unresolved=[r["id"] for r in rows if r.get("missing_facts") or
                               r.get("conflict") or r["verdict"] == "UNKNOWN"])
    return receipt
