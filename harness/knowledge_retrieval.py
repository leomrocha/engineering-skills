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

from . import local_models, operations
from .engineering_review import project_evidence
from .state import digest
from .knowledge_transport import STOP_CHECK_SECONDS, ScopedReader, permission, project_mcp, source_revisions

CATALOGUE_ERRORS = (*operations.CATALOGUE_ERRORS, AttributeError, ImportError)
PINNED_READS = {"get", "fact_record", "passage_source", "statement_source", "discovery_record", "media_record"}
EXTRA_READS = PINNED_READS | {"answer_goal", "consult_case", "find_rules", "impact", "meanings", "select", "evaluate"}


def _scope(store):
    try:
        return permission(store)
    except ValueError:
        return None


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
    cleaned = project_evidence(reply, texts=False)
    if cleaned != reply:
        return dict(operation=operation, status="source content restricted")
    return dict(operation=operation, status="read", source_revision=source, reply=cleaned)


def review_rules(call, spec, remaining, *, frontier=None):
    """Page textual rules and join only explicit scope and duty declarations."""
    if type(spec) is not dict or not isinstance(spec.get("scope"), dict):
        raise ValueError("rule review requires a typed scope")
    declarations = spec.get("declared", [])
    if type(declarations) is not list:
        raise ValueError("rule declarations must be a list")
    judgments = spec.get("judgments", [])
    if type(judgments) is not list:
        raise ValueError("rule judgments must be a list")
    observed = {}
    for row in judgments:
        if (type(row) is not dict or not isinstance(row.get("condition"), str)
                or type(row.get("value")) is not bool or not isinstance(row.get("evidence"), str)
                or not row["evidence"].strip() or row.get("scope") != spec["scope"]):
            raise ValueError("a rule judgment requires original condition, observed value, evidence and matching scope")
        if row["condition"] in observed and observed[row["condition"]] != row:
            raise ValueError("conflicting judgments of one exact condition")
        observed[row["condition"]] = row
    rules = {}
    for row in declarations:
        if (type(row) is not dict or not isinstance(row.get("id"), str)
                or type(row.get("revision")) is not int or row["revision"] <= 0
                or type(row.get("scope")) is not dict or type(row.get("mandatory")) is not bool):
            raise ValueError("rule declarations require ID, revision, scope and mandatory status")
        key = row["id"], row["revision"]
        if key in rules:
            raise ValueError("duplicate declared rule revision")
        rules[key] = row
    args = {key: spec[key] for key in ("kb", "task", "as_of") if key in spec}
    args["deterministic"] = True
    args["limit"] = spec.get("page_size", 20)
    page_budget = spec.get("page_budget")
    if type(args["limit"]) is not int or args["limit"] < 1:
        raise ValueError("rule review page size requires a positive integer")
    if page_budget is not None and (type(page_budget) is not int or page_budget < 1):
        raise ValueError("rule review page budget requires a positive integer")
    cursor = spec.get("continuation")
    found, groups, pages = {}, {}, []
    offset, snapshot, total = 0, None, None
    earlier_coverage = True
    backend = None
    if frontier is not None:
        from . import project_inventory as scoped_cursor

        store, source = frontier
        query = ["rule-review", digest({key: value for key, value in spec.items()
                                        if key not in {"page_size", "page_budget", "continuation"}})]
        if cursor:
            try:
                if (type(cursor) is not dict or cursor.keys() != {"reader", "handle"}
                        or cursor["reader"] not in {"project-mcp", "direct-local"}):
                    raise ValueError("rule continuation belongs to another reader")
                backend = cursor["reader"]
                if backend == "project-mcp" and call.backend != backend:
                    raise ValueError("rule continuation reader unavailable")
                binding = digest([permission(store), backend, args.get("kb")])
                saved = scoped_cursor._resume(store, cursor["handle"], binding, source, query)
                offset, snapshot, total = saved["offset"], saved["snapshot"], saved["total"]
                pages = saved["pages"]
                found = {(row["rule_id"], row.get("version")): row for row in saved["rules"]}
                groups = saved["conditions"]
            except CATALOGUE_ERRORS:
                return dict(status="incomplete", cause="continuation-unavailable",
                            next_step="Restart the original scoped rule review under current access.",
                            mandatory_complete=False, pages=[], rules=[])
    elif cursor:
        if (type(cursor) is not dict or cursor.keys() != {"offset", "snapshot"}
                or type(cursor["offset"]) is not int or cursor["offset"] <= 0 or not isinstance(cursor["snapshot"], str)):
            raise ValueError("invalid rule review continuation")
        offset, snapshot = cursor["offset"], cursor["snapshot"]
        earlier_coverage = False
    if offset:
        args.update(offset=offset, snapshot=snapshot)
    partial, cause = None, None
    complete = False
    checked = 0
    while remaining() and (page_budget is None or checked < page_budget):
        try:
            reply = call("find_rules", args, backend=backend) if frontier is not None else call("find_rules", args)
            result = reply.get("result", {})
            if frontier is not None:
                actual = call.receipts[-1]["backend"]
                if backend is not None and actual != backend:
                    raise ValueError("rule continuation reader changed")
                backend = actual
        except CATALOGUE_ERRORS as exc:
            partial = f"rule read unavailable ({type(exc).__name__})"
            cause = "catalogue-read"
            break
        page = result.get("page", {})
        current, current_total = page.get("snapshot"), page.get("total")
        groups_on_page = result.get("entries", [])
        if (not current or snapshot and current != snapshot or page.get("offset") != offset
                or type(current_total) is not int or current_total < 0 or total is not None and current_total != total
                or type(groups_on_page) is not list):
            partial, cause = "rule snapshot, total or page position changed", "changed-page"
            break
        if any(type(group) is not dict or not isinstance(group.get("rules"), list) or not group["rules"]
               or any(type(rule) is not dict or not isinstance(rule.get("rule_id"), str)
                      or type(rule.get("version")) is not int or not isinstance(rule.get("condition"), str)
                      for rule in group["rules"]) for group in groups_on_page):
            partial, cause = "rule page lacks an exact rule ID, revision or condition", "invalid-rule-page"
            break
        snapshot, total = current, current_total
        following = offset + len(groups_on_page)
        expected_more = following < total
        if following > total or page.get("has_more") is not expected_more or expected_more and (
                not groups_on_page or page.get("next_offset") != following):
            partial, cause = "rule page omitted or repeated part of the selected coverage", "invalid-continuation"
            break
        pages.append(dict(offset=offset, total=total, snapshot=snapshot, examined_groups=len(groups_on_page)))
        checked += 1
        repeated = False
        for group in groups_on_page:
            for rule in group["rules"]:
                key = rule["rule_id"], rule.get("version")
                if key in found:
                    repeated = True
                    continue
                declaration = rules.get(key)
                status = "unclassified"
                reason = None
                if declaration:
                    scope = declaration["scope"]
                    if any(key in spec["scope"] and spec["scope"][key] != value for key, value in scope.items()):
                        status, reason = "out_of_scope", "declared scope differs"
                    elif scope.keys() - spec["scope"].keys():
                        status, reason = "scope_unknown", "declared scope conditions are missing"
                    else:
                        status = "candidate"
                judgment = None
                if status == "candidate":
                    # Preserve the original wording, including case-sensitive units.
                    groups.setdefault(rule["condition"], []).append(dict(id=key[0], revision=key[1]))
                    judgment = observed.get(rule["condition"])
                    if judgment:
                        status = "applies" if judgment["value"] else "condition_excluded"
                found[key] = dict(rule, applicability=status, **({"reason": reason} if reason else {}),
                                  **({"judgment": judgment} if judgment else {}))
        if repeated:
            partial, cause = "duplicate rule identity in a continued result", "repeated-rule"
            break
        if not expected_more:
            complete = True
            break
        offset = following
        args.update(offset=offset, snapshot=snapshot)
    if not complete and partial is None:
        partial, cause = ("rule review reached the page budget", "page-budget") if page_budget == checked else (
            "rule review time budget exhausted", "time-budget")
    coverage_complete = complete and earlier_coverage
    mandatory = []
    for key, declaration in rules.items():
        if not declaration["mandatory"]:
            continue
        result = found.get(key, {})
        status = result.get("applicability", "source_unavailable" if coverage_complete else "unexamined")
        row = dict(id=key[0], revision=key[1], status=status, proof_kind="textual_rule")
        if result:
            row["source"] = {name: result[name] for name in ("document_id", "passage_id", "source", "locator", "condition_id")
                             if name in result}
            if frontier is not None:
                row["source"]["revision"] = source
        if status in {"candidate", "scope_unknown", "source_unavailable", "unexamined"}:
            row["next_step"] = {
                "candidate": "Check the exact condition and supply the matching scoped judgment.",
                "scope_unknown": "Supply the missing declared scope conditions.",
                "source_unavailable": "Locate the declared rule ID and revision in an authorized source.",
                "unexamined": "Continue the same scoped catalogue read.",
            }[status]
        mandatory.append(row)
    next_cursor = None
    if not complete and offset and snapshot and cause in {"page-budget", "time-budget"}:
        if frontier is None:
            next_cursor = dict(offset=offset, snapshot=snapshot)
        else:
            try:
                saved = dict(offset=offset, snapshot=snapshot, total=total, pages=pages,
                             rules=list(found.values()), conditions=groups)
                # Record the backend that actually supplied the retained evidence.
                binding = digest([permission(store), backend, args.get("kb")])
                next_cursor = dict(reader=backend, handle=scoped_cursor._cursor(store, binding, source, query, saved))
            except CATALOGUE_ERRORS:
                partial, cause = "rule continuation storage is unavailable", "cursor-storage"
    result = dict(status="complete" if coverage_complete else "incomplete", pages=pages,
                  rules=list(found.values()), mandatory=mandatory,
                  mandatory_complete=coverage_complete and not any("next_step" in row for row in mandatory),
                  conditions=[dict(condition=condition, rules=identities, judgment=observed.get(condition))
                              for condition, identities in groups.items()],
                  groups_examined=sum(row["examined_groups"] for row in pages), selected_groups=total,
                  unclassified=sum(row["applicability"] == "unclassified" for row in found.values()),
                  continuation=next_cursor)
    if not coverage_complete:
        result.update(cause=cause or "earlier-coverage-unavailable", reason=partial or "earlier page evidence is unavailable",
                      next_step="Pass the returned continuation unchanged." if next_cursor else "Restart the original scoped rule review.")
    return result


def graph_evidence(store, request):
    """Read the graph through its existing scoped entry point and retain source pointers."""
    from . import interface

    tools = {"eng_sk_project_inventory": "project-inventory",
             "eng_sk_project_impact": "project-impact",
             "eng_sk_project_roadmap": "project-roadmap",
             "eng_sk_project_graph_trace": "project-graph-trace"}
    if (type(request) is not dict or type(request.get("tool")) is not str or request["tool"] not in tools
            or type(request.get("arguments")) is not dict):
        return dict(status="invalid graph lookup")
    try:
        # Exact source bytes and linked records have an independent owner-side expansion.
        if request["arguments"].get("mode") == "source" or request["arguments"].get("source") is True:
            return dict(status="graph source bytes require a separate exact read")
        result = interface.call(store, tools[request["tool"]], dict(request["arguments"]), side="action_service")
        return project_evidence(result, texts=False)
    except CATALOGUE_ERRORS as error:
        if str(error) == "project graph continuation source changed; restart this read":
            return dict(status="graph read unavailable", reason="source changed",
                        next_step="Restart the scoped lookup against the current source.")
        return dict(status="graph read unavailable", reason=type(error).__name__)


def claim_identity(provision):
    """Keep distinct assertions and conditions while grouping mirrors of one source."""
    if not isinstance(provision, dict):
        return None
    names = ("edition", "locator", "subject", "assertion", "conditions", "scope", "proof", "origin")
    if not all(name in provision and provision[name] is not None for name in names):
        return None
    assertion = {name: provision[name] for name in names if name != "origin"}
    return dict(id=digest(assertion), origin=provision["origin"], **assertion)


def reported_claims(provisions):
    """Deduplicate copies and retain the original sources and proof pointers."""
    if type(provisions) is not list:
        return dict(status="incomplete", missing=["typed claim list"])
    identities, origins, missing = {}, set(), []
    for position, row in enumerate(provisions):
        claim = claim_identity(row)
        if claim is None or not isinstance(claim["origin"], str) or not claim["origin"]:
            missing.append(position)
            continue
        origins.add(claim["origin"])
        key = claim["id"], claim["origin"]
        identities.setdefault(key, claim)
    return dict(status="reported", claims=list(identities.values()), origins=sorted(origins),
                missing=missing, proof_status="requires current independent evidence")


def reported_interpretation(proposal, exact):
    """Tie an agent's candidate interpretation to a current quoted passage."""
    if (type(proposal) is not dict or not isinstance(proposal.get("model"), str)
            or not isinstance(proposal.get("model_revision"), str) or not isinstance(proposal.get("quote"), str)
            or not isinstance(proposal.get("assertion"), str) or not isinstance(proposal.get("record_sha256"), str)):
        return dict(status="unsupported interpretation")
    for item in exact:
        receipt = item.get("reply", {})
        original = receipt.get("result")
        if receipt.get("record_sha256") != proposal["record_sha256"] or type(original) is not dict:
            continue
        spans = [original.get(name) for name in ("statement_text", "summary", "text", "condition")]
        if proposal["quote"] and any(isinstance(span, str) and span.count(proposal["quote"]) == 1 for span in spans):
            return dict(status="candidate interpretation", proposal=proposal, source_revision=receipt.get("source_revision"),
                        evidence="quoted source span matched", applicability="requires independent check")
    return dict(status="interpretation unsupported by a current exact source")


def reuse_context(store, row, query, authority):
    names = ("question", "scope", "object", "discipline", "specialty", "viewpoint",
             "premises", "exceptions", "edition", "as_of", "independence", "proof_scope")
    scope = row["scope"]
    terms = {name: query.get(name, scope.get(name)) for name in names}
    return dict(project=store.key, finding_revision=row.get("revision"), authority=authority, **terms)


def _catalog(store, query, remaining, until, permit, primary=None, fallback_reason=None):
    from catalog_search import catalog_revision
    from database import answer, server_only
    from mcp_catalog import CATALOG_TOOLS, catalog_dispatch, catalog_metadata, launch_paths, open_until
    from resource_mcp import validate_arguments
    from resources import query as resource_query

    binding = os.environ.get("ENGINEERING_SKILLS_BINDING")
    if binding and Path(binding).resolve().parent.parent != store.project:
        return dict(status="another project owns the current binding")
    configured, official = launch_paths(None, None)
    sources, server = query["sources"], server_only(store.project)
    metadata = None if server else catalog_metadata(configured, official, project=store.project, compact=True)
    with ExitStack() as stack:
        catalogue, databases = server.readers(stack, sources) if server else ({}, {})
        known = set(sources).intersection(databases if server else metadata[1])
        state = [dict(kb=alias, status="source absent") for alias in sources if alias not in known]
        if not known:
            result = dict(status="no local sources", sources=state)
            meaning = query.get("meaning")
            if type(meaning) is dict and meaning.get("definition_source") == "contract":
                from kb.vocabulary_projection import lookup

                def unavailable(_):
                    raise ValueError("catalogue unavailable")
                result["meanings"] = lookup(meaning, unavailable)
            return result
        access = {}
        if not server:
            catalogue, databases = open_until(until, stack, official, project=store.project, selected=known,
                                              metadata=metadata, access=access)
        for alias in known:
            if alias not in databases:
                status = "source access denied" if catalogue.get(alias, {}).get("_availability") == "denied" else (
                    "source check incomplete" if catalogue.get(alias, {}).get("_checking") else "source unavailable")
                state.append(dict(kb=alias, status=status))
        before = {alias: catalog_revision(db, catalogue[alias])[0] for alias, db in databases.items()}
        dispatch = catalog_dispatch(catalogue, resource_query, access, cursor_store=store)

        def direct(name, args):
            if _scope(store) != permit:
                raise ValueError("local knowledge access changed")
            validate_arguments(name, args, CATALOG_TOOLS)
            # Match the ordinary JSON transport, including numeric keys in proof trees.
            reply = answer(store.project, name, args, lambda name, args: dispatch(databases, name, args), lambda: None)
            return json.loads(json.dumps(reply, ensure_ascii=False, allow_nan=False))

        def exact_current(alias, pin):
            return alias in databases and catalog_revision(databases[alias], catalogue[alias])[0] == pin

        call = ScopedReader(store, direct, primary, fallback_reason, exact_current=exact_current)

        def read(operation):
            try:
                return _lookup(call, operation, before, catalogue, databases, remaining)
            except CATALOGUE_ERRORS as exc:
                return dict(status="local read failed", error=type(exc).__name__)

        meanings = None
        if "meaning" in query:
            wanted = query["meaning"]
            if type(wanted) is not dict or not isinstance(wanted.get("term"), str):
                meanings = dict(status="invalid meaning request")
            elif wanted.get("definition_source") == "contract":
                from kb.vocabulary_projection import lookup
                meanings = lookup(wanted, lambda args: direct("meanings", args))
            else:
                meanings = read(dict(tool="meanings", arguments=wanted))
        provided = query.get("exact", [])
        exact = [read(entry) for entry in provided] if type(provided) is list else [dict(status="invalid exact list")]
        discovery = None
        seconds_left = remaining()
        discover = not exact and isinstance(query.get("term"), str) and query["term"]
        if discover and not seconds_left:
            discovery = dict(status="time budget exhausted")
        if discover and databases and seconds_left:
            args = dict(term=query["term"], sources=[alias for alias in sources if alias in databases],
                        detail="references", access="local", time_limit=seconds_left,
                        page_size=query.get("page_size", 8))
            if query.get("operation_version") == "1":
                args["operation_version"] = "1"
            cursor = query.get("continuation")
            expected_reader = "project-mcp" if primary is not None else "direct-local"
            if args.get("operation_version") == "1" and isinstance(cursor, dict):
                if cursor.get("reader") != expected_reader or cursor.get("source_revisions") != before:
                    return dict(status="catalogue continuation changed", sources=state, source_revisions=before,
                                exact=exact, discovery=dict(status="incomplete", reason="restart the original query under current access"))
            if type(cursor) is dict:
                args.update({key: cursor[key] for key in ("snapshot", "offset") if key in cursor})
            try:
                reply = call("search_kbs", args)
                observed = source_revisions(reply)
                selected = {key: reply[key] for key in ("matches", "sources", "page", "outcome", "gaps", "recovery")
                            if key in reply}
                if any(before.get(alias) != revision for alias, revision in observed.items()):
                    discovery = dict(status="incomplete", reason="reader source revision differs from local scope")
                elif project_evidence(selected, texts=False) != selected:
                    discovery = dict(status="source content restricted")
                else:
                    discovery = dict(status="candidates require applicability review", **selected)
                    next_page = reply.get("page", {}).get("cursor")
                    page = reply.get("page", {})
                    if next_page and next_page.get("offset", 0) > args.get("offset", 0):
                        discovery["continuation"] = dict(next_page, reader=call.receipts[-1]["backend"],
                                                         source_revisions=before)
                    elif args.get("operation_version") == "1" and page.get("has_more"):
                        discovery.update(status="incomplete", cause="catalogue-continuation-unavailable",
                                         next_step="Restart the original scoped query after resolving the producer gap.")
            except CATALOGUE_ERRORS as exc:
                discovery = dict(status="catalogue search failed", error=type(exc).__name__)

        rule = read(query["rule"]) if "rule" in query else None
        procedure = read(dict(tool="select", arguments=query["procedure"])) if "procedure" in query else None
        duty_review = None
        if "rule_review" in query:
            review_request = query["rule_review"]
            if type(review_request) is dict and before.get(review_request.get("kb")):
                duty_review = review_rules(call, review_request, remaining,
                                           frontier=(store, before[review_request["kb"]]))
            else:
                duty_review = dict(status="incomplete", cause="source-unavailable", reason="rule review source unavailable",
                                   next_step="Open the authorized catalogue before repeating the rule review.",
                                   mandatory_complete=False)
        impact = read(query["impact"]) if "impact" in query else None
        evaluation = None
        if "evaluation" in query:
            ask = query["evaluation"]
            selected = (procedure or {}).get("reply", {}).get("result", [])
            original = query.get("procedure", {})
            same_scope = (type(ask) is dict and type(original) is dict and ask.get("kb") == original.get("kb")
                          and all(ask.get(key) == original.get(key) for key in ("scope", "facts", "as_of", "snapshot")))
            matched = next((row for row in selected if same_scope and row.get("id") == ask.get("id")
                            and row.get("rev") == ask.get("rev") and row.get("outcome") != "UNDETERMINED"), None)
            evaluation = (dict(status="existing selection evaluation", reply=matched) if matched else
                          read(dict(tool="evaluate", arguments=ask)))
        semantic = None
        if query.get("semantic") is True:
            if not local_models.settings()["vectors"]:
                semantic = dict(status="disabled")
            elif remaining() and isinstance(query.get("term"), str):
                try:
                    candidate = call("search_kbs", dict(sources=[alias for alias in sources if alias in databases],
                                                        term=query["term"], mode="semantic", detail="references",
                                                        access="local", time_limit=remaining(), page_size=8))
                    proposed = dict(status="candidate only", matches=candidate.get("matches", []),
                                    source_states=candidate.get("sources", []), page=candidate.get("page"))
                    semantic = proposed if project_evidence(proposed, texts=False) == proposed else dict(status="restricted")
                except CATALOGUE_ERRORS as error:
                    semantic = dict(status="unavailable", reason=type(error).__name__)
            else:
                semantic = dict(status="unavailable", reason="term or time budget unavailable")
        if launch_paths(None, None) != (configured, official):
            return dict(status="catalogue configuration changed")
        if any(catalog_revision(db, catalogue[alias])[0] != before[alias] for alias, db in databases.items()):
            # A change in one alias invalidates its joined ranking. Independent recall
            # executes outside this catalogue operation.
            return dict(status="catalogue revision changed")
        return dict(status="read", sources=state, source_revisions=before,
                    exact=exact, discovery=discovery, rule=rule, impact=impact,
                    **({key: value for key, value in dict(meanings=meanings, procedure=procedure,
                        duty_review=duty_review, evaluation=evaluation, semantic=semantic).items() if value is not None}),
                    reads=call.receipts)


def investigate(store, row, *, seconds=2, stop=None, journal_recalls=None):
    """Use exact references, scoped discovery, rule proof and recall as applicable. A true `stop()` ends the time."""
    scope = row.get("scope")
    if type(scope) is not dict:
        return dict(status="no scoped knowledge request")
    query = scope.get("knowledge", {})
    software = scope.get("software_inventory") if row.get("discipline", scope.get("discipline")) == "software" else None
    if type(query) is not dict or not query and type(software) is not dict:
        return dict(status="no scoped knowledge request")
    if project_evidence(query, texts=False) != query or project_evidence(software, texts=False) != software:
        return dict(status="request content restricted")
    if query.get("needed") is False and type(software) is not dict:
        reason = query.get("reason")
        return dict(status="not requested", reason=reason if isinstance(reason, str) else "existing evidence sufficient")
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
        return dict(status="time budget exhausted")
    permit = _scope(store)
    if permit is None:
        return dict(status="local knowledge access denied")
    until, next_check = time.monotonic() + seconds, 0

    def remaining():
        nonlocal until, next_check
        now = time.monotonic()
        if stop and now >= next_check:
            next_check = now + STOP_CHECK_SECONDS
            if stop():
                until = now
        return max(0, until - now)

    result = dict(status="checked", finding_revision=row.get("revision"))
    sources = query.get("sources")
    if type(sources) is list and sources and all(isinstance(alias, str) and alias for alias in sources):
        try:
            with project_mcp(store, remaining) as (primary, fallback):
                result["catalogue"] = _catalog(store, query, remaining, until, permit, primary, fallback)
        except CATALOGUE_ERRORS as exc:
            result["catalogue"] = dict(status="catalogue unavailable", error=type(exc).__name__)
    if isinstance(query.get("recall"), str) and remaining() and _scope(store) == permit:
        try:
            state = store.snapshot()
            # Share only the recall page. Each investigation builds its own revision and receipt.
            key = digest([store.key, store.session, permit, state, query]) if journal_recalls is not None else None
            if key is not None and key in journal_recalls:
                result["recall"] = journal_recalls[key]
            else:
                reply = operations.recall_page(store, state, query["recall"], sources=("tasks",),
                                               limit=8, tool="recall")
                # Exact records stay in their ordinary recall scope.
                result["recall"] = project_evidence({name: reply[name] for name in
                                                      ("status", "references", "required", "next")}, texts=False)
                if (key is not None and reply["status"] in ("FOUND", "EMPTY")
                        and not reply["next"] and not reply.get("diagnostics") and _scope(store) == permit):
                    journal_recalls[key] = result["recall"]
        except CATALOGUE_ERRORS as exc:
            result["recall"] = dict(status="recall unavailable", error=type(exc).__name__)
    if isinstance(query.get("term"), str) and remaining() and _scope(store) == permit:
        try:
            enabled = local_models.settings()["classifier"]
            match = local_models.classify_loaded(query["term"], timeout=min(remaining(), 0.25)) if enabled else None
            result["classifier"] = dict(status="used" if match else "unavailable" if enabled else "disabled")
            if match:
                result["classifier"]["suggestions"] = project_evidence(match, texts=False)
        except CATALOGUE_ERRORS as exc:
            result["classifier"] = dict(status="unavailable", error=type(exc).__name__)
    if "graph" in query:
        if not remaining():
            result["graph"] = dict(status="time budget exhausted")
        elif _scope(store) == permit:
            result["graph"] = graph_evidence(store, query["graph"])
        else:
            return dict(status="local knowledge access changed")
    if "claims" in query:
        result["reported_claims"] = reported_claims(query["claims"])
    if "interpretation" in query:
        result["interpretation"] = reported_interpretation(query["interpretation"], result.get("catalogue", {}).get("exact", []))
    if type(software) is dict and remaining() and _scope(store) == permit:
        from .software_inventory import read

        result["software_inventory"] = read(store, software, until=until)
    if _scope(store) != permit:
        return dict(status="local knowledge access changed")
    context = reuse_context(store, row, query, permit)
    result["request"] = digest([store.key, store.session, context, query, software])
    result["evidence_scope"] = context
    return result


def find_records(store, sources, term, *, seconds, stop=None, continuation=None):
    """Follow the permitted catalogue cursor and keep the exact query when a search has a remainder."""
    query = dict(sources=list(sources), term=term, operation_version="1")
    deadline = time.monotonic() + seconds
    matches, seen, pages, unavailable = {}, set(), [], []
    status, complete = "time budget exhausted", False
    while (remaining := deadline - time.monotonic()) > 0 and not (stop and stop()):
        reply = investigate(store, dict(revision=None, scope=dict(knowledge={
            **query, **({"continuation": continuation} if continuation else {})})), seconds=remaining, stop=stop)
        catalogue = reply.get("catalogue") or {}
        discovery = catalogue.get("discovery") or {}
        unavailable = catalogue.get("sources") or []
        status = discovery.get("status") or catalogue.get("status") or reply.get("status")
        for match in discovery.get("matches") or ():
            expand = match.get("expand") or {}
            inputs = expand.get("arguments") or {}
            if expand.get("tool") in PINNED_READS and isinstance(inputs.get("id"), str):
                revision = f":{inputs['rev']}" if type(inputs.get("rev")) is int else ""
                locator = f"knowledge:{match.get('kb')}:{expand['tool']}:{inputs['id']}{revision}"
                matches.setdefault(locator, dict(locator=locator, text=match.get("excerpt")))
        if discovery.get("page"):
            pages.append(discovery["page"])
        next_page = discovery.get("continuation")
        if not next_page:
            complete = (status == "candidates require applicability review" and not unavailable
                        and not discovery.get("gaps") and not (discovery.get("page") or {}).get("has_more"))
            continuation = None
            break
        signature = digest(next_page)
        if signature in seen:
            status = "catalogue cursor did not advance"
            break
        seen.add(signature)
        continuation = next_page
    return dict(status=status, matches=list(matches.values()), complete=complete, unavailable=unavailable,
                pages=pages, continuation=None if complete else dict(query=query, cursor=continuation,
                                                                     remainder="unknown" if not continuation else None))


def read_record(store, kb, tool, ident, *, revision=None, seconds):
    """Open one exact record of a knowledge base through the permitted reader. Return the record or a reason."""
    if tool not in PINNED_READS:
        return dict(status="the tool opens no exact record")
    arguments = dict(kb=kb, id=ident, **({"rev": revision} if revision is not None else {}))
    reply = investigate(store, dict(revision=None, scope=dict(knowledge=dict(
        sources=[kb], exact=[dict(tool=tool, arguments=arguments)]))), seconds=seconds)
    catalogue = reply.get("catalogue") or {}
    found = next(iter(catalogue.get("exact") or ()), {})
    if found.get("status") != "read" or not (found.get("reply") or {}).get("result"):
        return dict(status=found.get("status") if found.get("status") != "read" and found.get("status")
                    else catalogue.get("status") if catalogue.get("status") != "read" and catalogue.get("status")
                    else "record not found" if found else reply.get("status"))
    return dict(status="read", record=found["reply"]["result"], source_revision=found.get("source_revision"))
