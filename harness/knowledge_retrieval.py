"""Read scoped knowledge and memory for a DreamOn investigation.

The catalogue ranks candidates and expands exact references. Rule execution
consumes the original premises and can return a proof or a specific gap.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import math
import os
import time

from . import components, local_models, operations, policy
from .engineering_review import project_evidence
from .state import digest

CATALOGUE_ERRORS = (*operations.CATALOGUE_ERRORS, AttributeError, ImportError)
PINNED_READS = {"get", "fact_record", "passage_source", "statement_source", "discovery_record", "media_record"}
EXTRA_READS = PINNED_READS | {"answer_goal", "consult_case", "find_rules", "impact"}


def _scope(store):
    state = store.snapshot()
    current = policy.resolve(store, state)
    if not (current["harness"] and "local" in current["locations"]
            and components.effective(store, state, "skills", components.KNOWLEDGE_SEARCH)):
        return None
    return current["revision"]


def _lookup(call, args, before, catalogue, databases, remaining):
    from catalog_search import catalog_revision

    if type(args) is not dict:
        return dict(status="invalid lookup")
    operation = args.get("tool")
    inputs = args.get("arguments")
    if operation not in EXTRA_READS or type(inputs) is not dict:
        return dict(status="invalid lookup")
    alias = inputs.get("kb")
    if not isinstance(alias, str) or alias not in catalogue or alias not in databases:
        return dict(operation=operation, status="source unavailable")
    source = before.get(alias)
    if not source or inputs.get("source_revision", source) != source:
        return dict(operation=operation, status="stale source revision")
    if not remaining():
        return dict(operation=operation, status="time budget exhausted")
    args = {k: v for k, v in inputs.items() if k != "source_revision"}
    if operation in PINNED_READS:
        args["source_revision"] = source
    db = databases[alias]
    db.set_progress_handler(lambda: int(not remaining()), 1000)
    try:
        reply = call(operation, args)
    finally:
        db.set_progress_handler(None, 0)
    if catalog_revision(databases[alias], catalogue[alias])[0] != source:
        return dict(operation=operation, status="stale source revision")
    cleaned = project_evidence(reply)
    if cleaned != reply:
        return dict(operation=operation, status="source content restricted")
    return dict(operation=operation, status="read", source_revision=source, reply=cleaned)


def _catalog(store, query, remaining, until, permit):
    from catalog_search import catalog_revision
    from collection_store import Storage
    from mcp_catalog import CATALOG_TOOLS, catalog_dispatch, catalog_metadata, launch_paths, open_until
    from resource_mcp import validate_arguments
    from resources import query as resource_query

    binding = os.environ.get("ENGINEERING_SKILLS_BINDING")
    if binding and Path(binding).resolve().parent.parent != store.project:
        return dict(status="another project owns the current binding")
    configured, official = launch_paths(None, None)
    storage = Storage(store.project)
    metadata = catalog_metadata(configured, official, project=store.project, compact=True, storage=storage)
    sources = query["sources"]
    remote = {alias for alias in sources if alias in storage.routes and not storage.routes[alias].local}
    local = set(sources).intersection(metadata[1]) - remote
    state = [dict(kb=alias, status="local route unavailable" if alias in remote else "source absent")
             for alias in sources if alias not in local]
    if not local:
        return dict(status="no local sources", sources=state)
    with ExitStack() as stack:
        access = {}
        catalogue, databases = open_until(until, stack, official, project=store.project, selected=local,
                                          metadata=metadata, storage=storage, access=access)
        for alias in local:
            if alias not in databases:
                status = "source access denied" if catalogue.get(alias, {}).get("_availability") == "denied" else (
                    "source check incomplete" if catalogue.get(alias, {}).get("_checking") else "source unavailable")
                state.append(dict(kb=alias, status=status))
        before = {alias: catalog_revision(db, catalogue[alias])[0] for alias, db in databases.items()}
        dispatch = catalog_dispatch(catalogue, resource_query, access)

        def call(name, args):
            if _scope(store) != permit:
                raise ValueError("local knowledge access changed")
            validate_arguments(name, args, CATALOG_TOOLS)
            # Match the ordinary JSON transport, including numeric keys in proof trees.
            return json.loads(json.dumps(dispatch(databases, name, args), ensure_ascii=False, allow_nan=False))

        def read(operation):
            try:
                return _lookup(call, operation, before, catalogue, databases, remaining)
            except CATALOGUE_ERRORS as exc:
                return dict(status="local read failed", error=type(exc).__name__)

        provided = query.get("exact", [])
        exact = [read(entry) for entry in provided] if type(provided) is list else [dict(status="invalid exact list")]
        discovery = None
        seconds_left = remaining()
        discover = not exact and isinstance(query.get("term"), str) and query["term"]
        if discover and not seconds_left:
            discovery = dict(status="time budget exhausted")
        if discover and databases and seconds_left:
            args = dict(term=query["term"], sources=sorted(databases), detail="references", access="local",
                        time_limit=seconds_left, page_size=8)
            cursor = query.get("continuation")
            if type(cursor) is dict:
                args.update({key: cursor[key] for key in ("snapshot", "offset") if key in cursor})
            try:
                reply = call("search_kbs", args)
                selected = {key: reply[key] for key in ("matches", "sources", "page", "outcome", "gaps", "recovery")
                            if key in reply}
                discovery = (dict(status="candidates require applicability review", **selected)
                             if project_evidence(selected) == selected else dict(status="source content restricted"))
            except CATALOGUE_ERRORS as exc:
                discovery = dict(status="catalogue search failed", error=type(exc).__name__)

        rule = read(query["rule"]) if "rule" in query else None
        impact = read(query["impact"]) if "impact" in query else None
        if launch_paths(None, None) != (configured, official) or Storage(store.project).text != storage.text:
            return dict(status="catalogue configuration changed")
        if any(catalog_revision(db, catalogue[alias])[0] != before[alias] for alias, db in databases.items()):
            # A change in one alias invalidates its joined ranking. Independent recall
            # executes outside this catalogue operation.
            return dict(status="catalogue revision changed")
        return dict(status="read", sources=state, source_revisions=before,
                    exact=exact, discovery=discovery, rule=rule, impact=impact)


def investigate(store, row, *, seconds=2):
    """Use exact references, scoped discovery, rule proof and recall as applicable."""
    scope = row.get("scope")
    if type(scope) is not dict:
        return dict(status="no scoped knowledge request")
    query = scope.get("knowledge", {})
    software = scope.get("software_inventory") if row.get("discipline", scope.get("discipline")) == "software" else None
    if type(query) is not dict or not query and type(software) is not dict:
        return dict(status="no scoped knowledge request")
    if project_evidence(query) != query or project_evidence(software) != software:
        return dict(status="request content restricted")
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
        return dict(status="time budget exhausted")
    permit = _scope(store)
    if permit is None:
        return dict(status="local knowledge access denied")
    until = time.monotonic() + seconds

    def remaining():
        return max(0, until - time.monotonic())

    result = dict(status="checked", finding_revision=row.get("revision"))
    sources = query.get("sources")
    if type(sources) is list and sources and all(isinstance(alias, str) and alias for alias in sources):
        try:
            result["catalogue"] = _catalog(store, query, remaining, until, permit)
        except CATALOGUE_ERRORS as exc:
            result["catalogue"] = dict(status="catalogue unavailable", error=type(exc).__name__)
    if isinstance(query.get("recall"), str) and remaining() and _scope(store) == permit:
        try:
            reply = operations.recall_page(store, store.snapshot(), query["recall"], sources=("tasks",),
                                           limit=8, tool="recall")
            # Preserve stable references and mandatory conflicts. Exact records stay
            # in their ordinary recall scope.
            result["recall"] = project_evidence({key: reply[key] for key in
                                                  ("status", "references", "required", "next")})
        except CATALOGUE_ERRORS as exc:
            result["recall"] = dict(status="recall unavailable", error=type(exc).__name__)
    if isinstance(query.get("term"), str) and remaining() and _scope(store) == permit:
        try:
            enabled = local_models.settings()["classifier"]
            match = local_models.classify(query["term"], timeout=min(remaining(), 0.25)) if enabled else None
            result["classifier"] = dict(status="used" if match else "unavailable" if enabled else "disabled")
            if match:
                result["classifier"]["suggestions"] = project_evidence(match)
        except CATALOGUE_ERRORS as exc:
            result["classifier"] = dict(status="unavailable", error=type(exc).__name__)
    if type(software) is dict and remaining() and _scope(store) == permit:
        from .software_inventory import read

        result["software_inventory"] = read(store, software, until=until)
    if _scope(store) != permit:
        return dict(status="local knowledge access changed")
    result["request"] = digest([store.key, store.session, query, software, permit])
    return result
