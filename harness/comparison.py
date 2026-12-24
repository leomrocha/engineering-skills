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
    return dict(revision=revision, elapsed_s=perf_counter()-started, **receipts)
